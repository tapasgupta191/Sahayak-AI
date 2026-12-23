"""Manage sample appointments locally. Default demo uses disposable SQLite data."""
import re
import sqlite3
import sys
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import database
from booking_tools import book_appointment, check_availability, get_appointment, validate_slot
from phase12 import MODEL, OFFSETS, Session, extract_date, extract_time, tool

PROPOSALS = [
    tool("preview_cancel", "Preview cancelling the selected appointment."),
    tool("preview_move", "Preview moving the selected appointment to another slot."),
]


def propose(text, chat):
    """The model can only propose a change. It never supplies the booking ID."""
    reply = chat(model=MODEL, tools=PROPOSALS, options={"temperature": 0},
                 messages=[
                     {"role": "system", "content":
                      "Select preview_cancel for a cancellation request or preview_move "
                      "for a reschedule request. Call one tool with empty arguments {}. "
                      "Python handles dates and IDs. For other requests call no tool."},
                     {"role": "user", "content": text}])
    calls = reply.message.tool_calls or []
    if len(calls) != 1:
        return None
    fn = calls[0].function
    print("[Tool request]", fn.name, fn.arguments)
    if fn.arguments == {} and fn.name in ("preview_move", "preview_cancel"):
        return fn.name
    return None


def apply_change(old, target):
    """Update only the exact confirmed row the user reviewed."""
    booking_id, name, car, day, clock = old
    validate_slot(day, clock)
    condition = """ WHERE id=? AND customer_name=? AND vehicle=?
                    AND appointment_date=? AND appointment_time=? AND status='confirmed'"""
    with closing(database.get_connection()) as db, db:
        if target is None:
            result = db.execute("UPDATE appointments SET status='cancelled'" + condition, old)
            message = f"Cancelled #{booking_id}. Released {day} {clock}."
        else:
            validate_slot(*target)
            # One UPDATE keeps the original slot if the unique index rejects the move.
            try:
                result = db.execute("UPDATE appointments SET appointment_date=?, "
                                    "appointment_time=?" + condition, target + old)
            except sqlite3.IntegrityError as error:
                if error.sqlite_errorname != "SQLITE_CONSTRAINT_UNIQUE":
                    raise
                return "Slot taken during confirmation. Move failed."
            message = f"Moved #{booking_id} to {target[0]} {target[1]}."
        if result.rowcount != 1:
            return "Booking changed since preview. Check /status and try again."
        return message


class Assistant:
    def __init__(self, name, car):
        self.name, self.car = name, car
        self.current = None
        self.pending = None
        self.new = None

    def snapshot(self):
        row = get_appointment(self.current)
        # Demo filter only. Name and car are not proof of identity.
        if not row or (row["customer_name"], row["vehicle"]) != (self.name, self.car):
            raise ValueError("No matching booking for this demo profile.")
        if row["status"] != "confirmed":
            raise ValueError(f"Booking #{self.current} is {row['status']}.")
        return (self.current, self.name, self.car, row["appointment_date"], row["appointment_time"])

    def turn(self, text, chat):
        words = " ".join(text.lower().split()).strip(".!")
        previous, self.pending = self.pending, None
        if words.startswith("/"):
            self.new = None
            if words == "/new":
                self.current = None
                self.new = Session(self.name, self.car)
                return "New booking mode. Ask for a day and time."
            if words.startswith("/manage"):
                self.current = None
                match = re.fullmatch(r"/manage ([0-9]{1,12})", words)
                if not match:
                    return "Use /manage followed by one numeric ID."
                self.current = int(match[1])
            elif words != "/status":
                return "Use /new, /manage ID or /status."
            if self.current is None:
                return "Select a booking with /manage ID."
            old = self.snapshot()
            return f"Confirmed #{old[0]} | {old[1]} | {old[2]} | {old[3]} {old[4]}"

        if self.new is not None:
            return self.new.turn(text, chat)
        if words in ("no", "nahi", "nahin"):
            return "Discarded preview. Nothing changed."
        if words.startswith("confirm") or words in ("yes", "haan"):
            if previous is None or words != previous[0]:
                return "No matching preview. Request the change again."
            return apply_change(previous[1], previous[2])
        if self.current is None:
            return "Use /manage ID or /new first."
        old = self.snapshot()
        validate_slot(*old[3:])
        action = propose(text, chat)
        if action == "preview_cancel":
            target = None
            verb = "cancel"
        elif action == "preview_move":
            relative, clock = extract_date(text), extract_time(text)
            if not relative or not clock:
                return "Repeat the move with one day and time, e.g. tomorrow at 4 PM."
            day = (date.today() + timedelta(days=OFFSETS[relative])).isoformat()
            target = (day, clock)
            if target == old[3:]:
                return "Already at that time."
            if not check_availability(*target):
                return "Slot taken. Original booking unchanged."
            verb = "move"
        else:
            return "No valid proposal. Ask to cancel or reschedule."
        phrase = f"confirm {verb} {old[0]}"
        self.pending = (phrase, old, target)
        destination = f" to {target[0]} {target[1]}" if target else ""
        return (f"Review: {verb} #{old[0]} | {old[1]} | {old[2]} | {old[3]} {old[4]}"
                f"{destination}?\nType '{phrase}' or 'no'. Nothing changed yet.")


