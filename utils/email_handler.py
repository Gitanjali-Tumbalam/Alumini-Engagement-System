import os
import re
import smtplib
import time
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email import encoders

# ============================================
# SMTP configuration
# Reads from environment variables so credentials are never
# hardcoded/committed. Set these before using Send Invitations:
#   SMTP_EMAIL         -- the sending Gmail address
#   SMTP_APP_PASSWORD  -- a Gmail "App Password" (not your real password)
# See: Google Account -> Security -> 2-Step Verification -> App Passwords
# ============================================
SMTP_HOST = 'smtp.gmail.com'
SMTP_PORT = 587
SMTP_EMAIL = os.environ.get('SMTP_EMAIL', '')
SMTP_APP_PASSWORD = os.environ.get('SMTP_APP_PASSWORD', '')

SEND_DELAY_SECONDS = 1  # small delay between sends, avoids spam-trigger bursts


def generate_password_from_name(full_name):
    """
    Generates a temporary password from an alumnus's first name.
    Rule: first name -> strip digits/special chars -> lowercase -> + '@123'
    e.g. 'Gitanjali Tumbalam' -> 'gitanjali@123'
    """
    if not full_name or not full_name.strip():
        return "alumni@123"

    first_name = full_name.strip().split()[0]
    clean = re.sub(r'[^a-zA-Z]', '', first_name).lower()

    if not clean:
        return "alumni@123"

    return f"{clean}@123"


def build_invitation_email(name, login_url, email, temp_password):
    subject = "Welcome to the Alumni Engagement System"
    body = f"""Dear {name},

Your Alumni Portal account has been created successfully.

Login Details:
    Login URL: {login_url}
    Email: {email}
    Temporary Password: {temp_password}

Please log in using the above credentials. For security reasons, you must
change your password after your first login.

Regards,
GLS University Alumni Cell
"""
    return subject, body


def send_email(to_email, subject, body):
    """Sends a single plain-text email via Gmail SMTP.
    Returns (success: bool, error_message: str or None)."""
    if not SMTP_EMAIL or not SMTP_APP_PASSWORD:
        return False, "SMTP credentials not configured (set SMTP_EMAIL / SMTP_APP_PASSWORD env vars)."

    msg = MIMEMultipart()
    msg['From'] = SMTP_EMAIL
    msg['To'] = to_email
    msg['Subject'] = subject
    msg.attach(MIMEText(body, 'plain'))

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_EMAIL, SMTP_APP_PASSWORD)
            server.sendmail(SMTP_EMAIL, to_email, msg.as_string())
        return True, None
    except Exception as e:
        return False, str(e)


def send_invitation_email(name, email, temp_password, login_url):
    subject, body = build_invitation_email(name, login_url, email, temp_password)
    return send_email(email, subject, body)


def send_email_with_attachment(to_email, subject, body, attachment_path, attachment_filename):
    """Sends an email with a single file attached (used for PDF event invitations).
    Returns (success: bool, error_message: str or None)."""
    if not SMTP_EMAIL or not SMTP_APP_PASSWORD:
        return False, "SMTP credentials not configured (set SMTP_EMAIL / SMTP_APP_PASSWORD env vars)."

    msg = MIMEMultipart()
    msg['From'] = SMTP_EMAIL
    msg['To'] = to_email
    msg['Subject'] = subject
    msg.attach(MIMEText(body, 'plain'))

    try:
        with open(attachment_path, 'rb') as f:
            part = MIMEBase('application', 'octet-stream')
            part.set_payload(f.read())
        encoders.encode_base64(part)
        part.add_header('Content-Disposition', f'attachment; filename="{attachment_filename}"')
        msg.attach(part)
    except Exception as e:
        return False, f"Could not attach file: {e}"

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_EMAIL, SMTP_APP_PASSWORD)
            server.sendmail(SMTP_EMAIL, to_email, msg.as_string())
        return True, None
    except Exception as e:
        return False, str(e)