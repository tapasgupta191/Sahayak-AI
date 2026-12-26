"""One in-memory draft per conversation. No database writes."""
from datetime import date, datetime, timedelta

QUESTIONS = {
    "name": "Aapka naam kya hai?",
    "vehicle": "Aapki car ka model kya hai?",
    "date": "Aaj, kal ya day after tomorrow?",
    "time": "Kis time aana chahenge? AM ya PM bhi batayein.",
}


def new_state():
    return {"active_workflow": None, "name": None, "vehicle": None,
            "date": None, "time": None}


def missing_field(state):
    for key in QUESTIONS:
        if state[key] is None:
            return key
    return None


def get_next_question(state):
    if not state["active_workflow"]:
        return "Kya aap car service book karna chahenge?"
    key = missing_field(state)
    if key:
        return QUESTIONS[key]
    return (f"Draft: {state['name']} | {state['vehicle']} | "
            f"{state['date']} | {state['time']}. "
            "Availability check baaki hai. Booking confirm nahi hui hai.")


def validate_time(value):
    # Input has already been normalised to HH:MM.
    return value != "invalid" and "09:00" <= value < "18:00"


def update_state(state, text, details, day, clock):
    state["active_workflow"] = "booking"
    for key in ("name", "vehicle"):
        value = details.get(key)
        if isinstance(value, str):
            value = value.strip()
            if value.lower() not in ("", "null", "none") and value.lower() in text.lower():
                state[key] = value

    if day:
        offset = {"today": 0, "tomorrow": 1, "day after tomorrow": 2}[day]
        state["date"] = (date.today() + timedelta(days=offset)).isoformat()

    if clock is not None:
        if not validate_time(clock):
            state["time"] = None
            return "Please 9 AM se 6 PM ke beech ka time batayein, 6 PM se pehle."
        state["time"] = clock

    if state["date"] and state["time"]:
        selected = datetime.fromisoformat(state["date"] + "T" + state["time"])
        if selected <= datetime.now():
            state["time"] = None
            return "Yeh time beet chuka hai. Koi aage ka time batayein."
    return get_next_question(state)
