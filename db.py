import mysql.connector
from mysql.connector import Error

# ============================================
# MySQL connection config
# Update these values to match your local setup
# ============================================
DB_CONFIG = {
    'host': 'localhost',
    'user': 'root',
    'password': 'Gita@123',   # <-- change this
    'database': 'alumni_engagement'
}


def get_db_connection():
    """Returns a new MySQL connection. Caller is responsible for closing it."""
    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        return conn
    except Error as e:
        print(f"[DB ERROR] Could not connect to MySQL: {e}")
        return None