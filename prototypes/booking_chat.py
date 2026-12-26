"""Start this demo with python booking_chat.py. The original main.py stays intact."""
import sqlite3
from database import initialize_database
from booking_tools import check_availability, book_appointment
from main import route
from state_manager import new_state, missing_field, get_next_question
from entity_extractor import extract_entities


def snapshot(state):
    return tuple(state[key] for key in ("name", "vehicle", "date", "time"))


class BookingChat:
    def __init__(self):
        self.state = new_state()
        self.reviewed = None

    def turn(self, text, classify, extract):
        command = text.strip().lower()
        if command == "exit":
            return "Bye!", True
        if command == "/reset":
            self.__init__()
            return "Draft cleared. Saved bookings are unchanged.", False

        if command == "/confirm":
            # Only an explicit command immediately after a successful check writes.
            previous = self.reviewed
            self.reviewed = None
            if previous is None or previous != snapshot(self.state):
                return "Pehle /check se details verify kijiye.", False
            booking_id = book_appointment(*previous)
            if booking_id is None:
                self.state["time"] = None
                return "Slot abhi book ho gaya. Doosra time batayein.", False
            self.__init__()
            return f"Local demo booking saved. ID {booking_id}.", False

        # Any other turn invalidates the previous confirmation opportunity.
        self.reviewed = None
        if command == "/check":
            if missing_field(self.state):
                return get_next_question(self.state), False
            name, car, day, clock = snapshot(self.state)
            if not check_availability(day, clock):
                self.state["time"] = None
                return "Yeh slot already booked hai. Doosra time batayein.", False
            self.reviewed = snapshot(self.state)
            return (f"Available: {name} | {car} | {day} | {clock}. "
                    "Details sahi hain toh /confirm likhein. Abhi slot reserve nahi hua."), False

        if command.startswith("/"):
            return "Use /check, /confirm, /reset or exit.", False

        reply, done = route(self.state, text, classify, extract)
        if not done and not missing_field(self.state):
            reply += " Type /check to review the draft."
        return reply, done


def run():
    from intent_classifier import classify_intent

    initialize_database()
    chat = BookingChat()
    print("Local demo | /check | /confirm | /reset | exit")
    while True:
        text = input("You: ").strip()
        if not text:
            continue
        try:
            reply, done = chat.turn(text, classify_intent, extract_entities)
        except (ValueError, ConnectionError, sqlite3.Error) as error:
            print("Unable to complete request:", error)
            continue
        print("AI:", reply)
        if done:
            break


if __name__ == "__main__":
    run()