def seed():
    database.initialize_database()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    book_appointment("Tapas", "Honda City", tomorrow, "11:00")
    book_appointment("Demo", "Creta", tomorrow, "15:00")
    return tomorrow


def test():
    from types import SimpleNamespace as Obj

    def fake(name):
        def chat(**kwargs):
            fn = Obj(name=name, arguments={})
            return Obj(message=Obj(tool_calls=[Obj(function=fn)]))
        return chat

    day = seed()
    bot = Assistant("Tapas", "Honda City")
    move, cancel = fake("preview_move"), fake("preview_cancel")
    request = "Move to tomorrow at 4 PM"
    assert "Confirmed" in bot.turn("/manage 1", None)
    assert "taken" in bot.turn("Move to tomorrow at 3 PM", move)
    assert "No matching" in bot.turn("confirm move 1", None)
    assert "No valid" in bot.turn(request, fake("confirm_booking"))
    assert "Review" in bot.turn(request, move)
    bot.turn("no", None)
    assert "No matching" in bot.turn("confirm move 1", None)
    assert get_appointment(1)["appointment_time"] == "11:00"
    bot.turn(request, move)
    book_appointment("Other", "City", day, "16:00")
    assert "taken" in bot.turn("confirm move 1", None)
    assert get_appointment(1)["appointment_time"] == "11:00"
    bot.turn("Kal shaam 5 baje shift karo", move)
    assert "Moved" in bot.turn("confirm move 1", None)
    assert check_availability(day, "11:00") and not check_availability(day, "17:00")
    bot.turn("Cancel", cancel)
    apply_change(bot.snapshot(), (day, "12:00"))
    assert "changed since" in bot.turn("confirm cancel 1", None)
    bot.turn("Cancel", cancel)
    assert "No matching" in bot.turn("confirm move 1", None)
    assert get_appointment(1)["status"] == "confirmed"
    bot.turn("Cancel", cancel)
    assert "Cancelled" in bot.turn("confirm cancel 1", None)
    assert check_availability(day, "12:00") and get_appointment(1)["status"] == "cancelled"
    assert "No matching" in bot.turn("confirm cancel 1", None)
    try:
        bot.turn("/manage 2", None)
    except ValueError:
        pass
    else:
        raise AssertionError("Wrong profile accepted")
    bot.turn("/new", None)
    assert "Available" in bot.turn("Tomorrow at 11 AM", fake("check_availability"))
    assert "saved" in bot.turn("yes", fake("confirm_booking"))
    print("PASS - simulated model calls and temporary SQLite")


def run():
    import ollama
    if "--local" in sys.argv:
        database.initialize_database()
        print("LOCAL mode. Confirmed changes persist. Use sample records only.")
        bot = Assistant(input("Name: ").strip(), input("Vehicle: ").strip())
    else:
        seed()
        print("Temporary demo. Tapas, Honda City. Tomorrow 11 AM booked, 3 PM taken.")
        bot = Assistant("Tapas", "Honda City")
        print(bot.turn("/manage 1", None))
    print("Commands: /new, /manage ID, /status, exit. A command clears pending previews.")
    while True:
        text = input("You: ").strip()
        if text.lower() == "exit":
            return
        try:
            print("Assistant:", bot.turn(text, ollama.chat))
        except (ValueError, sqlite3.Error, ConnectionError, ollama.ResponseError) as error:
            print("Assistant:", error)


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--local"], ["--test"]):
        sys.exit("Use no arguments, --test or --local.")
    if "--local" in sys.argv:
        run()
    else:
        with TemporaryDirectory() as folder:
            database.DB_PATH = Path(folder) / "demo.db"
            if "--test" in sys.argv:
                test()
            else:
                run()
