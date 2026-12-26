import ollama
import pandas as pd

from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix
)


# 1. Define possible intents

intents = [
    "book_appointment",
    "reschedule_appointment",
    "cancel_appointment",
    "price_inquiry",
    "provide_details",
    "end_conversation",
    "other"
]


# 2. Create labelled evaluation dataset

dataset = [

    # Booking
    ("I want to book a car service.", "book_appointment"),
    ("Mujhe servicing karwani hai.", "book_appointment"),
    ("Schedule a service for tomorrow.", "book_appointment"),
    ("Kal appointment book kardo.", "book_appointment"),

    # Rescheduling
    ("Change my existing appointment.", "reschedule_appointment"),
    ("Meri booking ka time change kardo.", "reschedule_appointment"),
    ("Move my appointment to Friday.", "reschedule_appointment"),
    ("I want to postpone my booking.", "reschedule_appointment"),

    # Cancellation
    ("Cancel my appointment.", "cancel_appointment"),
    ("Meri booking cancel kardo.", "cancel_appointment"),
    ("Please remove my existing booking.", "cancel_appointment"),
    ("I want to cancel my service booking.", "cancel_appointment"),

    # Pricing
    ("How much does servicing cost?", "price_inquiry"),
    ("Kitna kharcha aayega?", "price_inquiry"),
    ("What are your service charges?", "price_inquiry"),
    ("Service ka price kya hai?", "price_inquiry"),

    # Customer details
    ("My name is Tapas.", "provide_details"),
    ("I own a Honda City.", "provide_details"),
    ("Mera naam Rahul hai.", "provide_details"),
    ("My car is a Hyundai Creta.", "provide_details"),

    # End conversation
    ("Please end this call.", "end_conversation"),
    ("I am not interested.", "end_conversation"),
    ("Abhi baat nahi karni.", "end_conversation"),
    ("Please do not call me again.", "end_conversation"),

    # Other
    ("What is the weather today?", "other"),
    ("Who is the president of India?", "other"),
    ("Tell me a joke.", "other"),
    ("What is machine learning?", "other")

]


# 3. Convert dataset into a DataFrame

df = pd.DataFrame(
    dataset,
    columns=["message", "actual_intent"]
)


# 4. Classification prompt

system_prompt = """
You are an intent classification system for an
automobile service centre.

Classify each customer message into exactly
one of seven categories.

Understand English, Hindi and Hinglish.

CATEGORIES:

1. book_appointment

Customer wants a new service or appointment.
This includes implicit requests for servicing,
even when the word booking is absent.

2. reschedule_appointment

Customer wants to modify an existing booking,
including its date or time.

3. cancel_appointment

Customer explicitly wants to cancel an
existing appointment.

4. price_inquiry

Customer asks about costs, charges,
fees, estimates or pricing.

5. provide_details

Customer supplies personal or vehicle details
without requesting a new service.

6. end_conversation

Customer explicitly wants to end the call,
declines the service or requests no further contact.

7. other

Unrelated questions, general knowledge,
entertainment, greetings or unsupported requests.

IMPORTANT RULES:

- An unrelated question belongs to other.
- Never classify an unrelated question as
  end_conversation.
- A desire to get a vehicle serviced is
  book_appointment.
- Providing a vehicle name alone is
  provide_details.
- Cancelling a booking and ending a call
  are different actions.

EXAMPLES:

Customer: Gaadi ki service karani thi.
Intent: book_appointment

Customer: Can you arrange maintenance for my car?
Intent: book_appointment

Customer: Meri appointment next week shift karo.
Intent: reschedule_appointment

Customer: Please cancel my scheduled service.
Intent: cancel_appointment

Customer: Oil change ka rate batao.
Intent: price_inquiry

Customer: Mere paas Maruti Swift hai.
Intent: provide_details

Customer: Mujhe dobara phone mat karna.
Intent: end_conversation

Customer: Which country won the cricket match?
Intent: other

Customer: What is the capital of France?
Intent: other

OUTPUT RULES:

Return only the exact intent category name.
Do not explain your answer.
Do not add punctuation.
Do not include the word Intent.
Do not generate multiple categories.
"""

# 5. Intent classification function

def classify_intent(message):

    response = ollama.chat(
        model="qwen2.5:3b",

        messages=[
            {
                "role": "system",
                "content": system_prompt
            },
            {
                "role": "user",
                "content": message
            }
        ],

        options={
            "temperature": 0,
            "num_predict": 30
        }
    )

    prediction = response.message.content.strip().lower()

    if prediction not in intents:
        print("Unexpected model output:", prediction)
        return "invalid_output"

    return prediction


# 6. Run evaluation

if __name__ == "__main__":

    predictions = []

    for index, row in df.iterrows():

        message = row["message"]

        actual = row["actual_intent"]

        predicted = classify_intent(message)

        predictions.append(predicted)

        print("\nTest:", index + 1)

        print("Customer:", message)

        print("Actual:", actual)

        print("Predicted:", predicted)

        if actual == predicted:
            print("Result: CORRECT")

        else:
            print("Result: INCORRECT")


    # 7. Store predictions in DataFrame

    df["predicted_intent"] = predictions

    df["correct"] = (
        df["actual_intent"] == df["predicted_intent"]
    )


    # 8. Calculate accuracy

    accuracy = accuracy_score(
        df["actual_intent"],
        df["predicted_intent"]
    )

    print("\n" + "=" * 50)

    print("MODEL EVALUATION")

    print("=" * 50)

    print("Total samples:", len(df))

    print("Correct predictions:", df["correct"].sum())

    print("Accuracy:", round(accuracy * 100, 2), "%")


    # 9. Classification report

    print("\nCLASSIFICATION REPORT")

    print(
        classification_report(
            df["actual_intent"],
            df["predicted_intent"],
            labels=intents,
            zero_division=0
        )
    )


    # 10. Confusion matrix

    print("\nCONFUSION MATRIX")

    labels = intents.copy()

    if "invalid_output" in predictions:
        labels.append("invalid_output")

    matrix = confusion_matrix(
        df["actual_intent"],
        df["predicted_intent"],
        labels=labels
    )

    matrix_df = pd.DataFrame(
        matrix,
        index=labels,
        columns=labels
    )

    print(matrix_df.to_string())


    # 11. Display incorrect predictions

    print("\nINCORRECT PREDICTIONS")

    errors = df[df["correct"] == False]

    print(errors.to_string(index=False))


    # 12. Save results

    df.to_csv(
        "intent_results.csv",
        index=False
    )

    matrix_df.to_csv("confusion_matrix.csv")

    print("\nResults saved successfully.")