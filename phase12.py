"""Phase 12: Qwen selects a tool. Python owns the booking details and permission.
Run python phase12.py --test for isolated tests or python phase12.py for real local bookings.
"""
import re
import sqlite3
import sys
from datetime import date, timedelta

from booking_tools import book_appointment, check_availability, validate_slot
from database import initialize_database
from entity_extractor import extract_date, extract_time

MODEL = "qwen2.5:3b"
OFFSETS = {"today": 0, "tomorrow": 1, "day after tomorrow": 2}
YES = {"yes", "yes confirm", "confirm", "yes please", "yes book it",
       "book it", "haan", "haan ji", "haan book karo", "haan ji book kardo",
       "haan book kardo", "haan ji book karo", "confirm karo", "confirm kar do",
       "yes confirm it", "book kar do", "haan ji book kar do"}
NO = {"no", "no thanks", "no thank you", "nahi", "nahin", "nahi chahiye",
      "cancel", "cancel draft", "don't book", "do not book", "reset", "/reset"}


def tool(name, description):
    # The validated Python session supplies the arguments, so the model
    # cannot change the customer, date or time while confirming.
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": {},
                       "additionalProperties": False}
    }}


READ = [
    tool("check_availability", "Check the requested exact time, including a time correction."),
    tool("list_slots", "List open half-hour start times for a day without a specific time.")
]
WRITE = [tool("confirm_booking", "Confirm the exact reviewed draft after the user said yes.")]


def choose(text, tools, chat):
    """Ask for a native tool call. Never execute arbitrary model output."""
    instructions = (
        "The user has explicitly approved a reviewed appointment. Call confirm_booking."
        if tools == WRITE else
        "For service appointments, call check_availability for a specific time or time change. "
        "Call list_slots for a request for openings on a day without a specific time. "
        "For unrelated questions do not call a tool."
    )
    result = chat(model=MODEL, tools=tools, options={"temperature": 0},
                  messages=[{"role": "system", "content": instructions +
                             " All tool parameters are supplied by Python. Use empty arguments {}."},
                            {"role": "user", "content": text}])
    calls = result.message.tool_calls or []
    if len(calls) != 1:
        print(f"[Qwen] {len(calls)} calls. Expected one.")
        return None
    function = calls[0].function
    print("[Qwen]", function.name, function.arguments)
    allowed = {item["function"]["name"] for item in tools}
    if function.name in allowed and function.arguments == {}:
        return function.name
    return None


def list_slots(day):
    """Suggested starts every 30 minutes. No assumption about service duration."""
    free = []
    for hour in range(9, 18):
        for minute in (0, 30):
            clock = f"{hour:02d}:{minute:02d}"
            try:
                if check_availability(day, clock):
                    free.append(clock)
            except ValueError:  # Earlier today
                continue
    return free


class Session:
    def __init__(self, name, car):
        self.name = name
        self.car = car
        self.day = None
        self.pending = None  # Immutable snapshot displayed to the customer

    def turn(self, text, chat):
        words = " ".join(text.lower().split()).strip(" .!,")
        words = words.replace(",", "")
        # Every reply consumes the previous confirmation opportunity.
        previous = self.pending
        self.pending = None

        if words in NO:
            self.day = None
            return "Draft cleared. Existing bookings are unchanged."

        if words in YES:
            if previous is None:
                return "No reviewed slot. Please ask about a date and time first."
            if choose(text, WRITE, chat) != "confirm_booking":
                return "No valid confirmation tool call. Please check the slot again."
            # SQLite checks uniqueness again at insert time.
            booking_id = book_appointment(*previous)
            if booking_id is None:
                return "Someone took this slot. Please choose another time."
            self.day = None
            return f"Local booking saved. ID {booking_id} | {previous[2]} {previous[3]}"

        # Reuse the Phase 9 parser, including kal, subah and shaam.
        day_word = extract_date(text)
        clock = extract_time(text)
        if day_word:
            self.day = (date.today() + timedelta(days=OFFSETS[day_word])).isoformat()
        if not self.day or (not day_word and not clock):
            return "Please give one day and time, e.g. tomorrow at 11 AM. No booking made."
        if clock:
            validate_slot(self.day, clock)
        selected = choose(text, READ, chat)
        if selected == "list_slots" and not clock:
            free = list_slots(self.day)
            return f"{self.day} | Suggested starts: " + (", ".join(free) or "None left")
        if selected != "check_availability" or not clock:
            return "No matching tool call. Try one clear slot request. Nothing saved."

        print("[Python] check_availability", self.day, clock)
        if not check_availability(self.day, clock):
            return "Slot taken. Please choose a different time."
        self.pending = (self.name, self.car, self.day, clock)
        return ("Available | " + " | ".join(self.pending) +
                "\nConfirm this exact booking? Say 'Yes, confirm' or 'No'.")


def run():
    import ollama
    initialize_database()
    print("Local demo. Use sample details. Type exit at the chat prompt to quit.")
    name = input("Name: ").strip()
    car = input("Vehicle: ").strip()
    if not name or not car:
        print("Both details are required.")
        return
    session = Session(name, car)
    while True:
        text = input("You: ").strip()
        if text.lower() == "exit":
            break
        if not text:
            continue
        try:
            print("AI:", session.turn(text, ollama.chat))
        except (ConnectionError, ValueError, sqlite3.Error, ollama.ResponseError) as error:
            print("Check failed:", error)


def self_test():
    """Use fake Qwen responses and real SQLite in a temporary directory."""
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from types import SimpleNamespace as Obj
    from unittest.mock import patch
    import database

    def fake(name):
        def chat(**kwargs):
            call = Obj(function=Obj(name=name, arguments={}))
            return Obj(message=Obj(tool_calls=[call]))
        return chat

    read = fake("check_availability")
    write = fake("confirm_booking")
    with TemporaryDirectory() as folder, patch.object(database, "DB_PATH", Path(folder)/"demo.db"):
        initialize_database()
        s = Session("Tapas", "Honda City")
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        assert "No reviewed" in s.turn("yes", write)
        assert "11:00" in s.turn("What slots are free tomorrow?", fake("list_slots"))
        assert "Available" in s.turn("11 AM", read)
        assert "cleared" in s.turn("No", write)
        assert "No reviewed" in s.turn("yes", write)
        assert check_availability(tomorrow, "11:00")
        assert "No matching" in s.turn("Tomorrow at 11 AM", write)
        assert "Available" in s.turn("Tomorrow at 11 AM", read)
        assert "15:00" in s.turn("Actually change it to 3 PM", read)
        assert "saved" in s.turn("Haan ji, book kardo", write)
        assert check_availability(tomorrow, "11:00")
        assert not check_availability(tomorrow, "15:00")
        assert "No reviewed" in s.turn("yes", write)
        assert "taken" in s.turn("Tomorrow at 3 PM", read)
        assert "Available" in s.turn("Kal subah 10 baje", read)
        s.turn("How much does it cost?", write)
        assert "No reviewed" in s.turn("yes", write)
        assert check_availability(tomorrow, "10:00")
    print("PASS - isolated booking checks completed.")


if __name__ == "__main__":
    if "--test" in sys.argv:
        self_test()
    else:
        run()
