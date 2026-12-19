import ollama

response = ollama.chat(
    model="qwen2.5:3b",
    messages=[
        {
            "role":"user",
           "content": "Explain machine learning in 300 words." 
        }
    ]    
    
)
print("AI Response:")
print(response.message.content)

print("\n--- Performance Metrics ---")

print("Input tokens:", response.prompt_eval_count)

print("Output tokens:", response.eval_count)

print("Total duration:", response.total_duration / 1e9, "seconds")

print("Load duration:", response.load_duration / 1e9, "seconds")

print("Prompt duration:", response.prompt_eval_duration / 1e9, "seconds")

print("Generation duration:", response.eval_duration / 1e9, "seconds")

tps = response.eval_count / (response.eval_duration / 1e9)

print("Tokens per second:", round(tps, 2))