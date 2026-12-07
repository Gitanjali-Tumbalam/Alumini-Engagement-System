"""
Robot Framework keyword library for the Alumni Engagement System.

Design note: the actual business logic (Excel parsing, password hashing,
MySQL inserts, email sending, PDF generation) already lives in tested
Python modules under utils/ -- this library does NOT reimplement that
logic in Robot syntax. Instead, each keyword here is a thin wrapper that
calls into utils/*.py, then writes the result to:
  1. the `automation_logs` MySQL table (so the admin UI can show history)
  2. a JSON result file (so the Flask route that triggered the run can
     read back the same summary dict it would have gotten from calling
     the Python function directly)

This keeps one single source of truth for business logic, while still
giving Robot Framework a real orchestration role: it runs the task,
produces its own log.html/report.html, and this library logs the
outcome centrally.
"""

import os
import sys
import json
import time as time_module

# Make the project root importable (robot/libraries/ -> project root)
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from db import get_db_connection
from utils.excel_handler import process_alumni_excel
from utils.email_handler import generate_password_from_name, send_invitation_email, send_email_with_attachment, SEND_DELAY_SECONDS
from utils.pdf_generator import generate_invitation_pdf
from werkzeug.security import generate_password_hash


def _log_automation(task_name, status, summary, triggered_by=None):
    """Inserts one row into automation_logs and returns its log_id.
    Never raises -- logging failures should not crash the automation task.
    Returns None if logging failed."""
    try:
        conn = get_db_connection()
        if not conn:
            return None
        cursor = conn.cursor()
        cursor.execute(
            """INSERT INTO automation_logs (task_name, status, summary, triggered_by)
               VALUES (%s, %s, %s, %s)""",
            (task_name, status, summary, triggered_by)
        )
        conn.commit()
        log_id = cursor.lastrowid
        cursor.close()
        conn.close()
        return log_id
    except Exception as e:
        print(f"[automation_logs] failed to write log: {e}")
        return None


