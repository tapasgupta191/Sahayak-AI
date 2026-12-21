import ollama
import json
import re


# 1. Customer state

customer_state = {
    "name": None,
    "vehicle": None,
    "date": None,
    "time": None
}


# 2. LLM instructions

system_prompt = """
You are an information extraction system.

Extract only the customer's name and vehicle model.

Rules:
1. Extract only explicitly mentioned information.
2. Never invent information.
3. Return null for missing information.
4. Preserve the original name and vehicle spelling.
5. Return only JSON.
6. Do not extract dates or times.

Required format:

{
    "name": null,
    "vehicle": null
}
"""


# 3. LLM-based extraction

def extract_entities(user_message):

    response = ollama.chat(
        model="qwen2.5:3b",

        messages=[
            {
                "role": "system",
                "content": system_prompt
            },
            {
                "role": "user",
                "content": user_message
            }
        ],

        format="json",

        options={
            "temperature": 0,
            "num_predict": 80
        }
    )

    try:
        data = json.loads(response.message.content)

        if isinstance(data, dict):
            return data

        return {}

    except json.JSONDecodeError:
        print("Invalid JSON received.")
        return {}


# 4. Rule-based date extraction

def extract_date(user_message):

    text = user_message.lower()

    if re.search(r"\bday after tomorrow\b", text):
        return "day after tomorrow"

    if re.search(r"\b(tomorrow|kal)\b", text):
        return "tomorrow"

    if re.search(r"\b(today|aaj)\b", text):
        return "today"

    return None


# 5. Rule-based time extraction

def extract_time(user_message):

    text = user_message.lower()

    # English time: 8 AM, 3 PM, 10:30 AM

    match = re.search(
        r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b",
        text
    )

    if match:

        hour = int(match.group(1))

        minute = int(match.group(2) or 0)

        period = match.group(3)

        if not 1 <= hour <= 12:
            return None

        if not 0 <= minute <= 59:
            return None

        if period == "pm" and hour != 12:
            hour += 12

        if period == "am" and hour == 12:
            hour = 0

        return f"{hour:02d}:{minute:02d}"

    # Hinglish time: subah 10 baje

    match = re.search(
        r"\b(subah|dopahar|shaam|sham|raat)\s+(\d{1,2})\s*baje\b",
        text
    )

    if match:

        period = match.group(1)

        hour = int(match.group(2))

        if not 1 <= hour <= 12:
            return None

        if period in ["dopahar", "shaam", "sham", "raat"]:

            if hour != 12:
                hour += 12

        if period == "raat" and hour == 12:
            hour = 0

        return f"{hour:02d}:00"

    # 24-hour format: 15:30

    match = re.search(
        r"\b([01]\d|2[0-3]):([0-5]\d)\b",
        text
    )

    if match:
        return match.group(0)

    return None


# 6. Business-hours validation

def validate_time(time_value):

    if time_value is None:
        return False

    return "09:00" <= time_value < "18:00"


# 7. Update customer details

def update_state(extracted_data, user_message):

    for key in ["name", "vehicle"]:

        value = extracted_data.get(key)

        if not isinstance(value, str):
            continue

        value = value.strip()

        if value.lower() in ["", "null", "none"]:
            continue

        if value.lower() in user_message.lower():
            customer_state[key] = value

    date = extract_date(user_message)

    if date is not None:
        customer_state["date"] = date

    time_value = extract_time(user_message)

    if time_value is not None:

        if validate_time(time_value):
            customer_state["time"] = time_value

        else:
            customer_state["time"] = None
            return False

    return True


# 8. Identify missing fields

def get_next_question():

    if customer_state["name"] is None:
        return "Aapka naam kya hai?"

    if customer_state["vehicle"] is None:
        return "Aapki car ka model kya hai?"

    if customer_state["date"] is None:
        return "Aap kis din servicing karwana chahenge?"

    if customer_state["time"] is None:
        return "Aap kis time appointment chahenge?"

    return None


# 9. Interactive application

print("AI Car Service Assistant")
print("Type 'exit' to end the conversation.")

while True:

    user_message = input("\nYou: ").strip()

    if user_message.lower() == "exit":
        print("Conversation ended.")
        break

    if not user_message:
        continue

    # LLM extraction
    extracted_data = extract_entities(user_message)

    print("\nLLM Extracted Data:")
    print(json.dumps(extracted_data, indent=4))

    # Rule-based extraction
    print("\nRule-Based Extraction:")

    print("Date:", extract_date(user_message))
    print("Time:", extract_time(user_message))

    # Update state
    valid = update_state(extracted_data, user_message)

    print("\nCurrent Customer State:")

    print(json.dumps(customer_state, indent=4))

    # Reject invalid appointment hours
    if not valid:

        print(
            "\nAI: Sorry sir, hum 9 AM se 6 PM tak "
            "open hain. Koi doosra time bataiye."
        )

        continue

    # Ask for missing details
    question = get_next_question()

    if question:

        print("\nAI:", question)

        continue

    # Display summary

    print("\n--- Appointment Summary ---")

    print("Name:", customer_state["name"])

    print("Vehicle:", customer_state["vehicle"])

    print("Date:", customer_state["date"])

    print("Time:", customer_state["time"])

    print(
        "\nAI: Aapki details mil gayi hain. "
        "Abhi slot availability check karna baaki hai."
    )