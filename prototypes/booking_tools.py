"""Local booking functions. Each slot is an exact start date and time."""
from contextlib import closing
from datetime import datetime
from database import get_connection


def validate_slot(day, clock):
    # Use the same local clock and business hours as the conversation.
    value = f"{day} {clock}"
    try:
        start = datetime.strptime(value, "%Y-%m-%d %H:%M")
    except ValueError:
        raise ValueError("Use YYYY-MM-DD and HH:MM.") from None
    if start.strftime("%Y-%m-%d %H:%M") != value:
        raise ValueError("Use a zero-padded date and time.")
    if not 9 <= start.hour < 18:
        raise ValueError("Choose a start from 09:00 up to, but excluding, 18:00.")
    if start <= datetime.now():
        raise ValueError("Choose a future time.")


def check_availability(day, clock):
    """Read only. Someone else could still take this time before confirmation."""
    validate_slot(day, clock)
    with closing(get_connection()) as db:
        row = db.execute("""
            SELECT 1 FROM appointments
            WHERE appointment_date = ? AND appointment_time = ?
              AND status = 'confirmed'
        """, (day, clock)).fetchone()
        return row is None


def book_appointment(name, vehicle, day, clock):
    """Call after customer confirmation. Return an ID or None if already taken."""
    validate_slot(day, clock)
    if not all(isinstance(x, str) and x.strip() for x in (name, vehicle)):
        raise ValueError("Both name and vehicle are required.")

    # The database checks uniqueness during the write, even if two users race.
    # 'with db' commits on success. 'closing' releases the connection.
    with closing(get_connection()) as db, db:
        cursor = db.execute("""
            INSERT INTO appointments
                (customer_name, vehicle, appointment_date, appointment_time)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(appointment_date, appointment_time)
            WHERE status = 'confirmed' DO NOTHING
        """, (name.strip(), vehicle.strip(), day, clock))
        if cursor.rowcount == 0:
            return None
        return cursor.lastrowid


def get_appointment(booking_id):
    with closing(get_connection()) as db:
        row = db.execute("SELECT * FROM appointments WHERE id = ?",
                         (booking_id,)).fetchone()
        return dict(row) if row else None
