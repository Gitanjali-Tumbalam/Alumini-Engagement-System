-- ============================================
-- Alumni Engagement System - Database Schema
-- Phase 2: Admin + Alumni tables (auth only)
-- More tables (Events, Invitations, RSVP, Logs)
-- will be added in later phases.
-- ============================================

CREATE DATABASE IF NOT EXISTS alumni_engagement;
USE alumni_engagement;

-- ---------- Admin table ----------
CREATE TABLE IF NOT EXISTS admin (
    admin_id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(100) NOT NULL UNIQUE,
    email VARCHAR(150) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ---------- Alumni table ----------
CREATE TABLE IF NOT EXISTS alumni (
    alumni_id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(150) NOT NULL,
    email VARCHAR(150) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    department VARCHAR(100),
    graduation_year INT,
    phone VARCHAR(20),
    must_change_password BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ---------- Events table ----------
CREATE TABLE IF NOT EXISTS events (
    event_id INT AUTO_INCREMENT PRIMARY KEY,
    title VARCHAR(200) NOT NULL,
    description TEXT,
    event_date DATE NOT NULL,
    event_time TIME,
    venue VARCHAR(200),
    banner_image VARCHAR(255),
    created_by INT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (created_by) REFERENCES admin(admin_id) ON DELETE SET NULL
);

-- ---------- Invitations table (PDF invitations, Phase 7) ----------
CREATE TABLE IF NOT EXISTS invitations (
    invitation_id INT AUTO_INCREMENT PRIMARY KEY,
    alumni_id INT NOT NULL,
    event_id INT NOT NULL,
    pdf_filename VARCHAR(255),
    status ENUM('generated', 'sent', 'failed') DEFAULT 'generated',
    generated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (alumni_id) REFERENCES alumni(alumni_id) ON DELETE CASCADE,
    FOREIGN KEY (event_id) REFERENCES events(event_id) ON DELETE CASCADE
);

-- ---------- Automation logs table (Phase 10 -- Robot Framework runs) ----------
CREATE TABLE IF NOT EXISTS automation_logs (
    log_id INT AUTO_INCREMENT PRIMARY KEY,
    task_name VARCHAR(100) NOT NULL,        -- e.g. 'excel_import', 'send_credentials', 'event_invitation'
    status ENUM('PASS', 'FAIL') NOT NULL,
    summary TEXT,                            -- human-readable summary of what happened
    robot_report_path VARCHAR(255),          -- path to that run's Robot Framework report.html
    triggered_by INT,                        -- admin_id who triggered it
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (triggered_by) REFERENCES admin(admin_id) ON DELETE SET NULL
);

-- ---------- RSVP table (Phase 9) ----------
CREATE TABLE IF NOT EXISTS rsvp (
    rsvp_id INT AUTO_INCREMENT PRIMARY KEY,
    alumni_id INT NOT NULL,
    event_id INT NOT NULL,
    invitation_id INT,                       -- nullable: alumni can RSVP even without a generated PDF invitation
    status ENUM('accepted', 'declined', 'maybe') NOT NULL,
    responded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY unique_alumni_event (alumni_id, event_id),  -- one RSVP per alumnus per event; re-responding updates it
    FOREIGN KEY (alumni_id) REFERENCES alumni(alumni_id) ON DELETE CASCADE,
    FOREIGN KEY (event_id) REFERENCES events(event_id) ON DELETE CASCADE,
    FOREIGN KEY (invitation_id) REFERENCES invitations(invitation_id) ON DELETE SET NULL
);

-- ---------- Email logs table (Phase 11) ----------
CREATE TABLE IF NOT EXISTS email_logs (
    email_log_id INT AUTO_INCREMENT PRIMARY KEY,
    recipient_email VARCHAR(150) NOT NULL,
    subject VARCHAR(255),
    purpose ENUM('credentials', 'event_invitation', 'bulk_announcement') NOT NULL,
    status ENUM('sent', 'failed') NOT NULL,
    error_message TEXT,
    related_alumni_id INT,
    related_event_id INT,
    sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (related_alumni_id) REFERENCES alumni(alumni_id) ON DELETE SET NULL,
    FOREIGN KEY (related_event_id) REFERENCES events(event_id) ON DELETE SET NULL
);

-- ============================================
-- Seed test accounts so login works immediately
-- Admin  -> username: admin      password: admin123
-- Alumni -> email: test@alumni.com   password: alumni123
-- (passwords are hashed with Werkzeug's scrypt method,
--  matching app.py's check_password_hash)
-- ============================================

INSERT INTO admin (username, email, password_hash)
VALUES (
    'admin',
    'admin@example.com',
    'scrypt:32768:8:1$QeWxtQKaCH5j1LK1$7117e050d7a3f2dec9cef466f7a609ed08c7517002a6658a414fd66bc7de0266d0a5235964d90c0310e656e376ac79f22a794fe607b3c2769c6d7d47ac1f0260'
)
ON DUPLICATE KEY UPDATE username = username;

INSERT INTO alumni (name, email, password_hash, department, graduation_year, phone)
VALUES (
    'Test Alumni',
    'test@alumni.com',
    'scrypt:32768:8:1$BfVA5QE7mSTDjbzp$bc8ff938b27cb07d391a7b675e9b3da88b52779306c8df88400ce4d9985547713145133fd0e5f1077547ea1d0a77b7776106602d8aded3a412379aa2892ed59a',
    'Computer Science',
    2022,
    '9999999999'
)
ON DUPLICATE KEY UPDATE name = name;