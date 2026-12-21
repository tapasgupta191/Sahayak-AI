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


# 2. System prompt
system_prompt = """
You are an information extraction system.

Extract these four fields:
- name
- vehicle
- date
- time

Rules:
1. Extract only information explicitly present in
   the current customer message.
2. Never invent information.
3. Return null for missing fields.
4. Return only valid JSON.
5. Use 24-hour HH:MM time format.
6. Kal means tomorrow in future booking requests.
7. Subah means morning, not a date.
8. Aaj means today.
9. If only time is mentioned, all other fields
   must be null.
10. Preserve customer names and vehicle names
    exactly as written.

Required JSON format:

{
    "name": null,
    "vehicle": null,
    "date": null,
    "time": null
}
"""


# 3. Extract entities using Qwen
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
            "num_predict": 120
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


# 4. Update customer state
def update_state(extracted_data, user_message):

    for key, value in extracted_data.items():

        if key not in customer_state:
            continue

        if not isinstance(value, str):
            continue

        value = value.strip()

        if not value:
            continue

        # Prevent unsupported name or vehicle updates
        if key in ["name", "vehicle"]:

            if value.lower() not in user_message.lower():
                continue

        # Accept supported relative dates
        if key == "date":

            value = value.lower()

            date_words = {
                "tomorrow": ["tomorrow", "kal"],
                "today": ["today", "aaj"]
            }

            if value not in date_words:
                continue

            words = user_message.lower().split()

            if not any(
                word in words
                for word in date_words[value]
            ):
                continue

        # Validate time format
        if key == "time":

            if not re.fullmatch(
                r"([01]\d|2[0-3]):[0-5]\d",
                value
            ):
                continue

        customer_state[key] = value


# 5. Identify missing information
def get_next_question():

    if customer_state["name"] is None:
        return "Aapka naam kya hai?"

    if customer_state["vehicle"] is None:
        return "Aapki car ka model kya hai?"

    if customer_state["date"] is None:
        return "Aap today ya tomorrow servicing karwana chahenge?"

    if customer_state["time"] is None:
        return "Aap kis time appointment chahenge?"

    return None


# 6. Validate business hours
def validate_time():

    time_value = customer_state["time"]

    if time_value is None:
        return False

    hour = int(time_value.split(":")[0])

    if 9 <= hour < 18:
        return True

    return False


# 7. Start interactive conversation
print("AI Car Service Assistant")
print("Type 'exit' to end the conversation.")

while True:

    user_message = input("\nYou: ").strip()

    if user_message.lower() == "exit":
        print("Conversation ended.")
        break

    if not user_message:
        continue

    # Extract information
    extracted_data = extract_entities(user_message)

    print("\nExtracted Data:")
    print(json.dumps(extracted_data, indent=4))

    # Update stored information
    update_state(extracted_data, user_message)

    print("\nCurrent Customer State:")
    print(json.dumps(customer_state, indent=4))

    # Ask for missing information
    question = get_next_question()

    if question:
        print("\nAI:", question)
        continue

    # Check business hours
    if not validate_time():

        print(
            "\nAI: Sorry sir, hum 9 AM se 6 PM tak "
            "open hain. Koi doosra time bataiye."
        )

        customer_state["time"] = None
        continue

    # Display appointment details
    print("\n--- Appointment Summary ---")

    print("Name:", customer_state["name"])
    print("Vehicle:", customer_state["vehicle"])
    print("Date:", customer_state["date"])
    print("Time:", customer_state["time"])

    print(
        "\nAI: Aapki details mil gayi hain. "
        "Abhi slot availability check karna baaki hai."
    )