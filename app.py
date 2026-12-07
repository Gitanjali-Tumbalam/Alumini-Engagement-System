import os
import time
from datetime import datetime, time as dtime
from flask import Flask, render_template, request, redirect, url_for, session, flash, send_file
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename
from functools import wraps
from db import get_db_connection
from utils.excel_handler import process_alumni_excel, EMAIL_REGEX
from utils.email_handler import generate_password_from_name, SEND_DELAY_SECONDS
from utils.pdf_generator import PDF_OUTPUT_FOLDER
from utils.robot_runner import run_robot_task
import io
import zipfile

app = Flask(__name__)
app.config['SECRET_KEY'] = 'change-this-later'  # move to env var before deployment

UPLOAD_FOLDER = 'uploads'
LOG_FOLDER = 'logs'
ALLOWED_EXCEL_EXTENSIONS = {'xlsx', 'csv'}
EVENT_BANNER_FOLDER = os.path.join('static', 'uploads', 'events')
ALLOWED_IMAGE_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp'}


@app.template_filter('format_time')
def format_time_filter(value):
    """
    mysql-connector-python returns MySQL TIME columns as datetime.timedelta,
    not datetime.time (since MySQL TIME can exceed 24 hours). This safely
    converts either type -- or None -- into a clean 'HH:MM' string, and an
    'HH:MM' string for pre-filling an <input type="time"> field.
    """
    if value is None:
        return ''
    if isinstance(value, str):
        return value[:5]
    total_seconds = int(value.total_seconds()) if hasattr(value, 'total_seconds') else 0
    hours = (total_seconds // 3600) % 24
    minutes = (total_seconds % 3600) // 60
    return f"{hours:02d}:{minutes:02d}"


@app.template_filter('display_time')
def display_time_filter(value):
    """Same as format_time but returns a friendlier 12-hour display, e.g. '2:30 PM'."""
    hhmm = format_time_filter(value)
    if not hhmm:
        return ''
    hours, minutes = map(int, hhmm.split(':'))
    period = 'AM' if hours < 12 else 'PM'
    display_hour = hours % 12
    if display_hour == 0:
        display_hour = 12
    return f"{display_hour}:{minutes:02d} {period}"


def is_event_upcoming(event_date, event_time):
    """
    True if the event's actual date+time hasn't passed yet.
    A plain `event_date >= today` comparison is wrong once the event's
    day has arrived -- an event today at 10 AM would still show as
    "Upcoming" all the way until midnight even at 8 PM. This combines
    the date with the time (if set) and compares against right now.
    event_time may be a timedelta (how mysql-connector returns MySQL
    TIME columns) or None (all-day event -- treated as upcoming until
    the end of that day).
    """
    if event_date is None:
        return False
    now = datetime.now()
    if event_time:
        total_seconds = int(event_time.total_seconds()) if hasattr(event_time, 'total_seconds') else 0
        hh = (total_seconds // 3600) % 24
        mm = (total_seconds % 3600) // 60
        event_dt = datetime.combine(event_date, dtime(hour=hh, minute=mm))
    else:
        event_dt = datetime.combine(event_date, dtime(hour=23, minute=59, second=59))
    return event_dt >= now


app.jinja_env.globals['is_event_upcoming'] = is_event_upcoming


# ============================================
# Auth guard decorators
# ============================================
def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get('admin_id'):
            flash('Please log in as admin to continue.', 'warning')
            return redirect(url_for('admin_login'))
        return f(*args, **kwargs)
    return decorated


def alumni_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get('alumni_id'):
            flash('Please log in to continue.', 'warning')
            return redirect(url_for('alumni_login'))
        return f(*args, **kwargs)
    return decorated


# ============================================
# Helpers
# ============================================
def allowed_excel_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXCEL_EXTENSIONS


def allowed_image_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_IMAGE_EXTENSIONS


def time_ago(dt):
    """Converts a datetime into a human-readable 'X ago' string."""
    if not dt:
        return ''
    diff = datetime.now() - dt
    seconds = diff.total_seconds()
    if seconds < 60:
        return 'just now'
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{minutes} min ago"
    hours = int(minutes // 60)
    if hours < 24:
        return f"{hours} hr{'s' if hours != 1 else ''} ago"
    days = int(hours // 24)
    if days == 1:
        return 'Yesterday'
    if days < 7:
        return f"{days} days ago"
    return dt.strftime('%b %d, %Y')


def write_upload_log(filename, result):
    """Writes a plain-text log entry for this upload.
    NOTE: this is a simple placeholder log. Real structured
    Automation Logs (via Robot Framework) come in Phase 10."""
    os.makedirs(LOG_FOLDER, exist_ok=True)
    log_path = os.path.join(LOG_FOLDER, 'upload_log.txt')
    with open(log_path, 'a') as f:
        f.write(f"\n[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] Upload: {filename}\n")
        f.write(f"  Total rows: {result['total_rows']}\n")
        f.write(f"  Added: {len(result['added'])}\n")
        f.write(f"  Skipped duplicates: {len(result['skipped_duplicates'])}\n")
        f.write(f"  Errors: {len(result['errors'])}\n")
        for e in result['errors']:
            f.write(f"    - {e}\n")


# ============================================
# Public Routes
# ============================================
@app.route('/')
def home():
    return render_template('index.html')


# ============================================
# Admin Auth
# ============================================
@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')

        conn = get_db_connection()
        if not conn:
            flash('Database connection failed. Check MySQL config.', 'danger')
            return render_template('admin_login.html')

        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            "SELECT * FROM admin WHERE username = %s OR email = %s",
            (username, username)
        )
        admin = cursor.fetchone()
        cursor.close()
        conn.close()

        if admin and check_password_hash(admin['password_hash'], password):
            session['admin_id'] = admin['admin_id']
            session['admin_username'] = admin['username']
            flash('Welcome back, admin!', 'success')
            return redirect(url_for('admin_dashboard'))
        else:
            flash('Invalid username or password.', 'danger')

    return render_template('admin_login.html')


@app.route('/admin/dashboard')
@admin_required
def admin_dashboard():
    conn = get_db_connection()

    # Default/empty state -- used if DB connection fails, so the page
    # never crashes and always shows honest zero-state instead of fake numbers
    stats = {
        'total_alumni': 0, 'total_alumni_delta': 'No data',
        'total_events': 0, 'total_events_delta': 'No data',
        'invitations_sent': 0, 'pending_invitations': 0,
        'successful_emails': 0, 'failed_emails': 0,
    }
    chart_alumni_by_year = {'labels': [], 'data': []}
    chart_alumni_by_dept = {'labels': [], 'data': []}
    recent_activity = []
    analytics_monthly = []
    analytics_email_status = None
    analytics_generated_at = None

    if not conn:
        flash('Database connection failed. Dashboard showing empty state.', 'danger')
        return render_template(
            'admin_dashboard.html',
            admin_username=session.get('admin_username'),
            stats=stats,
            chart_alumni_by_year=chart_alumni_by_year,
            chart_alumni_by_dept=chart_alumni_by_dept,
            recent_activity=recent_activity,
            analytics_monthly=analytics_monthly,
            analytics_email_status=analytics_email_status,
            analytics_generated_at=analytics_generated_at
        )

    cursor = conn.cursor(dictionary=True)
    first_of_month = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    # ---------- Total Alumni ----------
    cursor.execute("SELECT COUNT(*) AS c FROM alumni")
    stats['total_alumni'] = cursor.fetchone()['c']

    cursor.execute("SELECT COUNT(*) AS c FROM alumni WHERE created_at >= %s", (first_of_month,))
    new_alumni = cursor.fetchone()['c']
    stats['total_alumni_delta'] = f"+{new_alumni} this month" if new_alumni else "No new alumni this month"

    # ---------- Total Events ----------
    cursor.execute("SELECT COUNT(*) AS c FROM events")
    stats['total_events'] = cursor.fetchone()['c']

    cursor.execute("SELECT COUNT(*) AS c FROM events WHERE created_at >= %s", (first_of_month,))
    new_events = cursor.fetchone()['c']
    stats['total_events_delta'] = f"+{new_events} this month" if new_events else "No new events this month"

    # ---------- Invitations / Emails ----------
    # `invitations` and `email_logs` tables both exist now (Phase 7 & 11).
    cursor.execute("SELECT COUNT(*) AS c FROM invitations WHERE status = 'sent'")
    stats['invitations_sent'] = cursor.fetchone()['c']

    cursor.execute("SELECT COUNT(*) AS c FROM invitations WHERE status = 'generated'")
    stats['pending_invitations'] = cursor.fetchone()['c']

    cursor.execute("SELECT COUNT(*) AS c FROM email_logs WHERE status = 'sent'")
    stats['successful_emails'] = cursor.fetchone()['c']

    cursor.execute("SELECT COUNT(*) AS c FROM email_logs WHERE status = 'failed'")
    stats['failed_emails'] = cursor.fetchone()['c']

    # ---------- Alumni by Graduation Year ----------
    cursor.execute(
        """SELECT graduation_year, COUNT(*) AS c FROM alumni
           WHERE graduation_year IS NOT NULL
           GROUP BY graduation_year ORDER BY graduation_year ASC"""
    )
    rows = cursor.fetchall()
    chart_alumni_by_year = {
        'labels': [str(r['graduation_year']) for r in rows],
        'data': [r['c'] for r in rows]
    }

    # ---------- Alumni by Department ----------
    cursor.execute(
        """SELECT department, COUNT(*) AS c FROM alumni
           WHERE department IS NOT NULL AND department != ''
           GROUP BY department ORDER BY c DESC"""
    )
    rows = cursor.fetchall()
    chart_alumni_by_dept = {
        'labels': [r['department'] for r in rows],
        'data': [r['c'] for r in rows]
    }

    # ---------- Recent Activity (alumni added + events created, merged) ----------
    activity_items = []

    cursor.execute(
        "SELECT name, created_at FROM alumni ORDER BY created_at DESC LIMIT 5"
    )
    for r in cursor.fetchall():
        activity_items.append({
            'color': '#f59e0b',
            'title': 'Alumni added',
            'desc': f"{r['name']} was added to the system",
            'timestamp': r['created_at']
        })

    cursor.execute(
        "SELECT title, created_at FROM events ORDER BY created_at DESC LIMIT 5"
    )
    for r in cursor.fetchall():
        activity_items.append({
            'color': '#16a34a',
            'title': 'Event created',
            'desc': r['title'],
            'timestamp': r['created_at']
        })

    activity_items.sort(key=lambda x: x['timestamp'], reverse=True)
    recent_activity = [
        {**item, 'time_ago': time_ago(item['timestamp'])}
        for item in activity_items[:6]
    ]

    # ---------- Robot-generated analytics snapshot ----------
    cursor.execute("SELECT snapshot_json, generated_at FROM dashboard_analytics WHERE id = 1")
    snap = cursor.fetchone()
    if snap:
        import json as json_module
        data = json_module.loads(snap['snapshot_json'])
        analytics_monthly = data.get('monthly', [])
        analytics_email_status = data.get('email_status')
        analytics_generated_at = snap['generated_at']

    cursor.close()
    conn.close()

    return render_template(
        'admin_dashboard.html',
        admin_username=session.get('admin_username'),
        stats=stats,
        chart_alumni_by_year=chart_alumni_by_year,
        chart_alumni_by_dept=chart_alumni_by_dept,
        recent_activity=recent_activity,
        analytics_monthly=analytics_monthly,
        analytics_email_status=analytics_email_status,
        analytics_generated_at=analytics_generated_at
    )


@app.route('/admin/dashboard/generate-analytics', methods=['POST'])
@admin_required
def admin_dashboard_generate_analytics():
    """Runs the 'generate_analytics' Robot Framework task to refresh the
    'Invitations Sent Per Month' and 'Email Status' charts on the dashboard."""
    success, result, report_path = run_robot_task(
        'generate_analytics.robot',
        {},
        triggered_by=session.get('admin_id')
    )
    if success:
        flash(f'Analytics refreshed. '
              f'<a href="{url_for("admin_automation_logs")}">View automation log</a>', 'success')
    else:
        flash('Analytics generation failed. See Automation Logs for details.', 'danger')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/alumni')
@admin_required
def admin_alumni():
    search = request.args.get('search', '').strip()
    department_filter = request.args.get('department', '').strip()
    year_filter = request.args.get('graduation_year', '').strip()
    page = request.args.get('page', 1, type=int)
    per_page = 10

    alumni_list = []
    total_count = 0
    departments = []
    grad_years = []

    conn = get_db_connection()
    if conn:
        cursor = conn.cursor(dictionary=True)

        # ---------- Build dynamic WHERE clause ----------
        where_clauses = []
        params = []

        if search:
            where_clauses.append("(name LIKE %s OR email LIKE %s)")
            params.extend([f"%{search}%", f"%{search}%"])
        if department_filter:
            where_clauses.append("department = %s")
            params.append(department_filter)
        if year_filter:
            where_clauses.append("graduation_year = %s")
            params.append(year_filter)

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        # ---------- Total count (for pagination) ----------
        cursor.execute(f"SELECT COUNT(*) AS c FROM alumni {where_sql}", params)
        total_count = cursor.fetchone()['c']

        total_pages = max(1, (total_count + per_page - 1) // per_page)
        page = max(1, min(page, total_pages))
        offset = (page - 1) * per_page

        # ---------- Paginated results ----------
        cursor.execute(
            f"""SELECT alumni_id, name, email, department, graduation_year, phone,
                       must_change_password, created_at
                FROM alumni {where_sql}
                ORDER BY created_at DESC
                LIMIT %s OFFSET %s""",
            params + [per_page, offset]
        )
        alumni_list = cursor.fetchall()

        # ---------- Filter dropdown options ----------
        cursor.execute("SELECT DISTINCT department FROM alumni WHERE department IS NOT NULL AND department != '' ORDER BY department")
        departments = [r['department'] for r in cursor.fetchall()]

        cursor.execute("SELECT DISTINCT graduation_year FROM alumni WHERE graduation_year IS NOT NULL ORDER BY graduation_year DESC")
        grad_years = [r['graduation_year'] for r in cursor.fetchall()]

        cursor.close()
        conn.close()
    else:
        flash('Database connection failed. Check MySQL config.', 'danger')
        total_pages = 1
        page = 1

    return render_template(
        'admin_alumni.html',
        admin_username=session.get('admin_username'),
        alumni_list=alumni_list,
        departments=departments,
        grad_years=grad_years,
        search=search,
        department_filter=department_filter,
        year_filter=year_filter,
        page=page,
        total_pages=total_pages,
        total_count=total_count
    )


@app.route('/admin/alumni/send-invitations', methods=['POST'])
@admin_required
def admin_alumni_send_invitations():
    """
    Runs the 'send_credentials' Robot Framework task, which:
      1. Generates a temp password from each alumnus's first name (e.g. 'gitanjali@123')
      2. Hashes it and stores it, sets must_change_password = TRUE
      3. Emails them their login URL + credentials via SMTP
    Robot Framework produces its own log.html/report.html for this run,
    and the outcome is recorded in automation_logs (viewable under
    Admin -> Automation Logs).
    """
    selected_ids = request.form.getlist('alumni_ids')

    if not selected_ids:
        flash('No alumni selected.', 'warning')
        return redirect(url_for('admin_alumni'))

    login_url = url_for('alumni_login', _external=True)

    success, result, report_path = run_robot_task(
        'send_credentials.robot',
        {'ALUMNI_IDS': ','.join(selected_ids), 'LOGIN_URL': login_url},
        triggered_by=session.get('admin_id')
    )

    sent_count = result.get('sent_count', 0)
    failed = result.get('failed', [])

    if sent_count:
        flash(f'Invitation email sent to {sent_count} alumnus/alumni. '
              f'<a href="{url_for("admin_automation_logs")}">View automation log</a>', 'success')
    if failed:
        flash(f"{len(failed)} email(s) failed to send: {'; '.join(failed[:5])}"
              f"{' ...' if len(failed) > 5 else ''}", 'danger')
    if not sent_count and not failed:
        flash('Automation task did not complete. See Automation Logs for details.', 'danger')

    return redirect(url_for('admin_alumni'))


@app.route('/admin/alumni/add', methods=['GET', 'POST'])
@admin_required
def admin_alumni_add():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        email = request.form.get('email', '').strip().lower()
        department = request.form.get('department', '').strip()
        graduation_year = request.form.get('graduation_year', '').strip()
        phone = request.form.get('phone', '').strip()

        if not name or not email:
            flash('Name and email are required.', 'danger')
            return render_template('admin_alumni_form.html', admin_username=session.get('admin_username'), alumnus=None, mode='add')

        conn = get_db_connection()
        if not conn:
            flash('Database connection failed. Check MySQL config.', 'danger')
            return render_template('admin_alumni_form.html', admin_username=session.get('admin_username'), alumnus=None, mode='add')

        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT alumni_id FROM alumni WHERE email = %s", (email,))
        if cursor.fetchone():
            flash(f'An alumnus with email "{email}" already exists.', 'danger')
            cursor.close()
            conn.close()
            return render_template('admin_alumni_form.html', admin_username=session.get('admin_username'), alumnus=None, mode='add')

        temp_password = generate_password_from_name(name)
        password_hash = generate_password_hash(temp_password)

        cursor.execute(
            """INSERT INTO alumni (name, email, password_hash, department, graduation_year, phone, must_change_password)
               VALUES (%s, %s, %s, %s, %s, %s, TRUE)""",
            (name, email, password_hash, department, graduation_year or None, phone)
        )
        conn.commit()
        cursor.close()
        conn.close()

        flash(f'Alumnus "{name}" added. Temporary password: {temp_password} (shown once — share it securely).', 'success')
        return redirect(url_for('admin_alumni'))

    return render_template('admin_alumni_form.html', admin_username=session.get('admin_username'), alumnus=None, mode='add')


@app.route('/admin/alumni/edit/<int:alumni_id>', methods=['GET', 'POST'])
@admin_required
def admin_alumni_edit(alumni_id):
    conn = get_db_connection()
    if not conn:
        flash('Database connection failed. Check MySQL config.', 'danger')
        return redirect(url_for('admin_alumni'))

    cursor = conn.cursor(dictionary=True)

    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        email = request.form.get('email', '').strip().lower()
        department = request.form.get('department', '').strip()
        graduation_year = request.form.get('graduation_year', '').strip()
        phone = request.form.get('phone', '').strip()

        if not name or not email:
            flash('Name and email are required.', 'danger')
            cursor.close()
            conn.close()
            return redirect(url_for('admin_alumni_edit', alumni_id=alumni_id))

        cursor.execute("SELECT alumni_id FROM alumni WHERE email = %s AND alumni_id != %s", (email, alumni_id))
        if cursor.fetchone():
            flash(f'Another alumnus already uses email "{email}".', 'danger')
            cursor.close()
            conn.close()
            return redirect(url_for('admin_alumni_edit', alumni_id=alumni_id))

        cursor.execute(
            """UPDATE alumni SET name=%s, email=%s, department=%s, graduation_year=%s, phone=%s
               WHERE alumni_id=%s""",
            (name, email, department, graduation_year or None, phone, alumni_id)
        )
        conn.commit()
        cursor.close()
        conn.close()

        flash(f'Alumnus "{name}" updated successfully.', 'success')
        return redirect(url_for('admin_alumni'))

    cursor.execute("SELECT * FROM alumni WHERE alumni_id = %s", (alumni_id,))
    alumnus = cursor.fetchone()
    cursor.close()
    conn.close()

    if not alumnus:
        flash('Alumnus not found.', 'danger')
        return redirect(url_for('admin_alumni'))

    return render_template('admin_alumni_form.html', admin_username=session.get('admin_username'), alumnus=alumnus, mode='edit')


@app.route('/admin/alumni/delete/<int:alumni_id>', methods=['POST'])
@admin_required
def admin_alumni_delete(alumni_id):
    conn = get_db_connection()
    if not conn:
        flash('Database connection failed. Check MySQL config.', 'danger')
        return redirect(url_for('admin_alumni'))

    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT name FROM alumni WHERE alumni_id = %s", (alumni_id,))
    alumnus = cursor.fetchone()

    if alumnus:
        cursor.execute("DELETE FROM alumni WHERE alumni_id = %s", (alumni_id,))
        conn.commit()
        flash(f'Alumnus "{alumnus["name"]}" deleted.', 'success')
    else:
        flash('Alumnus not found.', 'danger')

    cursor.close()
    conn.close()
    return redirect(url_for('admin_alumni'))


@app.route('/admin/upload-excel')
@admin_required
def admin_upload_excel():
    return render_template(
        'admin_upload.html',
        admin_username=session.get('admin_username'),
        upload_result=None
    )


@app.route('/admin/alumni/template')
@admin_required
def admin_alumni_template():
    """Generates and serves a sample Excel file with the correct
    headers + one example row, so admins know the exact format.
    Uses openpyxl directly (no pandas) -- see note in excel_handler.py."""
    import io
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = 'Alumni'
    ws.append(['name', 'email', 'department', 'graduation_year', 'phone'])
    ws.append(['Priya Sharma', 'priya.sharma@example.com', 'Computer Science', 2022, '9876543210'])

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    return send_file(
        output,
        as_attachment=True,
        download_name='alumni_upload_template.xlsx',
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )


@app.route('/admin/alumni/upload', methods=['POST'])
@admin_required
def admin_alumni_upload():
    file = request.files.get('excel_file')

    if not file or file.filename == '':
        flash('No file selected.', 'danger')
        return redirect(url_for('admin_upload_excel'))

    if not allowed_excel_file(file.filename):
        flash('Invalid file type. Please upload an .xlsx or .csv file.', 'danger')
        return redirect(url_for('admin_upload_excel'))

    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    filename = secure_filename(file.filename)
    filepath = os.path.join(UPLOAD_FOLDER, filename)
    file.save(filepath)

    # Runs the 'excel_import' Robot Framework task -- Robot produces its
    # own log.html/report.html for this run, and the outcome is recorded
    # in automation_logs (viewable under Admin -> Automation Logs).
    success, result, report_path = run_robot_task(
        'excel_import.robot',
        {'FILEPATH': os.path.abspath(filepath)},
        triggered_by=session.get('admin_id')
    )
    write_upload_log(filename, result)

    if result.get('added'):
        flash(
            f"{len(result['added'])} alumni added successfully. "
            f"Each was assigned a temporary password (firstname@123 pattern) — "
            f"see the table below. Alumni must change their password after first login.",
            'success'
        )
    if result.get('skipped_duplicates'):
        flash(f"{len(result['skipped_duplicates'])} duplicate email(s) skipped.", 'warning')
    if result.get('errors'):
        flash(f"{len(result['errors'])} row(s) had errors — see details below.", 'danger')
    if not result.get('added') and not result.get('errors') and not result.get('skipped_duplicates'):
        flash('Automation task did not complete. Check that Robot Framework is installed '
              f'(pip install robotframework) — see <a href="{url_for("admin_automation_logs")}">Automation Logs</a>.', 'danger')

    return render_template(
        'admin_upload.html',
        admin_username=session.get('admin_username'),
        upload_result=result
    )


@app.route('/admin/events')
@admin_required
def admin_events():
    conn = get_db_connection()
    events_list = []
    if conn:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """SELECT event_id, title, description, event_date, event_time,
                      venue, banner_image, created_at
               FROM events ORDER BY event_date ASC"""
        )
        events_list = cursor.fetchall()
        cursor.close()
        conn.close()
    else:
        flash('Database connection failed. Check MySQL config.', 'danger')

    today = datetime.now().date()
    return render_template(
        'admin_events.html',
        admin_username=session.get('admin_username'),
        events_list=events_list,
        today=today
    )


@app.route('/admin/events/create', methods=['GET', 'POST'])
@admin_required
def admin_event_create():
    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        description = request.form.get('description', '').strip()
        event_date = request.form.get('event_date', '')
        event_time = request.form.get('event_time', '') or None
        venue = request.form.get('venue', '').strip()

        if not title or not event_date:
            flash('Title and event date are required.', 'danger')
            return render_template('admin_event_form.html', admin_username=session.get('admin_username'), event=None, mode='create')

        banner_filename = None
        banner_file = request.files.get('banner_image')
        if banner_file and banner_file.filename:
            if not allowed_image_file(banner_file.filename):
                flash('Invalid image type. Use PNG, JPG, JPEG, or WEBP.', 'danger')
                return render_template('admin_event_form.html', admin_username=session.get('admin_username'), event=None, mode='create')
            os.makedirs(EVENT_BANNER_FOLDER, exist_ok=True)
            banner_filename = secure_filename(f"{datetime.now().timestamp()}_{banner_file.filename}")
            banner_file.save(os.path.join(EVENT_BANNER_FOLDER, banner_filename))

        conn = get_db_connection()
        if not conn:
            flash('Database connection failed. Check MySQL config.', 'danger')
            return render_template('admin_event_form.html', admin_username=session.get('admin_username'), event=None, mode='create')

        cursor = conn.cursor()
        cursor.execute(
            """INSERT INTO events (title, description, event_date, event_time, venue, banner_image, created_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (title, description, event_date, event_time, venue, banner_filename, session.get('admin_id'))
        )
        conn.commit()
        cursor.close()
        conn.close()

        flash(f'Event "{title}" created successfully.', 'success')
        return redirect(url_for('admin_events'))

    return render_template('admin_event_form.html', admin_username=session.get('admin_username'), event=None, mode='create')


@app.route('/admin/events/edit/<int:event_id>', methods=['GET', 'POST'])
@admin_required
def admin_event_edit(event_id):
    conn = get_db_connection()
    if not conn:
        flash('Database connection failed. Check MySQL config.', 'danger')
        return redirect(url_for('admin_events'))

    cursor = conn.cursor(dictionary=True)

    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        description = request.form.get('description', '').strip()
        event_date = request.form.get('event_date', '')
        event_time = request.form.get('event_time', '') or None
        venue = request.form.get('venue', '').strip()

        if not title or not event_date:
            flash('Title and event date are required.', 'danger')
            cursor.close()
            conn.close()
            return redirect(url_for('admin_event_edit', event_id=event_id))

        banner_file = request.files.get('banner_image')
        if banner_file and banner_file.filename:
            if not allowed_image_file(banner_file.filename):
                flash('Invalid image type. Use PNG, JPG, JPEG, or WEBP.', 'danger')
                cursor.close()
                conn.close()
                return redirect(url_for('admin_event_edit', event_id=event_id))
            os.makedirs(EVENT_BANNER_FOLDER, exist_ok=True)
            banner_filename = secure_filename(f"{datetime.now().timestamp()}_{banner_file.filename}")
            banner_file.save(os.path.join(EVENT_BANNER_FOLDER, banner_filename))
            cursor.execute(
                """UPDATE events SET title=%s, description=%s, event_date=%s,
                   event_time=%s, venue=%s, banner_image=%s WHERE event_id=%s""",
                (title, description, event_date, event_time, venue, banner_filename, event_id)
            )
        else:
            cursor.execute(
                """UPDATE events SET title=%s, description=%s, event_date=%s,
                   event_time=%s, venue=%s WHERE event_id=%s""",
                (title, description, event_date, event_time, venue, event_id)
            )

        conn.commit()
        cursor.close()
        conn.close()
        flash(f'Event "{title}" updated successfully.', 'success')
        return redirect(url_for('admin_events'))

    cursor.execute("SELECT * FROM events WHERE event_id = %s", (event_id,))
    event = cursor.fetchone()
    cursor.close()
    conn.close()

    if not event:
        flash('Event not found.', 'danger')
        return redirect(url_for('admin_events'))

    return render_template('admin_event_form.html', admin_username=session.get('admin_username'), event=event, mode='edit')


@app.route('/admin/events/delete/<int:event_id>', methods=['POST'])
@admin_required
def admin_event_delete(event_id):
    conn = get_db_connection()
    if not conn:
        flash('Database connection failed. Check MySQL config.', 'danger')
        return redirect(url_for('admin_events'))

    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT title, banner_image FROM events WHERE event_id = %s", (event_id,))
    event = cursor.fetchone()

    if event:
        cursor.execute("DELETE FROM events WHERE event_id = %s", (event_id,))
        conn.commit()
        # Clean up banner file if it exists
        if event.get('banner_image'):
            banner_path = os.path.join(EVENT_BANNER_FOLDER, event['banner_image'])
            if os.path.exists(banner_path):
                os.remove(banner_path)
        flash(f'Event "{event["title"]}" deleted.', 'success')
    else:
        flash('Event not found.', 'danger')

    cursor.close()
    conn.close()
    return redirect(url_for('admin_events'))


@app.route('/admin/segmentation')
@admin_required
def admin_segmentation():
    department_filter = request.args.get('department', '').strip()
    year_filter = request.args.get('graduation_year', '').strip()

    conn = get_db_connection()
    alumni_list = []
    departments = []
    grad_years = []
    events_list = []
    total_alumni = 0

    if conn:
        cursor = conn.cursor(dictionary=True)

        cursor.execute("SELECT COUNT(*) AS cnt FROM alumni")
        total_alumni = cursor.fetchone()['cnt']

        where_clauses = []
        params = []
        if department_filter:
            where_clauses.append("department = %s")
            params.append(department_filter)
        if year_filter:
            where_clauses.append("graduation_year = %s")
            params.append(year_filter)
        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        cursor.execute(
            f"""SELECT alumni_id, name, email, department, graduation_year
                FROM alumni {where_sql} ORDER BY name ASC""",
            params
        )
        alumni_list = cursor.fetchall()

        cursor.execute("SELECT DISTINCT department FROM alumni WHERE department IS NOT NULL AND department != '' ORDER BY department")
        departments = [r['department'] for r in cursor.fetchall()]

        cursor.execute("SELECT DISTINCT graduation_year FROM alumni WHERE graduation_year IS NOT NULL ORDER BY graduation_year DESC")
        grad_years = [r['graduation_year'] for r in cursor.fetchall()]

        cursor.execute("SELECT event_id, title FROM events ORDER BY event_date DESC")
        events_list = cursor.fetchall()

        cursor.close()
        conn.close()
    else:
        flash('Database connection failed. Check MySQL config.', 'danger')

    return render_template(
        'admin_segmentation.html',
        admin_username=session.get('admin_username'),
        alumni_list=alumni_list,
        departments=departments,
        grad_years=grad_years,
        events_list=events_list,
        total_alumni=total_alumni,
        selected_department=department_filter,
        selected_year=year_filter
    )


@app.route('/admin/bulk-emails')
@admin_required
def admin_bulk_emails():
    """
    Emails page: filter alumni by graduation year / department (same
    pattern as Segmentation), then compose a custom subject + message to
    send as a general announcement -- not tied to a specific event PDF.
    """
    department_filter = request.args.get('department', '').strip()
    year_filter = request.args.get('graduation_year', '').strip()

    conn = get_db_connection()
    alumni_list = []
    departments = []
    grad_years = []
    total_alumni = 0

    if conn:
        cursor = conn.cursor(dictionary=True)

        cursor.execute("SELECT COUNT(*) AS cnt FROM alumni")
        total_alumni = cursor.fetchone()['cnt']

        where_clauses = []
        params = []
        if department_filter:
            where_clauses.append("department = %s")
            params.append(department_filter)
        if year_filter:
            where_clauses.append("graduation_year = %s")
            params.append(year_filter)
        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        cursor.execute(
            f"""SELECT alumni_id, name, email, department, graduation_year
                FROM alumni {where_sql} ORDER BY name ASC""",
            params
        )
        alumni_list = cursor.fetchall()

        cursor.execute("SELECT DISTINCT department FROM alumni WHERE department IS NOT NULL AND department != '' ORDER BY department")
        departments = [r['department'] for r in cursor.fetchall()]

        cursor.execute("SELECT DISTINCT graduation_year FROM alumni WHERE graduation_year IS NOT NULL ORDER BY graduation_year DESC")
        grad_years = [r['graduation_year'] for r in cursor.fetchall()]

        cursor.close()
        conn.close()
    else:
        flash('Database connection failed. Check MySQL config.', 'danger')

    return render_template(
        'admin_bulk_emails.html',
        admin_username=session.get('admin_username'),
        alumni_list=alumni_list,
        departments=departments,
        grad_years=grad_years,
        total_alumni=total_alumni,
        selected_department=department_filter,
        selected_year=year_filter
    )


@app.route('/admin/bulk-emails/send', methods=['POST'])
@admin_required
def admin_bulk_emails_send():
    """Runs the 'bulk_announcement' Robot Framework task -- sends the
    composed subject/message to every selected alumnus and logs each
    attempt to email_logs (and the run itself to automation_logs)."""
    selected_ids = request.form.getlist('alumni_ids')
    subject = request.form.get('subject', '').strip()
    message = request.form.get('message', '').strip()

    if not selected_ids:
        flash('No alumni selected.', 'warning')
        return redirect(url_for('admin_bulk_emails'))

    if not subject or not message:
        flash('Subject and message are both required.', 'warning')
        return redirect(url_for('admin_bulk_emails'))

    success, result, report_path = run_robot_task(
        'bulk_announcement.robot',
        {'ALUMNI_IDS': ','.join(selected_ids), 'SUBJECT': subject, 'MESSAGE': message},
        triggered_by=session.get('admin_id')
    )

    sent_count = result.get('sent_count', 0)
    failed = result.get('failed', [])

    if sent_count:
        flash(f'Announcement sent to {sent_count} alumnus/alumni. '
              f'<a href="{url_for("admin_automation_logs")}">View automation log</a>', 'success')
    if failed:
        flash(f"{len(failed)} email(s) failed to send: {'; '.join(failed[:5])}"
              f"{' ...' if len(failed) > 5 else ''}", 'danger')
    if not sent_count and not failed:
        flash('Automation task did not complete. See Automation Logs for details.', 'danger')

    return redirect(url_for('admin_bulk_emails'))


@app.route('/admin/emails-compose')
@admin_required
def admin_emails_compose():
    """
    Shows exactly the alumni just selected on Segmentation (handed off via
    session after Generate PDF Invitations), with their details, a
    recipient summary (valid/invalid email counts), and a template editor
    with insertable variables ({{alumni_name}}, {{batch_year}},
    {{department}}, {{event_name}}, {{event_date}}) to compose and send
    a personalized invitation email to this specific group.
    """
    alumni_ids = session.get('pending_email_alumni_ids', [])
    event_id = session.get('pending_email_event_id')

    if not alumni_ids or not event_id:
        flash('No recipients selected. Choose alumni and an event on Segmentation first.', 'warning')
        return redirect(url_for('admin_segmentation'))

    conn = get_db_connection()
    recipients = []
    event = None

    if conn:
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM events WHERE event_id = %s", (event_id,))
        event = cursor.fetchone()

        format_strings = ','.join(['%s'] * len(alumni_ids))
        cursor.execute(
            f"SELECT alumni_id, name, email, department, graduation_year FROM alumni WHERE alumni_id IN ({format_strings})",
            tuple(alumni_ids)
        )
        recipients = cursor.fetchall()
        cursor.close()
        conn.close()
    else:
        flash('Database connection failed. Check MySQL config.', 'danger')

    valid_count = sum(1 for r in recipients if EMAIL_REGEX.match(r['email'] or ''))
    invalid_count = len(recipients) - valid_count

    default_subject = f"You're Invited: {event['title']}" if event else "You're Invited"
    default_body = (
        "Dear {{alumni_name}},\n\n"
        "We are delighted to invite you to {{event_name}}!\n\n"
        f"Date: {event['event_date'].strftime('%B %d, %Y') if event and event.get('event_date') else '{{event_date}}'}\n"
        f"Venue: {event.get('venue') if event else ''}\n\n"
        "This is a wonderful opportunity to reconnect with your batchmates "
        "and celebrate our shared journey. Your personalized invitation is "
        "attached as a PDF.\n\n"
        "Please log in to the Alumni Portal to RSVP.\n\n"
        "Warm regards,\nGLS University Alumni Cell"
    )

    return render_template(
        'admin_emails_compose.html',
        admin_username=session.get('admin_username'),
        recipients=recipients,
        event=event,
        valid_count=valid_count,
        invalid_count=invalid_count,
        default_subject=default_subject,
        default_body=default_body
    )


@app.route('/admin/emails-compose/send', methods=['POST'])
@admin_required
def admin_emails_compose_send():
    """
    Sends the composed, variable-substituted email to every recipient
    still held in session from the Generate PDF Invitations step -- each
    alumnus's own already-generated PDF invitation is attached if found.
    Runs through Robot Framework (a 4th task) for consistency with every
    other send flow in the system.
    """
    alumni_ids = session.get('pending_email_alumni_ids', [])
    event_id = session.get('pending_email_event_id')
    subject = request.form.get('subject', '').strip()
    body = request.form.get('body', '').strip()

    if not alumni_ids or not event_id:
        flash('No recipients selected.', 'warning')
        return redirect(url_for('admin_segmentation'))

    if not subject or not body:
        flash('Subject and message are both required.', 'warning')
        return redirect(url_for('admin_emails_compose'))

    success, result, report_path = run_robot_task(
        'send_composed_emails.robot',
        {
            'ALUMNI_IDS': ','.join(str(a) for a in alumni_ids),
            'EVENT_ID': event_id,
            'SUBJECT': subject,
            'BODY': body
        },
        triggered_by=session.get('admin_id')
    )

    sent_count = result.get('sent_count', 0)
    failed = result.get('failed', [])

    if sent_count:
        flash(f'Invitation email sent to {sent_count} alumnus/alumni. '
              f'<a href="{url_for("admin_automation_logs")}">View automation log</a>', 'success')
    if failed:
        flash(f"{len(failed)} email(s) failed to send: {'; '.join(failed[:5])}"
              f"{' ...' if len(failed) > 5 else ''}", 'danger')
    if not sent_count and not failed:
        flash('Automation task did not complete. See Automation Logs for details.', 'danger')

    session.pop('pending_email_alumni_ids', None)
    session.pop('pending_email_event_id', None)

    return redirect(url_for('admin_invitations'))


@app.route('/admin/invitations/generate', methods=['POST'])
@admin_required
def admin_invitations_generate():
    """
    Runs the 'event_invitation' Robot Framework task with SEND_EMAIL=false,
    which generates a personalized PDF per selected alumnus and logs an
    `invitations` row for each. Robot Framework's own log.html/report.html
    and an automation_logs row are produced for this run (Admin -> Automation
    Logs). After generating, redirects to the PDF Invitations page so the
    new invitations are visible in the list (each individually downloadable,
    or all together via the "Download All as ZIP" button there).
    """
    selected_ids = request.form.getlist('alumni_ids')
    event_id = request.form.get('event_id', '').strip()

    if not selected_ids:
        flash('No alumni selected.', 'warning')
        return redirect(url_for('admin_segmentation'))

    if not event_id:
        flash('Please select an event before generating invitations.', 'warning')
        return redirect(url_for('admin_segmentation'))

    success, result, report_path = run_robot_task(
        'event_invitation.robot',
        {'ALUMNI_IDS': ','.join(selected_ids), 'EVENT_ID': event_id, 'SEND_EMAIL': 'false'},
        triggered_by=session.get('admin_id')
    )

    generated = result.get('generated', [])

    if not generated:
        errors = result.get('errors', [])
        error_detail = f" Details: {errors[0][:300]}" if errors else ""
        flash('No PDFs were generated. Check that Robot Framework is installed '
              f'(pip install robotframework) — see <a href="{url_for("admin_automation_logs")}">Automation Logs</a>.{error_detail}', 'danger')
        return redirect(url_for('admin_segmentation'))

    flash(f'{len(generated)} PDF invitation(s) generated successfully. '
          f'<a href="{url_for("admin_automation_logs")}">View automation log</a>', 'success')

    # Hand off the exact alumni + event just generated to the Emails
    # compose page, so the admin can immediately write and send the
    # invitation email to precisely this group (with their PDFs attached).
    session['pending_email_alumni_ids'] = [item['alumni_id'] for item in generated]
    session['pending_email_event_id'] = event_id

    return redirect(url_for('admin_emails_compose'))


@app.route('/admin/invitations/send-bulk-emails', methods=['POST'])
@admin_required
def admin_invitations_send_bulk_emails():
    """
    Runs the 'event_invitation' Robot Framework task with SEND_EMAIL=true --
    generates (or regenerates) each selected alumnus's PDF invitation for
    the chosen event and emails it as an attachment.
    """
    selected_ids = request.form.getlist('alumni_ids')
    event_id = request.form.get('event_id', '').strip()

    if not selected_ids:
        flash('No alumni selected.', 'warning')
        return redirect(url_for('admin_segmentation'))

    if not event_id:
        flash('Please select an event before sending invitations.', 'warning')
        return redirect(url_for('admin_segmentation'))

    success, result, report_path = run_robot_task(
        'event_invitation.robot',
        {'ALUMNI_IDS': ','.join(selected_ids), 'EVENT_ID': event_id, 'SEND_EMAIL': 'true'},
        triggered_by=session.get('admin_id')
    )

    emailed_count = result.get('emailed_count', 0)
    failed = result.get('failed', [])

    if emailed_count:
        flash(f'Invitation emails sent to {emailed_count} alumnus/alumni with PDF attached. '
              f'<a href="{url_for("admin_automation_logs")}">View automation log</a>', 'success')
    if failed:
        flash(f"{len(failed)} email(s) failed to send: {'; '.join(failed[:5])}"
              f"{' ...' if len(failed) > 5 else ''}", 'danger')
    if not emailed_count and not failed:
        flash('Automation task did not complete. See Automation Logs for details.', 'danger')

    return redirect(url_for('admin_segmentation'))


@app.route('/admin/invitations')
@admin_required
def admin_invitations():
    conn = get_db_connection()
    invitations_list = []
    if conn:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """SELECT i.invitation_id, i.pdf_filename, i.status, i.generated_at,
                      a.name AS alumni_name, a.email AS alumni_email,
                      e.title AS event_title
               FROM invitations i
               JOIN alumni a ON i.alumni_id = a.alumni_id
               JOIN events e ON i.event_id = e.event_id
               ORDER BY i.generated_at DESC"""
        )
        invitations_list = cursor.fetchall()
        cursor.close()
        conn.close()
    else:
        flash('Database connection failed. Check MySQL config.', 'danger')

    return render_template(
        'admin_invitations.html',
        admin_username=session.get('admin_username'),
        invitations_list=invitations_list
    )


@app.route('/admin/invitations/download-all')
@admin_required
def admin_invitations_download_all():
    """Bundles every generated invitation PDF that still exists on disk into
    a single ZIP for download."""
    conn = get_db_connection()
    invitations_list = []
    if conn:
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT pdf_filename FROM invitations WHERE pdf_filename IS NOT NULL")
        invitations_list = cursor.fetchall()
        cursor.close()
        conn.close()

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
        for inv in invitations_list:
            filepath = os.path.join(PDF_OUTPUT_FOLDER, inv['pdf_filename'])
            if os.path.exists(filepath):
                zf.write(filepath, arcname=inv['pdf_filename'])
    zip_buffer.seek(0)

    return send_file(
        zip_buffer,
        as_attachment=True,
        download_name="all_invitations.zip",
        mimetype='application/zip'
    )


@app.route('/admin/invitations/download/<int:invitation_id>')
@admin_required
def admin_invitation_download(invitation_id):
    conn = get_db_connection()
    if not conn:
        flash('Database connection failed.', 'danger')
        return redirect(url_for('admin_invitations'))

    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT pdf_filename FROM invitations WHERE invitation_id = %s", (invitation_id,))
    invitation = cursor.fetchone()
    cursor.close()
    conn.close()

    if not invitation:
        flash('Invitation not found.', 'danger')
        return redirect(url_for('admin_invitations'))

    filepath = os.path.join(PDF_OUTPUT_FOLDER, invitation['pdf_filename'])
    if not os.path.exists(filepath):
        flash('PDF file is missing from the server.', 'danger')
        return redirect(url_for('admin_invitations'))

    return send_file(filepath, as_attachment=True, download_name=invitation['pdf_filename'])


@app.route('/admin/reports')
@admin_required
def admin_reports():
    """
    Reports page: overall engagement summary + a per-event breakdown
    showing invitations sent and RSVP response counts (Accepted /
    Declined / Maybe / No Response) for each event.
    """
    conn = get_db_connection()
    summary = {'total_alumni': 0, 'total_events': 0, 'total_invitations': 0, 'total_rsvps': 0}
    event_breakdown = []
    rsvp_details = []

    if conn:
        cursor = conn.cursor(dictionary=True)

        cursor.execute("SELECT COUNT(*) AS c FROM alumni")
        summary['total_alumni'] = cursor.fetchone()['c']
        cursor.execute("SELECT COUNT(*) AS c FROM events")
        summary['total_events'] = cursor.fetchone()['c']
        cursor.execute("SELECT COUNT(*) AS c FROM invitations")
        summary['total_invitations'] = cursor.fetchone()['c']
        cursor.execute("SELECT COUNT(*) AS c FROM rsvp")
        summary['total_rsvps'] = cursor.fetchone()['c']

        cursor.execute(
            """SELECT e.event_id, e.title, e.event_date,
                      COUNT(DISTINCT i.invitation_id) AS invitations_sent,
                      SUM(CASE WHEN r.status = 'accepted' THEN 1 ELSE 0 END) AS accepted_count,
                      SUM(CASE WHEN r.status = 'declined' THEN 1 ELSE 0 END) AS declined_count,
                      SUM(CASE WHEN r.status = 'maybe' THEN 1 ELSE 0 END) AS maybe_count
               FROM events e
               LEFT JOIN invitations i ON i.event_id = e.event_id
               LEFT JOIN rsvp r ON r.event_id = e.event_id
               GROUP BY e.event_id, e.title, e.event_date
               ORDER BY e.event_date DESC"""
        )
        event_breakdown = cursor.fetchall()
        for row in event_breakdown:
            responded = (row['accepted_count'] or 0) + (row['declined_count'] or 0) + (row['maybe_count'] or 0)
            row['no_response_count'] = max((row['invitations_sent'] or 0) - responded, 0)

        # ---------- Per-student RSVP details ----------
        cursor.execute(
            """SELECT a.name AS alumni_name, a.email AS alumni_email,
                      a.department, e.title AS event_title, e.event_date,
                      r.status, r.responded_at
               FROM rsvp r
               JOIN alumni a ON r.alumni_id = a.alumni_id
               JOIN events e ON r.event_id = e.event_id
               ORDER BY r.responded_at DESC"""
        )
        rsvp_details = cursor.fetchall()

        cursor.close()
        conn.close()
    else:
        flash('Database connection failed. Check MySQL config.', 'danger')

    return render_template(
        'admin_reports.html',
        admin_username=session.get('admin_username'),
        summary=summary,
        event_breakdown=event_breakdown,
        rsvp_details=rsvp_details
    )


@app.route('/admin/reports/export-pdf')
@admin_required
def admin_reports_export_pdf():
    """Generates a downloadable PDF summary report using the same
    reportlab setup as the invitation PDFs (Phase 7)."""
    from utils.pdf_generator import generate_report_pdf

    conn = get_db_connection()
    summary = {'total_alumni': 0, 'total_events': 0, 'total_invitations': 0, 'total_rsvps': 0}
    event_breakdown = []

    if conn:
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT COUNT(*) AS c FROM alumni")
        summary['total_alumni'] = cursor.fetchone()['c']
        cursor.execute("SELECT COUNT(*) AS c FROM events")
        summary['total_events'] = cursor.fetchone()['c']
        cursor.execute("SELECT COUNT(*) AS c FROM invitations")
        summary['total_invitations'] = cursor.fetchone()['c']
        cursor.execute("SELECT COUNT(*) AS c FROM rsvp")
        summary['total_rsvps'] = cursor.fetchone()['c']

        cursor.execute(
            """SELECT e.title, e.event_date,
                      COUNT(DISTINCT i.invitation_id) AS invitations_sent,
                      SUM(CASE WHEN r.status = 'accepted' THEN 1 ELSE 0 END) AS accepted_count,
                      SUM(CASE WHEN r.status = 'declined' THEN 1 ELSE 0 END) AS declined_count,
                      SUM(CASE WHEN r.status = 'maybe' THEN 1 ELSE 0 END) AS maybe_count
               FROM events e
               LEFT JOIN invitations i ON i.event_id = e.event_id
               LEFT JOIN rsvp r ON r.event_id = e.event_id
               GROUP BY e.event_id, e.title, e.event_date
               ORDER BY e.event_date DESC"""
        )
        event_breakdown = cursor.fetchall()
        cursor.close()
        conn.close()

    pdf_buffer = generate_report_pdf(summary, event_breakdown)
    return send_file(
        pdf_buffer,
        as_attachment=True,
        download_name=f"engagement_report_{datetime.now().strftime('%Y%m%d')}.pdf",
        mimetype='application/pdf'
    )


@app.route('/admin/email-logs')
@admin_required
def admin_email_logs():
    """Lists every SMTP send attempt (credential emails + event invitation
    emails) with success/failure status and the error message if it failed."""
    status_filter = request.args.get('status', '').strip()
    purpose_filter = request.args.get('purpose', '').strip()

    conn = get_db_connection()
    logs_list = []
    total_sent = total_failed = 0

    if conn:
        cursor = conn.cursor(dictionary=True)

        where_clauses = []
        params = []
        if status_filter in ('sent', 'failed'):
            where_clauses.append("status = %s")
            params.append(status_filter)
        if purpose_filter in ('credentials', 'event_invitation'):
            where_clauses.append("purpose = %s")
            params.append(purpose_filter)

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        cursor.execute(
            f"""SELECT el.email_log_id, el.recipient_email, el.subject, el.purpose,
                       el.status, el.error_message, el.sent_at,
                       a.name AS alumni_name, e.title AS event_title
                FROM email_logs el
                LEFT JOIN alumni a ON el.related_alumni_id = a.alumni_id
                LEFT JOIN events e ON el.related_event_id = e.event_id
                {where_sql}
                ORDER BY el.sent_at DESC LIMIT 200""",
            params
        )
        logs_list = cursor.fetchall()

        cursor.execute("SELECT COUNT(*) AS c FROM email_logs WHERE status = 'sent'")
        total_sent = cursor.fetchone()['c']
        cursor.execute("SELECT COUNT(*) AS c FROM email_logs WHERE status = 'failed'")
        total_failed = cursor.fetchone()['c']

        cursor.close()
        conn.close()
    else:
        flash('Database connection failed. Check MySQL config.', 'danger')

    return render_template(
        'admin_email_logs.html',
        admin_username=session.get('admin_username'),
        logs_list=logs_list,
        total_sent=total_sent,
        total_failed=total_failed,
        status_filter=status_filter,
        purpose_filter=purpose_filter
    )


@app.route('/admin/automation-logs')
@admin_required
def admin_automation_logs():
    """
    Lists all Robot Framework automation runs (excel_import, send_credentials,
    event_invitation) with status (PASS/FAIL), a summary, and a link to that
    run's actual Robot Framework report.html for full detail.
    """
    conn = get_db_connection()
    logs_list = []
    if conn:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """SELECT l.log_id, l.task_name, l.status, l.summary,
                      l.robot_report_path, l.created_at, a.username AS triggered_by_name
               FROM automation_logs l
               LEFT JOIN admin a ON l.triggered_by = a.admin_id
               ORDER BY l.created_at DESC LIMIT 100"""
        )
        logs_list = cursor.fetchall()
        cursor.close()
        conn.close()
    else:
        flash('Database connection failed. Check MySQL config.', 'danger')

    return render_template(
        'admin_automation_logs.html',
        admin_username=session.get('admin_username'),
        logs_list=logs_list
    )


@app.route('/admin/automation-logs/report/<int:log_id>')
@admin_required
def admin_automation_report(log_id):
    """Serves the actual Robot Framework report.html file for one run."""
    conn = get_db_connection()
    if not conn:
        flash('Database connection failed.', 'danger')
        return redirect(url_for('admin_automation_logs'))

    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT robot_report_path FROM automation_logs WHERE log_id = %s", (log_id,))
    log_row = cursor.fetchone()
    cursor.close()
    conn.close()

    if not log_row or not log_row.get('robot_report_path'):
        flash('Report not found for this run.', 'danger')
        return redirect(url_for('admin_automation_logs'))

    project_root = os.path.dirname(os.path.abspath(__file__))
    report_path = os.path.join(project_root, log_row['robot_report_path'])

    if not os.path.exists(report_path):
        flash('Report file is missing from the server.', 'danger')
        return redirect(url_for('admin_automation_logs'))

    return send_file(report_path)


@app.route('/admin/settings')
@admin_required
def admin_settings():
    """
    Settings page: shows the logged-in admin's own profile (username,
    email, member since) with a change-password form, plus a read-only
    SMTP configuration status panel (masked -- the actual credentials
    live in environment variables, never in the database or shown here).
    """
    conn = get_db_connection()
    admin_profile = None
    if conn:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            "SELECT admin_id, username, email, created_at FROM admin WHERE admin_id = %s",
            (session.get('admin_id'),)
        )
        admin_profile = cursor.fetchone()
        cursor.close()
        conn.close()
    else:
        flash('Database connection failed. Check MySQL config.', 'danger')

    smtp_email = os.environ.get('SMTP_EMAIL', '')
    smtp_configured = bool(smtp_email and os.environ.get('SMTP_APP_PASSWORD'))
    smtp_email_masked = ''
    if smtp_email and '@' in smtp_email:
        local, domain = smtp_email.split('@', 1)
        smtp_email_masked = f"{local[:2]}{'*' * max(len(local) - 2, 3)}@{domain}"

    return render_template(
        'admin_settings.html',
        admin_username=session.get('admin_username'),
        admin_profile=admin_profile,
        smtp_configured=smtp_configured,
        smtp_email_masked=smtp_email_masked
    )


@app.route('/admin/settings/change-password', methods=['POST'])
@admin_required
def admin_settings_change_password():
    current_password = request.form.get('current_password', '')
    new_password = request.form.get('new_password', '')
    confirm_password = request.form.get('confirm_password', '')

    if not current_password or not new_password or not confirm_password:
        flash('All password fields are required.', 'warning')
        return redirect(url_for('admin_settings'))

    if new_password != confirm_password:
        flash('New password and confirmation do not match.', 'danger')
        return redirect(url_for('admin_settings'))

    if len(new_password) < 6:
        flash('New password must be at least 6 characters.', 'warning')
        return redirect(url_for('admin_settings'))

    conn = get_db_connection()
    if not conn:
        flash('Database connection failed. Check MySQL config.', 'danger')
        return redirect(url_for('admin_settings'))

    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT password_hash FROM admin WHERE admin_id = %s", (session.get('admin_id'),))
    admin_row = cursor.fetchone()

    if not admin_row or not check_password_hash(admin_row['password_hash'], current_password):
        flash('Current password is incorrect.', 'danger')
        cursor.close()
        conn.close()
        return redirect(url_for('admin_settings'))

    new_hash = generate_password_hash(new_password)
    cursor.execute(
        "UPDATE admin SET password_hash = %s WHERE admin_id = %s",
        (new_hash, session.get('admin_id'))
    )
    conn.commit()
    cursor.close()
    conn.close()

    flash('Password updated successfully.', 'success')
    return redirect(url_for('admin_settings'))


@app.route('/admin/logout')
def admin_logout():
    session.pop('admin_id', None)
    session.pop('admin_username', None)
    flash('Logged out successfully.', 'success')
    return redirect(url_for('admin_login'))


# ============================================
# Alumni Auth
# ============================================
@app.route('/alumni/login', methods=['GET', 'POST'])
def alumni_login():
    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')

        conn = get_db_connection()
        if not conn:
            flash('Database connection failed. Check MySQL config.', 'danger')
            return render_template('alumni_login.html')

        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM alumni WHERE email = %s", (email,))
        alumnus = cursor.fetchone()
        cursor.close()
        conn.close()

        if alumnus and check_password_hash(alumnus['password_hash'], password):
            session['alumni_id'] = alumnus['alumni_id']
            session['alumni_name'] = alumnus['name']

            if alumnus.get('must_change_password'):
                flash('Please set a new password to continue.', 'warning')
                return redirect(url_for('alumni_change_password'))

            flash(f"Welcome back, {alumnus['name']}!", 'success')
            return redirect(url_for('alumni_dashboard'))
        else:
            flash('Invalid email or password.', 'danger')

    return render_template('alumni_login.html')


@app.route('/alumni/change-password', methods=['GET', 'POST'])
@alumni_required
def alumni_change_password():
    if request.method == 'POST':
        new_password = request.form.get('new_password', '')
        confirm_password = request.form.get('confirm_password', '')

        if len(new_password) < 6:
            flash('Password must be at least 6 characters.', 'danger')
            return render_template('alumni_change_password.html')

        if new_password != confirm_password:
            flash('Passwords do not match.', 'danger')
            return render_template('alumni_change_password.html')

        password_hash = generate_password_hash(new_password)
        conn = get_db_connection()
        if not conn:
            flash('Database connection failed. Check MySQL config.', 'danger')
            return render_template('alumni_change_password.html')

        cursor = conn.cursor()
        cursor.execute(
            "UPDATE alumni SET password_hash = %s, must_change_password = FALSE WHERE alumni_id = %s",
            (password_hash, session['alumni_id'])
        )
        conn.commit()
        cursor.close()
        conn.close()

        flash('Password updated! You can now use your new password to log in.', 'success')
        return redirect(url_for('alumni_dashboard'))

    return render_template('alumni_change_password.html')


@app.route('/alumni/dashboard')
@alumni_required
def alumni_dashboard():
    conn = get_db_connection()
    upcoming_events = []
    latest_invitations = []

    if conn:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """SELECT event_id, title, description, event_date, event_time, venue, banner_image
               FROM events WHERE event_date >= CURDATE()
               ORDER BY event_date ASC, event_time ASC LIMIT 20"""
        )
        # SQL only filters by date (a same-day event could still have
        # already happened a few hours ago) -- refine with the precise
        # date+time check, then take the first 5.
        candidate_events = cursor.fetchall()
        upcoming_events = [
            e for e in candidate_events
            if is_event_upcoming(e['event_date'], e['event_time'])
        ][:5]

        cursor.execute(
            """SELECT i.invitation_id, i.event_id, i.pdf_filename, i.generated_at,
                      e.title AS event_title, e.event_date,
                      r.status AS rsvp_status
               FROM invitations i
               JOIN events e ON i.event_id = e.event_id
               LEFT JOIN rsvp r ON r.alumni_id = i.alumni_id AND r.event_id = i.event_id
               WHERE i.alumni_id = %s
               ORDER BY i.generated_at DESC LIMIT 5""",
            (session.get('alumni_id'),)
        )
        latest_invitations = cursor.fetchall()

        cursor.close()
        conn.close()
    else:
        flash('Database connection failed. Showing empty state.', 'danger')

    return render_template(
        'alumni_dashboard.html',
        alumni_name=session.get('alumni_name'),
        upcoming_events=upcoming_events,
        latest_invitations=latest_invitations
    )


@app.route('/alumni/invitations')
@alumni_required
def alumni_invitations():
    """
    'My Invitations' page: every invitation this alumnus has received,
    with its current RSVP status and buttons to Accept/Decline/Maybe.
    Also doubles as Event History -- past events they RSVP'd to show
    under a separate section below.
    """
    conn = get_db_connection()
    upcoming_invitations = []
    past_invitations = []

    if conn:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """SELECT i.invitation_id, i.event_id, i.pdf_filename, i.generated_at,
                      e.title AS event_title, e.description, e.event_date, e.event_time,
                      e.venue, e.banner_image,
                      r.status AS rsvp_status
               FROM invitations i
               JOIN events e ON i.event_id = e.event_id
               LEFT JOIN rsvp r ON r.alumni_id = i.alumni_id AND r.event_id = i.event_id
               WHERE i.alumni_id = %s
               ORDER BY e.event_date ASC""",
            (session.get('alumni_id'),)
        )
        all_invitations = cursor.fetchall()
        cursor.close()
        conn.close()

        upcoming_invitations = [i for i in all_invitations if is_event_upcoming(i['event_date'], i['event_time'])]
        past_invitations = [i for i in all_invitations if not is_event_upcoming(i['event_date'], i['event_time'])]
    else:
        flash('Database connection failed. Showing empty state.', 'danger')

    return render_template(
        'alumni_invitations.html',
        alumni_name=session.get('alumni_name'),
        upcoming_invitations=upcoming_invitations,
        past_invitations=past_invitations
    )


@app.route('/alumni/invitations/download/<int:invitation_id>')
@alumni_required
def alumni_invitation_download(invitation_id):
    """Lets an alumnus download their own invitation PDF -- checks the
    invitation actually belongs to the logged-in alumnus first."""
    conn = get_db_connection()
    if not conn:
        flash('Database connection failed.', 'danger')
        return redirect(url_for('alumni_invitations'))

    cursor = conn.cursor(dictionary=True)
    cursor.execute(
        "SELECT pdf_filename, alumni_id FROM invitations WHERE invitation_id = %s",
        (invitation_id,)
    )
    invitation = cursor.fetchone()
    cursor.close()
    conn.close()

    if not invitation or invitation['alumni_id'] != session.get('alumni_id'):
        flash('Invitation not found.', 'danger')
        return redirect(url_for('alumni_invitations'))

    filepath = os.path.join(PDF_OUTPUT_FOLDER, invitation['pdf_filename'])
    if not os.path.exists(filepath):
        flash('PDF file is missing from the server.', 'danger')
        return redirect(url_for('alumni_invitations'))

    return send_file(filepath, as_attachment=True, download_name=invitation['pdf_filename'])


@app.route('/alumni/rsvp/<int:event_id>', methods=['POST'])
@alumni_required
def alumni_rsvp(event_id):
    """Records/updates this alumnus's RSVP for one event.
    Uses ON DUPLICATE KEY UPDATE so re-responding just changes the status
    instead of creating duplicate rows (see unique_alumni_event constraint)."""
    status = request.form.get('status', '').strip()

    if status not in ('accepted', 'declined', 'maybe'):
        flash('Invalid RSVP option.', 'danger')
        return redirect(url_for('alumni_invitations'))

    alumni_id = session.get('alumni_id')

    conn = get_db_connection()
    if not conn:
        flash('Database connection failed. Try again.', 'danger')
        return redirect(url_for('alumni_invitations'))

    cursor = conn.cursor(dictionary=True)

    # Link to an invitation if one exists for this alumnus + event (optional, nullable)
    cursor.execute(
        "SELECT invitation_id FROM invitations WHERE alumni_id = %s AND event_id = %s LIMIT 1",
        (alumni_id, event_id)
    )
    inv_row = cursor.fetchone()
    invitation_id = inv_row['invitation_id'] if inv_row else None

    cursor.execute(
        """INSERT INTO rsvp (alumni_id, event_id, invitation_id, status)
           VALUES (%s, %s, %s, %s)
           ON DUPLICATE KEY UPDATE status = VALUES(status), invitation_id = VALUES(invitation_id)""",
        (alumni_id, event_id, invitation_id, status)
    )
    conn.commit()
    cursor.close()
    conn.close()

    status_labels = {'accepted': 'Accepted ✅', 'declined': 'Declined ❌', 'maybe': 'Marked as Maybe ❓'}
    flash(f'RSVP updated: {status_labels[status]}', 'success')

    # Return to whichever page the RSVP was submitted from
    next_page = request.form.get('next', 'alumni_invitations')
    if next_page == 'alumni_dashboard':
        return redirect(url_for('alumni_dashboard'))
    return redirect(url_for('alumni_invitations'))


@app.route('/alumni/logout')
def alumni_logout():
    session.pop('alumni_id', None)
    session.pop('alumni_name', None)
    flash('Logged out successfully.', 'success')
    return redirect(url_for('alumni_login'))


if __name__ == '__main__':
    app.run(debug=True)