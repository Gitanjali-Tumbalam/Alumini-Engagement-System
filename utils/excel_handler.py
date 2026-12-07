import re
import csv
import openpyxl
from werkzeug.security import generate_password_hash
from db import get_db_connection
from utils.email_handler import generate_password_from_name

REQUIRED_COLUMNS = ['name', 'email', 'department', 'graduation_year', 'phone']
EMAIL_REGEX = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


def _read_rows_from_file(filepath):
    """
    Reads a .xlsx or .csv file and returns a list of dicts (one per row),
    keyed by normalized column name (lowercase, spaces -> underscores).

    NOTE: uses openpyxl (pure Python, no compiled C extensions) instead of
    pandas -- pandas' compiled parser DLLs get blocked by some Windows
    security/Application Control policies on locked-down machines. openpyxl
    and Python's built-in csv module have no such binaries, so they always
    work regardless of that restriction.

    Old-format .xls files (Excel 97-2003) are NOT supported -- openpyxl only
    reads .xlsx. Save as .xlsx or .csv instead.
    """
    rows = []

    if filepath.lower().endswith('.csv'):
        with open(filepath, newline='', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            if reader.fieldnames is None:
                return rows, []
            normalized_fields = [str(c).strip().lower().replace(' ', '_') for c in reader.fieldnames]
            for raw_row in reader:
                row = {}
                for orig_key, norm_key in zip(reader.fieldnames, normalized_fields):
                    row[norm_key] = raw_row.get(orig_key, '')
                rows.append(row)
            return rows, normalized_fields

    elif filepath.lower().endswith('.xlsx'):
        wb = openpyxl.load_workbook(filepath, data_only=True)
        ws = wb.active
        all_rows = list(ws.iter_rows(values_only=True))
        if not all_rows:
            return rows, []

        header = [str(c).strip().lower().replace(' ', '_') if c is not None else '' for c in all_rows[0]]
        for data_row in all_rows[1:]:
            # skip fully empty rows
            if all(v is None or str(v).strip() == '' for v in data_row):
                continue
            row = {header[i]: data_row[i] for i in range(len(header)) if i < len(data_row)}
            rows.append(row)
        return rows, header

    else:
        raise ValueError(
            "Unsupported file type -- only .xlsx and .csv are supported. "
            "If you have an old .xls file, open it in Excel and 'Save As' .xlsx first."
        )


def process_alumni_excel(filepath):
    """
    Reads an alumni Excel/CSV file, validates rows, skips duplicates,
    generates + hashes a temp password for each new alumnus, and
    inserts them into MySQL.

    Returns a dict:
        total_rows      : int, number of data rows read from the file
        added           : list of dicts {name, email, temp_password}
                           (temp_password is plain text -- shown once to
                           the admin now; emailed automatically via the
                           Send Invitations feature)
        skipped_duplicates : list of emails that already existed
        errors          : list of human-readable error strings
    """
    result = {
        'total_rows': 0,
        'added': [],
        'skipped_duplicates': [],
        'errors': []
    }

    try:
        rows, columns = _read_rows_from_file(filepath)
    except Exception as e:
        result['errors'].append(f"Could not read file: {e}")
        return result

    missing_cols = [c for c in REQUIRED_COLUMNS if c not in columns]
    if missing_cols:
        result['errors'].append(
            f"Missing required column(s): {', '.join(missing_cols)}. "
            f"Expected columns: {', '.join(REQUIRED_COLUMNS)}"
        )
        return result

    conn = get_db_connection()
    if not conn:
        result['errors'].append("Could not connect to the database.")
        return result

    cursor = conn.cursor(dictionary=True)
    result['total_rows'] = len(rows)

    for idx, row in enumerate(rows):
        row_num = idx + 2  # row 1 is the header

        name = str(row.get('name', '') or '').strip()
        email = str(row.get('email', '') or '').strip().lower()
        department = str(row.get('department', '') or '').strip()
        phone = str(row.get('phone', '') or '').strip()
        grad_year_raw = row.get('graduation_year', '')

        # ---------- Validation ----------
        if not name or name.lower() == 'nan':
            result['errors'].append(f"Row {row_num}: missing name -- skipped")
            continue

        if not email or email == 'nan' or not EMAIL_REGEX.match(email):
            result['errors'].append(f"Row {row_num}: invalid or missing email -- skipped")
            continue

        try:
            graduation_year = int(float(grad_year_raw))
        except (ValueError, TypeError):
            result['errors'].append(f"Row {row_num}: invalid graduation year -- skipped")
            continue

        # ---------- Duplicate check ----------
        cursor.execute("SELECT alumni_id FROM alumni WHERE email = %s", (email,))
        if cursor.fetchone():
            result['skipped_duplicates'].append(email)
            continue

        # ---------- Generate temp password from first name + insert ----------
        temp_password = generate_password_from_name(name)
        password_hash = generate_password_hash(temp_password)

        try:
            cursor.execute(
                """INSERT INTO alumni
                   (name, email, password_hash, department, graduation_year, phone, must_change_password)
                   VALUES (%s, %s, %s, %s, %s, %s, TRUE)""",
                (name, email, password_hash, department, graduation_year, phone)
            )
            conn.commit()
            result['added'].append({
                'name': name,
                'email': email,
                'temp_password': temp_password
            })
        except Exception as e:
            result['errors'].append(f"Row {row_num}: database error -- {e}")

    cursor.close()
    conn.close()
    return result