# AlumniConnect – Automated Alumni Engagement & Event Invitation System

AlumniConnect is a web application that helps a university stay in touch with its alumni. The admin can manage alumni records, create events and send personalized invitations, and alumni can log in to view invitations and reply to them.

The repetitive parts of alumni engagement (importing alumni data, generating personalized PDF invitations, sending emails and collecting responses) are automated using **Robot Framework**, and every automated run is recorded in a log.




## Table of Contents

- [Problem Statement](#problem-statement)
- [Objectives](#objectives)
- [Key Features](#key-features)
- [Tech Stack](#tech-stack)
- [How It Works](#how-it-works)
- [Robot Framework Automation](#robot-framework-automation)
- [Database Design](#database-design)
- [Security](#security)
- [Limitations & Future Scope](#limitations--future-scope)
- [Authors](#authors)


## Problem Statement

Universities usually keep alumni data in Excel sheets. Someone has to email each person by hand, make invitation cards one at a time, and track replies in a separate sheet. This takes a lot of time and mistakes are easy to make.

AlumniConnect automates the whole process: **data import → invitation generation → email delivery → reply tracking → reporting.**

## Objectives

1. Store and manage alumni records in one place, with bulk import from Excel files.
2. Automate the creation of personalized PDF invitations for each alumnus.
3. Automate sending of credentials, announcements and invitation emails with the PDF attached.
4. Track alumni replies (Accept, Decline, Maybe) and show them in reports and dashboard charts.
5. Use Robot Framework to run the repetitive tasks and keep a log of every automated run.

## Key Features

### Admin
- Upload alumni data from Excel/CSV, or add an alumnus manually
- Create and manage events with banner images
- Filter alumni by graduation year and department (Segmentation page)
- Generate a personalized PDF invitation for each selected alumnus
- Write and send invitation emails (with variables like alumnus name and event name) with the PDF attached
- Dashboard with live counts and charts, plus Reports, Email Logs and Automation Logs
- Export the RSVP report as a PDF

### Alumni
- Log in and set their own password on first login
- See upcoming events and invitations
- Reply **Accept**, **Decline** or **Maybe**
- Download their own invitation PDF
- View their event history

## Tech Stack

| Layer | Technology |
|---|---|
| Frontend | HTML, CSS, Bootstrap, JavaScript, Chart.js |
| Backend | Python Flask |
| Database | MySQL |
| Automation (RPA) | Robot Framework (runs six automated tasks) |
| Language | Python (Flask backend and Robot Framework custom keywords) |
| Excel handling | openpyxl |
| PDF generation | ReportLab |
| Email | SMTP (Gmail) |

## How It Works

1. The admin uploads an Excel file. The system validates it, skips duplicates, gives each alumnus a temporary password and stores it hashed in MySQL.
2. The admin sends login credentials by email.
3. The alumnus logs in and is forced to change the temporary password before using the portal.
4. The admin creates an event.
5. On the Segmentation page, the admin selects alumni and an event, then clicks **Generate PDF Invitations**.
6. The admin writes the email and sends it with each person's PDF attached.
7. Each alumnus replies, and the admin sees the responses on the Reports page.

**Excel upload format:** required columns are `NAME`, `EMAIL`, `DEPARTMENT`, `GRADUATION_YEAR` and `PHONE` (column names are matched case-insensitively). A template can be downloaded from the Upload Excel page.

## Robot Framework Automation

Robot Framework is the automation layer of the project. When the admin clicks a button, Flask starts a Robot Framework task in the background. Robot runs the task, creates its own `log.html` and `report.html`, and the result is saved on the **Automation Logs** page with a PASS or FAIL status.

### Automated tasks

| # | Task | Purpose |
|---|---|---|
| 1 | Excel import | Reads and validates the Excel file and adds alumni to MySQL |
| 2 | Sending login credentials | Generates temporary passwords and emails login details |
| 3 | Generating event invitations | Creates a personalized PDF invitation for each alumnus |
| 4 | Sending announcement emails | Sends a custom announcement to selected alumni |
| 5 | Sending composed invitation emails | Fills template variables and sends each email with its PDF |
| 6 | Generating dashboard analytics | Computes the dashboard chart data and saves it to MySQL |

### Execution flow

1. Admin clicks a button in the web interface.
2. Flask starts the matching Robot Framework task in the background.
3. Robot runs the task file, which calls a custom keyword written in Python.
4. The keyword does the work (database, PDF, email) and writes its result.
5. Robot checks the result with `Should Be Equal As Strings` and marks the task PASS or FAIL.
6. Robot creates its own `log.html` and `report.html`, and the run is saved on the Automation Logs page.

### Custom keywords

The custom keywords are written in `robot/libraries/alumni_keywords.py`. Each one is a Python function that Robot Framework calls by name (for example, `Run Excel Import` calls `run_excel_import`).

| Keyword | Task file | What it does |
|---|---|---|
| Run Excel Import | `excel_import.robot` | Reads and validates the Excel file, skips duplicates, hashes passwords, inserts alumni into MySQL |
| Run Send Credentials | `send_credentials.robot` | Generates a temporary password, stores it hashed, emails the login details |
| Run Event Invitation | `event_invitation.robot` | Generates a PDF invitation per alumnus, with email sending optional |
| Run Bulk Announcement | `bulk_announcement.robot` | Sends a custom announcement email to the selected alumni |
| Run Send Composed Emails | `send_composed_emails.robot` | Fills template variables for each alumnus and sends the email with their PDF attached |
| Run Generate Analytics | `generate_analytics.robot` | Computes the dashboard chart data and saves it to MySQL |

## Database Design

The MySQL database has eight tables, linked with foreign keys.

| Table | Purpose |
|---|---|
| `admin` | Admin login accounts |
| `alumni` | Alumni records, hashed passwords and status |
| `events` | Event details and banners |
| `invitations` | Invitations generated for alumni per event |
| `rsvp` | Alumni replies (Accepted, Declined, Maybe) |
| `email_logs` | Record of every email attempt as sent or failed |
| `automation_logs` | Record of every Robot Framework run |
| `dashboard_analytics` | Chart data computed for the dashboard |

## Security

- Passwords are hashed with Werkzeug and never stored as plain text
- Temporary passwords must be changed on first login
- Admin and alumni pages are protected by login checks
- Email credentials are kept in environment variables, not in the code
- An alumnus can download only their own invitation PDF

## Limitations & Future Scope

- The system currently runs on localhost and is not deployed online yet
- Gmail limits how many emails can be sent per day
- A forgot-password feature and CSRF protection are not built yet
- Robot Framework currently runs the tasks while the main logic is in Python modules; later, more of the workflow could be written directly in Robot Framework



