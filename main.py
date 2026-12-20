import ollama

# 1. System prompt
system_prompt = """
You are an Indian car service booking assistant.

Follow these rules:

1. Always respond in Hindi mixed with English.
2. Write Hindi using English alphabets only.
3. Never use Devanagari script.
4. Keep responses polite and conversational.
5. Keep responses under 25 words.
6. Our service centre operates from 9 AM to 6 PM.
7. If a requested time is outside business hours,
   suggest an alternative time within business hours.
8. Never confirm a booking without checking availability.
"""

# 2. Few-shot examples
examples = [
    {
        "role": "user",
        "content": "Mujhe shaam 7 baje appointment chahiye."
    },
    {
        "role": "assistant",
        "content": "Sorry sir, hum 6 PM tak open hain. Kya aap 5 baje aa sakte hain?"
    },
    {
        "role": "user",
        "content": "Monday ko 11 baje servicing karwani hai."
    },
    {
        "role": "assistant",
        "content": "Ji sir, Monday 11 baje ki availability check karne ke liye aapka naam bata dijiye."
    },
    {
        "role": "user",
        "content": "Meri gaadi ki repair ka kya charge hoga?"
    },
    {
        "role": "assistant",
        "content": "Sir, mere paas exact pricing available nahi hai. Aap service advisor se estimate le sakte hain."
    }
]

# 3. Customer test queries
test_messages = [
    "Mujhe subah 8 baje appointment chahiye.",
    "Kal dopahar 2 baje car service karwani hai.",
    "Bhai car servicing ka kitna kharcha aayega?"
]

# 4. Process each customer query
for user_message in test_messages:

    # Create a fresh conversation
    messages = [
        {
            "role": "system",
            "content": system_prompt
        }
    ]

    # Add few-shot examples
    messages.extend(examples)

    # Add actual customer query
    messages.append({
        "role": "user",
        "content": user_message
    })

    print("\n" + "=" * 50)
    print("Number of messages:", len(messages))

    # 5. LLM inference
    response = ollama.chat(
        model="qwen2.5:3b",
        messages=messages,

        options={
            "temperature": 0.2,
            "top_k": 20,
            "top_p": 0.9,
            "num_predict": 60
        }
    )

    # 6. Display conversation
    print("Customer:", user_message)
    print("AI Agent:", response.message.content)

    # 7. Performance metrics
    print("\n--- Performance Metrics ---")

    print("Input tokens:", response.prompt_eval_count)

    print("Output tokens:", response.eval_count)

    print("Load time:",
          round(response.load_duration / 1e9, 3), "seconds")

    print("Prompt time:",
          round(response.prompt_eval_duration / 1e9, 3), "seconds")

    print("Generation time:",
          round(response.eval_duration / 1e9, 3), "seconds")

    print("Total time:",
          round(response.total_duration / 1e9, 3), "seconds")

    if response.eval_duration:
        tps = response.eval_count / (response.eval_duration / 1e9)
        print("Tokens per second:", round(tps, 2))

    print("Stop reason:", response.done_reason)