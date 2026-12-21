import re

from entity_extractor import (
    extract_date,
    extract_time,
    extract_entities
)

from state_manager import (
    new_state,
    missing_field,
    get_next_question,
    update_state
)


# 1. Intent routing function

def route(state, text, classify, extract):

    active = state["active_workflow"] == "booking"

    expected = missing_field(state) if active else None

    day = extract_date(text)
    clock = extract_time(text)

    # 2. Context-aware time recognition

    time_reply = re.fullmatch(
        r"(?:actually\s+)?"
        r"(?:(?:change|make)\s+it\s+(?:to\s+)?)?"
        r"(?:\d{1,2}(?::\d{2})?\s*(?:am|pm)"
        r"|\d{1,2}:\d{2}"
        r"|(?:subah|shaam|sham|dopahar|raat)"
        r"\s+\d{1,2}\s*baje)[.!]?",
        text.strip(),
        re.IGNORECASE
    )

    if active and time_reply and clock is not None:
        intent = "provide_details"

    else:
        intent = classify(text)

    print(f"[intent={intent}, waiting_for={expected}]")

    # 3. Pricing enquiry

    if intent == "price_inquiry":

        return (
            "Exact charges abhi available nahi hain. "
            + get_next_question(state)
        ), False

    # 4. End conversation

    if intent == "end_conversation":

        return (
            "Dhanyavaad. Conversation yahin khatam karte hain."
        ), True

    # 5. Cancellation

    if intent == "cancel_appointment":

        return (
            "Existing booking cancel karne ka feature "
            "abhi available nahi hai. "
            "Draft hatane ke liye /reset likhein."
        ), False

    # 6. Rescheduling

    draft_edit = (
        active
        and (day or clock)
        and not re.search(
            r"\b(existing|confirmed|booked|booking id)\b",
            text.lower()
        )
    )

    if intent == "reschedule_appointment" and not draft_edit:

        return (
            "Existing booking ko abhi reschedule "
            "nahi kar sakte."
        ), False

    # 7. Invalid model output

    if intent == "invalid_output":

        return (
            "Samajh nahi aaya. Please dobara batayein."
        ), False

    # 8. Handle short customer replies

    short_answer = (
        active
        and expected in ("name", "vehicle")
        and len(text.split()) <= 4
        and "?" not in text
    )

    # 9. Handle unrelated questions

    if intent == "other" and not (short_answer or draft_edit):

        return (
            "Main car service mein help kar sakta hoon. "
            + get_next_question(state)
        ), False

    # 10. Entity extraction

    details = {}

    if not time_reply and (
        expected in ("name", "vehicle")
        or intent in ("provide_details", "book_appointment")
    ):

        details = extract(text, expected)

        if intent == "other":

            details = {
                expected: details.get(expected)
            }

    # 11. Update customer state

    reply = update_state(
        state,
        text,
        details,
        day,
        clock
    )

    return reply, False


# 12. Main application

def main():

    from intent_classifier import classify_intent

    state = new_state()

    print("AI Car Service Assistant")

    print("Type /reset to clear the draft.")

    print("Type exit to end the conversation.")

    while True:

        text = input("\nYou: ").strip()

        if not text:
            continue

        if text.lower() == "exit":
            break

        if text.lower() == "/reset":

            state = new_state()

            print("Draft cleared.")

            continue

        try:

            reply, finished = route(
                state,
                text,
                classify_intent,
                extract_entities
            )

        except (ValueError, ConnectionError) as error:

            print("Check Ollama or retry:", error)

            continue

        print("State:", state)

        print("AI:", reply)

        if finished:
            break


# 13. Run application

if __name__ == "__main__":
    main()