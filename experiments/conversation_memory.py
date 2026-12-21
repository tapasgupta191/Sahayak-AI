import ollama

# System instructions
system_prompt = """
You are a polite car service assistant.

Rules:
1. Respond in simple English.
2. Keep responses under 30 words.
3. Ask only one question at a time.
4. Use information already provided by the customer.
5. Never invent prices or appointment availability.
6. Never claim that an appointment has been booked.
7. Collect the customer's name, vehicle, date and time.
"""

# Initialise conversation history
messages = [
    {
        "role": "system",
        "content": system_prompt
    }
]

print("AI Service Assistant")
print("Type 'exit' to end the conversation.")

# Continuous conversation loop
while True:

    user_message = input("\nYou: ").strip()

    # Exit condition
    if user_message.lower() == "exit":
        print("Conversation ended.")
        break

    # Ignore empty messages
    if not user_message:
        continue

    # Store customer message
    messages.append({
        "role": "user",
        "content": user_message
    })

    # Generate AI response
    response = ollama.chat(
        model="qwen2.5:3b",
        messages=messages,

        options={
            "temperature": 0.2,
            "top_k": 20,
            "top_p": 0.9,
            "num_predict": 80
        }
    )

    # Extract AI response
    ai_response = response.message.content

    print("\nAI:", ai_response)

    # Store AI response
    messages.append({
        "role": "assistant",
        "content": ai_response
    })

    # Performance metrics
    print("\n--- Metrics ---")

    print("Messages in memory:", len(messages))

    print("Input tokens:", response.prompt_eval_count)

    print("Output tokens:", response.eval_count)

    print("Total time:",
          round(response.total_duration / 1e9, 3),
          "seconds")

    if response.eval_duration:
        tps = response.eval_count / (response.eval_duration / 1e9)
        print("Tokens per second:", round(tps, 2))