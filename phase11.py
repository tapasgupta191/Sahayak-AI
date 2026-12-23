"""Learn native tool calling. This demo can only check a single slot."""
import json
import sqlite3
from datetime import date, timedelta

from booking_tools import check_availability
from entity_extractor import extract_date, extract_time

MODEL = "qwen2.5:3b"
DAYS = {"today": 0, "tomorrow": 1, "day after tomorrow": 2}

# Qwen receives this description. Python keeps the actual function.
TOOL = {
    "type": "function",
    "function": {
        "name": "check_availability",
        "description": "Check one car service slot. This cannot reserve it.",
        "parameters": {
            "type": "object",
            "properties": {
                "day": {"type": "string", "enum": list(DAYS)},
                "clock": {"type": "string", "description": "24-hour HH:MM, e.g. 15:00"}
            },
            "required": ["day", "clock"],
            "additionalProperties": False
        }
    }
}


def ask(text, chat):
    messages = [
        {"role": "system", "content": (
            "Call check_availability only for a specific service slot inquiry. "
            "Use today, tomorrow or day after tomorrow, and 24-hour HH:MM. "
            "Kal means tomorrow here. Never guess a missing date or time. "
            "We cannot book, cancel or provide prices. After a tool result "
            "reply with exactly FREE or TAKEN according to its status."
        )},
        {"role": "user", "content": text}
    ]

    # Step 1. Ask Qwen to select a tool. No database call has happened yet.
    request = chat(model=MODEL, messages=messages, tools=[TOOL],
                   options={"temperature": 0}).message
    calls = request.tool_calls or []
    if not calls:
        print("Qwen requested no tool. SQLite was not queried.")
        return
    if len(calls) != 1:
        print("Please ask about one slot at a time. No lookup made.")
        return

    tool = calls[0].function
    args = tool.arguments
    print("1. Qwen requested", tool.name, args)

    # Step 2. Refuse unknown functions and cross-check against the original text.
    if tool.name != "check_availability" or not isinstance(args, dict):
        print("Unsupported request. No lookup made.")
        return
    day, clock = extract_date(text), extract_time(text)
    if day not in DAYS or clock in (None, "invalid"):
        print("I need one day and a time such as tomorrow at 3 PM.")
        return
    if args != {"day": day, "clock": clock}:
        print("Model and Python disagree. Python read", day, clock, "- no lookup made.")
        return

    # Step 3. Python resolves the date and calls the existing Phase 10 function.
    actual_day = (date.today() + timedelta(days=DAYS[day])).isoformat()
    print("2. Python calls check_availability", actual_day, clock)
    available = check_availability(actual_day, clock)
    status = "FREE" if available else "TAKEN"
    print("3. SQLite result:", status)

    # Step 4. Return the result to Qwen. No tools are offered on this turn.
    messages.append(request)
    messages.append({"role": "tool", "tool_name": tool.name,
                     "content": json.dumps({"status": status})})
    reply = chat(model=MODEL, messages=messages,
                 options={"temperature": 0, "num_predict": 12}).message
    answer = (reply.content or "").strip().upper()
    print("4. Qwen read back:", answer)
    if answer != status:
        print("Read-back mismatch. Using the database result.")

    # A generated answer never overrides the database.
    wording = "available" if available else "already taken"
    print(f"Assistant: {actual_day} at {clock} is {wording}. No booking made.")


if __name__ == "__main__":
    import ollama

    print("Check one slot per question. Type exit to quit.")
    while True:
        text = input("You: ").strip()
        if text.lower() == "exit":
            break
        if text:
            try:
                ask(text, ollama.chat)
            except (ValueError, sqlite3.Error, ConnectionError, ollama.ResponseError) as error:
                print("Could not complete the check:", error)
