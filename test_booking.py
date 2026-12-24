"""Run python test_booking.py. All writes go to a temporary database."""
import unittest
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import database
from booking_tools import check_availability, book_appointment, get_appointment
from booking_chat import BookingChat


class BookingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        db_path = patch.object(database, "DB_PATH", Path(folder.name) / "test.db")
        db_path.start()
        self.addCleanup(db_path.stop)
        database.initialize_database()
        self.day = (date.today() + timedelta(days=1)).isoformat()

    def save(self, name):
        return book_appointment(name, "Honda City", self.day, "11:00")

    def test_save_and_read(self):
        self.assertTrue(check_availability(self.day, "11:00"))
        booking_id = self.save("Tapas")
        self.assertEqual(get_appointment(booking_id)["customer_name"], "Tapas")
        self.assertFalse(check_availability(self.day, "11:00"))

    def test_two_simultaneous_requests(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.save, ["Tapas", "Rahul"]))
        self.assertEqual(results.count(None), 1)
        self.assertEqual(sum(isinstance(i, int) for i in results), 1)

    def test_cancelled_slot_reopens(self):
        booking_id = self.save("Tapas")
        with closing(database.get_connection()) as db, db:
            db.execute("UPDATE appointments SET status='cancelled' WHERE id=?", (booking_id,))
        self.assertIsNotNone(self.save("Rahul"))

    def test_invalid_slots(self):
        for clock in ("08:00", "18:00", "25:15", "9:00"):
            with self.assertRaises(ValueError):
                book_appointment("Tapas", "Honda City", self.day, clock)
        with self.assertRaises(ValueError):
            check_availability("2000-01-01", "11:00")

    def test_draft_to_confirmation(self):
        chat = BookingChat()

        def turn(text, label="provide_details", **fields):
            return chat.turn(text, lambda _: label, lambda *_: fields)[0]

        turn("My name is Tapas", name="Tapas")
        turn("Honda City", vehicle="Honda City")
        turn("Kitna kharcha?", "price_inquiry")
        turn("Tomorrow at 11 AM", "book_appointment")
        turn("/confirm")
        self.assertTrue(check_availability(self.day, "11:00"))
        turn("/check")
        turn("3 PM")
        turn("/confirm")
        self.assertTrue(check_availability(self.day, "15:00"))
        turn("/check")
        self.assertIn("saved", turn("/confirm"))
        self.assertFalse(check_availability(self.day, "15:00"))
        self.assertTrue(check_availability(self.day, "11:00"))

    def test_slot_taken_after_check(self):
        chat = BookingChat()
        chat.state.update(active_workflow="booking", name="Tapas", vehicle="Honda City",
                          date=self.day, time="11:00")
        chat.turn("/check", None, None)
        self.save("Rahul")
        reply, _ = chat.turn("/confirm", None, None)
        self.assertNotIn("saved", reply)
        self.assertIsNone(chat.state["time"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