def _log_email(recipient_email, subject, purpose, status, error_message=None, alumni_id=None, event_id=None):
    """Inserts one row into email_logs for every SMTP send attempt.
    Never raises -- logging failures should not crash the automation task."""
    try:
        conn = get_db_connection()
        if not conn:
            return
        cursor = conn.cursor()
        cursor.execute(
            """INSERT INTO email_logs
               (recipient_email, subject, purpose, status, error_message, related_alumni_id, related_event_id)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (recipient_email, subject, purpose, status, error_message, alumni_id, event_id)
        )
        conn.commit()
        cursor.close()
        conn.close()
    except Exception as e:
        print(f"[email_logs] failed to write log: {e}")


def _write_result_json(result_path, data):
    os.makedirs(os.path.dirname(result_path), exist_ok=True)
    with open(result_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, default=str)


# ============================================
# Task 1: Excel Import
# ============================================
def run_excel_import(filepath, result_path, triggered_by=None):
    """Keyword: Run Excel Import
    Reads/validates the Excel file, inserts new alumni with hashed
    temp passwords, and logs the outcome."""
    result = process_alumni_excel(filepath)

    status = 'FAIL' if (not result['added'] and result['errors']) else 'PASS'
    summary = (
        f"{result['total_rows']} rows read, {len(result['added'])} added, "
        f"{len(result['skipped_duplicates'])} duplicates skipped, "
        f"{len(result['errors'])} errors."
    )
    _log_automation('excel_import', status, summary, triggered_by)
    _write_result_json(result_path, result)
    return status


# ============================================
# Task 2: Send Login Credential Emails
# ============================================
def run_send_credentials(alumni_ids_csv, login_url, result_path, triggered_by=None):
    """Keyword: Run Send Credentials
    For each alumni_id (comma-separated string), generates a new temp
    password from their first name, hashes + stores it, sets
    must_change_password = TRUE, and emails them their login details."""
    alumni_ids = [a.strip() for a in alumni_ids_csv.split(',') if a.strip()]

    conn = get_db_connection()
    sent_count = 0
    failed = []

    if conn:
        cursor = conn.cursor(dictionary=True)
        for alumni_id in alumni_ids:
            cursor.execute("SELECT alumni_id, name, email FROM alumni WHERE alumni_id = %s", (alumni_id,))
            alumnus = cursor.fetchone()
            if not alumnus:
                continue

            temp_password = generate_password_from_name(alumnus['name'])
            password_hash = generate_password_hash(temp_password)

            cursor.execute(
                "UPDATE alumni SET password_hash = %s, must_change_password = TRUE WHERE alumni_id = %s",
                (password_hash, alumnus['alumni_id'])
            )
            conn.commit()

            success, error = send_invitation_email(
                name=alumnus['name'], email=alumnus['email'],
                temp_password=temp_password, login_url=login_url
            )
            if success:
                sent_count += 1
            else:
                failed.append(f"{alumnus['email']} ({error})")

            _log_email(
                recipient_email=alumnus['email'],
                subject="Welcome to the Alumni Engagement System",
                purpose='credentials',
                status='sent' if success else 'failed',
                error_message=error,
                alumni_id=alumnus['alumni_id']
            )

            time_module.sleep(SEND_DELAY_SECONDS)

        cursor.close()
        conn.close()

    status = 'PASS' if sent_count > 0 else 'FAIL'
    summary = f"{sent_count} credential email(s) sent, {len(failed)} failed."
    _log_automation('send_credentials', status, summary, triggered_by)
    _write_result_json(result_path, {'sent_count': sent_count, 'failed': failed})
    return status


# ============================================
# Task 3: Event Invitation Workflow (PDF + Email)
# ============================================
def run_event_invitation(alumni_ids_csv, event_id, send_email_flag, result_path, triggered_by=None):
    """Keyword: Run Event Invitation
    For each alumnus: generates a personalized PDF invitation for the
    given event, saves an `invitations` row, and (if send_email_flag is
    truthy) emails the PDF as an attachment."""
    alumni_ids = [a.strip() for a in alumni_ids_csv.split(',') if a.strip()]
    send_email_flag = str(send_email_flag).lower() in ('true', '1', 'yes')

    conn = get_db_connection()
    generated = []
    emailed_count = 0
    failed = []

    if conn:
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM events WHERE event_id = %s", (event_id,))
        event = cursor.fetchone()

        if event:
            for alumni_id in alumni_ids:
                cursor.execute("SELECT alumni_id, name, email FROM alumni WHERE alumni_id = %s", (alumni_id,))
                alumnus = cursor.fetchone()
                if not alumnus:
                    continue

                event_for_pdf = dict(event)
                if event.get('event_time'):
                    total_seconds = int(event['event_time'].total_seconds())
                    hh, mm = (total_seconds // 3600) % 24, (total_seconds % 3600) // 60
                    event_for_pdf['event_time_display'] = f"{hh:02d}:{mm:02d}"

                pdf_filename = generate_invitation_pdf(alumnus, event_for_pdf)
                pdf_path = os.path.join('pdfs', pdf_filename)

                pdf_status = 'generated'
                if send_email_flag:
                    email_subject = f"You're Invited: {event['title']}"
                    success, error = send_email_with_attachment(
                        to_email=alumnus['email'],
                        subject=email_subject,
                        body=(f"Dear {alumnus['name']},\n\n"
                              f"Please find attached your personalized invitation for "
                              f"\"{event['title']}\". Log in to the Alumni Portal to RSVP.\n\n"
                              f"Regards,\nGLS University Alumni Cell"),
                        attachment_path=pdf_path,
                        attachment_filename=pdf_filename
                    )
                    if success:
                        pdf_status = 'sent'
                        emailed_count += 1
                    else:
                        pdf_status = 'failed'
                        failed.append(f"{alumnus['email']} ({error})")

                    _log_email(
                        recipient_email=alumnus['email'],
                        subject=email_subject,
                        purpose='event_invitation',
                        status='sent' if success else 'failed',
                        error_message=error,
                        alumni_id=alumnus['alumni_id'],
                        event_id=event_id
                    )

                    time_module.sleep(SEND_DELAY_SECONDS)

                cursor.execute(
                    """INSERT INTO invitations (alumni_id, event_id, pdf_filename, status)
                       VALUES (%s, %s, %s, %s)""",
                    (alumnus['alumni_id'], event_id, pdf_filename, pdf_status)
                )
                conn.commit()
                generated.append({'alumni_id': alumnus['alumni_id'], 'name': alumnus['name'], 'email': alumnus['email'], 'pdf_filename': pdf_filename})

        cursor.close()
        conn.close()

    status = 'PASS' if generated else 'FAIL'
    summary = f"{len(generated)} PDF(s) generated" + (f", {emailed_count} emailed, {len(failed)} failed" if send_email_flag else ".")
    _log_automation('event_invitation', status, summary, triggered_by)
    _write_result_json(result_path, {'generated': generated, 'emailed_count': emailed_count, 'failed': failed})
    return status


# ============================================
# Task 4: Bulk Announcement Email
# ============================================
def run_bulk_announcement(alumni_ids_csv, subject, message, result_path, triggered_by=None):
    """Keyword: Run Bulk Announcement
    Sends a custom subject/message email to each selected alumnus --
    for general announcements not tied to a specific event invitation."""
    from utils.email_handler import send_email

    alumni_ids = [a.strip() for a in alumni_ids_csv.split(',') if a.strip()]

    conn = get_db_connection()
    sent_count = 0
    failed = []

    if conn:
        cursor = conn.cursor(dictionary=True)
        for alumni_id in alumni_ids:
            cursor.execute("SELECT alumni_id, name, email FROM alumni WHERE alumni_id = %s", (alumni_id,))
            alumnus = cursor.fetchone()
            if not alumnus:
                continue

            personalized_message = f"Dear {alumnus['name']},\n\n{message}\n\nRegards,\nGLS University Alumni Cell"
            success, error = send_email(alumnus['email'], subject, personalized_message)

            if success:
                sent_count += 1
            else:
                failed.append(f"{alumnus['email']} ({error})")

            _log_email(
                recipient_email=alumnus['email'],
                subject=subject,
                purpose='bulk_announcement',
                status='sent' if success else 'failed',
                error_message=error,
                alumni_id=alumnus['alumni_id']
            )

            time_module.sleep(SEND_DELAY_SECONDS)

        cursor.close()
        conn.close()

    status = 'PASS' if sent_count > 0 else 'FAIL'
    summary = f"{sent_count} announcement email(s) sent, {len(failed)} failed."
    _log_automation('bulk_announcement', status, summary, triggered_by)
    _write_result_json(result_path, {'sent_count': sent_count, 'failed': failed})
    return status


# ============================================
# Task 5: Send Composed Invitation Emails (with variable substitution)
# ============================================
def run_send_composed_emails(alumni_ids_csv, event_id, subject, body, result_path, triggered_by=None):
    """Keyword: Run Send Composed Emails
    Sends a subject/body template (with {{alumni_name}}, {{batch_year}},
    {{department}}, {{event_name}}, {{event_date}} placeholders) to each
    selected alumnus, substituting their own details. Attaches that
    alumnus's already-generated PDF invitation for this event if one
    exists, and marks the invitation as 'sent'."""
    from utils.email_handler import send_email, send_email_with_attachment

    alumni_ids = [a.strip() for a in alumni_ids_csv.split(',') if a.strip()]

    conn = get_db_connection()
    sent_count = 0
    failed = []

    if conn:
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM events WHERE event_id = %s", (event_id,))
        event = cursor.fetchone()
        event_date_str = event['event_date'].strftime('%B %d, %Y') if event and event.get('event_date') else ''
        event_title = event['title'] if event else ''

        for alumni_id in alumni_ids:
            cursor.execute("SELECT alumni_id, name, email, department, graduation_year FROM alumni WHERE alumni_id = %s", (alumni_id,))
            alumnus = cursor.fetchone()
            if not alumnus:
                continue

            personalized_subject = (subject
                .replace('{{alumni_name}}', alumnus['name'] or '')
                .replace('{{event_name}}', event_title)
                .replace('{{batch_year}}', str(alumnus['graduation_year'] or ''))
                .replace('{{department}}', alumnus['department'] or '')
                .replace('{{event_date}}', event_date_str))

            personalized_body = (body
                .replace('{{alumni_name}}', alumnus['name'] or '')
                .replace('{{event_name}}', event_title)
                .replace('{{batch_year}}', str(alumnus['graduation_year'] or ''))
                .replace('{{department}}', alumnus['department'] or '')
                .replace('{{event_date}}', event_date_str))

            cursor.execute(
                "SELECT invitation_id, pdf_filename FROM invitations WHERE alumni_id = %s AND event_id = %s ORDER BY generated_at DESC LIMIT 1",
                (alumnus['alumni_id'], event_id)
            )
            invitation = cursor.fetchone()

            if invitation and invitation.get('pdf_filename'):
                pdf_path = os.path.join('pdfs', invitation['pdf_filename'])
                success, error = send_email_with_attachment(
                    to_email=alumnus['email'], subject=personalized_subject, body=personalized_body,
                    attachment_path=pdf_path, attachment_filename=invitation['pdf_filename']
                )
            else:
                success, error = send_email(alumnus['email'], personalized_subject, personalized_body)

            if success:
                sent_count += 1
                if invitation:
                    cursor.execute("UPDATE invitations SET status = 'sent' WHERE invitation_id = %s", (invitation['invitation_id'],))
                    conn.commit()
            else:
                failed.append(f"{alumnus['email']} ({error})")

            _log_email(
                recipient_email=alumnus['email'],
                subject=personalized_subject,
                purpose='event_invitation',
                status='sent' if success else 'failed',
                error_message=error,
                alumni_id=alumnus['alumni_id'],
                event_id=event_id
            )

            time_module.sleep(SEND_DELAY_SECONDS)

        cursor.close()
        conn.close()

    status = 'PASS' if sent_count > 0 else 'FAIL'
    summary = f"{sent_count} composed invitation email(s) sent, {len(failed)} failed."
    _log_automation('event_invitation', status, summary, triggered_by)
    _write_result_json(result_path, {'sent_count': sent_count, 'failed': failed})
    return status


# ============================================
# Task 6: Generate Dashboard Analytics
# ============================================
def run_generate_analytics(result_path, triggered_by=None):
    """Keyword: Run Generate Analytics
    Computes 'Invitations Sent Per Month' (delivered vs failed, last 8
    months) and overall 'Email Status' (delivered / failed / pending)
    from email_logs and invitations, then saves one snapshot row into
    dashboard_analytics for the dashboard to read and draw."""
    import json as json_module

    conn = get_db_connection()
    monthly = []
    email_status = {'delivered': 0, 'failed': 0, 'pending': 0}

    if conn:
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            """SELECT DATE_FORMAT(sent_at, '%Y-%m') AS month,
                      SUM(status = 'sent') AS delivered,
                      SUM(status = 'failed') AS failed
               FROM email_logs
               WHERE sent_at >= DATE_SUB(CURDATE(), INTERVAL 8 MONTH)
               GROUP BY month
               ORDER BY month ASC"""
        )
        monthly = cursor.fetchall()

        cursor.execute("SELECT COUNT(*) AS c FROM email_logs WHERE status = 'sent'")
        email_status['delivered'] = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM email_logs WHERE status = 'failed'")
        email_status['failed'] = cursor.fetchone()['c']

        cursor.execute("SELECT COUNT(*) AS c FROM invitations WHERE status = 'generated'")
        email_status['pending'] = cursor.fetchone()['c']

        snapshot = {'monthly': monthly, 'email_status': email_status}
        cursor.execute(
            """INSERT INTO dashboard_analytics (id, snapshot_json)
               VALUES (1, %s)
               ON DUPLICATE KEY UPDATE snapshot_json = VALUES(snapshot_json)""",
            (json_module.dumps(snapshot, default=str),)
        )
        conn.commit()
        cursor.close()
        conn.close()

    status = 'PASS'
    summary = f"Analytics generated: {len(monthly)} month(s) of data, {email_status['delivered']} delivered, {email_status['failed']} failed, {email_status['pending']} pending."
    _log_automation('generate_analytics', status, summary, triggered_by)
    _write_result_json(result_path, {'monthly': monthly, 'email_status': email_status})
    return status