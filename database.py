import sqlite3
from pathlib import Path


# Database file location

DB_PATH = Path(__file__).with_name("appointments.db")


# Establish database connection

def get_connection():

    connection = sqlite3.connect(DB_PATH)

    connection.row_factory = sqlite3.Row

    return connection


# Create appointments table

def initialize_database():

    connection = get_connection()

    try:

        with connection:

            connection.execute("""
                CREATE TABLE IF NOT EXISTS appointments (

                    id INTEGER PRIMARY KEY AUTOINCREMENT,

                    customer_name TEXT NOT NULL,

                    vehicle TEXT NOT NULL,

                    appointment_date TEXT NOT NULL,

                    appointment_time TEXT NOT NULL,

                    status TEXT NOT NULL DEFAULT 'confirmed'
                    CHECK (
                        status IN ('confirmed', 'cancelled')
                    ),

                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP

                )
            """)

            # Prevent duplicate confirmed appointments

            connection.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS
                unique_confirmed_slot

                ON appointments (
                    appointment_date,
                    appointment_time
                )

                WHERE status = 'confirmed'
            """)

        print("Database initialized successfully.")

    finally:

        connection.close()


# Display all appointments

def show_appointments():

    connection = get_connection()

    try:

        cursor = connection.cursor()

        cursor.execute("""
            SELECT * FROM appointments
            ORDER BY appointment_date, appointment_time
        """)

        appointments = cursor.fetchall()

        if not appointments:

            print("No appointments found.")

        else:

            for appointment in appointments:

                print(dict(appointment))

    finally:

        connection.close()


# Run database setup

if __name__ == "__main__":

    initialize_database()

    show_appointments()