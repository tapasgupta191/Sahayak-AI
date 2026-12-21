import ollama
import json

# Instructions for entity extraction
system_prompt = """
You are an information extraction system.

Extract the following information from the customer message:

1. name
2. vehicle
3. date
4. time

Rules:
- Return only JSON.
- Extract only explicitly provided information.
- Use null for missing information.
- Never invent customer information.
- Convert time into 24-hour HH:MM format.
- Preserve relative dates such as tomorrow.
- Return all four fields.

Example:

Input: My name is Rahul and I need service tomorrow at 2 PM.

Output:
{
    "name": "Rahul",
    "vehicle": null,
    "date": "tomorrow",
    "time": "14:00"
}
"""

# Test customer messages
test_messages = [
    "Hello, my name is Tapas.",
    "I own a Honda City.",
    "I want to book a service tomorrow at 11 AM.",
    "Actually change the time to 3 PM.",
    "Mera naam Rohit hai aur meri car Hyundai Creta hai.",
    "Kal subah 10 baje servicing karwani hai.",
    "How much will servicing cost?"
]

for user_message in test_messages:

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

    print("\n" + "=" * 50)

    print("Customer:", user_message)

    try:
        extracted_data = json.loads(response.message.content)

        print("Extracted Information:")

        print(json.dumps(extracted_data, indent=4))

    except json.JSONDecodeError:
        print("Invalid JSON received")
        print(response.message.content)

    print("\nInput tokens:", response.prompt_eval_count)

    print("Output tokens:", response.eval_count)

    print("Load time:",
          round(response.load_duration / 1e9, 3))

    print("Total time:",
          round(response.total_duration / 1e9, 3))