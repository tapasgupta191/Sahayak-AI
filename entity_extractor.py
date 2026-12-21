"""Use Qwen for customer details and Python for dates and times."""
import json
import re


def extract_entities(text, expected):
    import ollama

    prompt = f"""Extract only the customer's name and car make/model.
The assistant is currently asking about {expected or 'service booking'}.
A short answer may supply just that field. Copy exact words from the message.
Do not use an example or invent details. Use JSON null for absent values.
Return a JSON object with keys name and vehicle."""
    result = ollama.chat(
        model="qwen2.5:3b",
        messages=[{"role": "system", "content": prompt},
                  {"role": "user", "content": text}],
        format="json",
        options={"temperature": 0, "num_predict": 80},
    )
    data = json.loads(result.message.content)
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return data


def extract_date(text):
    # "kal" means tomorrow in this future-booking exercise.
    match = re.search(r"\b(day after tomorrow|tomorrow|kal|today|aaj)\b", text.lower())
    if match:
        day = match.group()
        return {"kal": "tomorrow", "aaj": "today"}.get(day, day)
    return None


def extract_time(text):
    """Return HH:MM, None if absent, or 'invalid' for malformed times."""
    text = text.lower()
    clock = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", text)
    hindi = re.search(r"\b(subah|dopahar|shaam|sham|raat)\s+(\d{1,2})\s*baje\b", text)
    if clock:
        hour, minute, period = clock.groups()
        hour, minute = int(hour), int(minute or 0)
    elif hindi:
        part, number = hindi.groups()
        hour, minute = int(number), 0
        period = "am" if part == "subah" or (part == "raat" and hour == 12) else "pm"
    else:
        match = re.search(r"\b(\d{1,2}):(\d{2})\b", text)
        if not match:
            return None
        hour, minute = map(int, match.groups())
        if hour > 23 or minute > 59:
            return "invalid"
        return f"{hour:02d}:{minute:02d}"

    if not 1 <= hour <= 12 or minute > 59:
        return "invalid"
    hour = hour % 12 + (12 if period == "pm" else 0)
    return f"{hour:02d}:{minute:02d}"
