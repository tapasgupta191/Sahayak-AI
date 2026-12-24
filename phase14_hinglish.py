"""Compare two local speech recognition configurations. No database or audio files."""
from time import perf_counter
from phase14_v2 import record, prepare_audio

SWIFT = "MSpider3/whisper-hindi2hinglish-swift-ct2"
CASES = [
    ("I want to book a car service appointment tomorrow at eleven AM.",
     "Book service | tomorrow | 11 AM"),
    ("Mujhe kal subah das baje apni gaadi ki servicing karwani hai.",
     "Request service | tomorrow | 10 AM"),
    ("Bhai meri Honda City ki appointment kal shaam four PM pe reschedule kardo.",
     "Reschedule | Honda City | tomorrow | 4 PM"),
    ("Meri booking cancel mat karna, sirf price batao.",
     "Price inquiry | do NOT cancel"),
]


def decode(model, audio, language):
    start = perf_counter()
    segments, _ = model.transcribe(
        audio, task="transcribe", language=language, beam_size=5,
        temperature=0.0, vad_filter=True, condition_on_previous_text=False
    )
    text = " ".join(part.text.strip() for part in segments).strip()
    return text or "[no speech]", perf_counter() - start


def main():
    import sounddevice as sd
    from faster_whisper import WhisperModel

    print("Loading local CPU models. First Swift run downloads its weights.")
    models = [
        ("Base auto", WhisperModel("base", device="cpu", compute_type="int8"), None),
        # Swift's conversion recommends the English token for Roman Hindi.
        ("Swift en", WhisperModel(SWIFT, device="cpu", compute_type="int8"), "en")
    ]
    for index, (sentence, meaning) in enumerate(CASES):
        while True:
            print("\nRead aloud:", sentence)
            if input("Enter to record, or exit: ").strip().lower() == "exit":
                return
            samples, rate = record(sd, None, 10)
            if not samples.any():
                print("Silent microphone. Check mute.")
                continue
            if input("Enter to compare, r to retry: ").strip().lower() != "r":
                break
        audio = prepare_audio(samples, rate)
        print("Check for:", meaning)
        # Alternate which model runs first. Both get the same audio array.
        for label, model, language in (models if index % 2 == 0 else models[::-1]):
            text, elapsed = decode(model, audio, language)
            print(f"{label} ({elapsed:.2f}s): {text}", flush=True)
    print("Finished. Compare the actions, dates, times, vehicle and negation.")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print("Stopped.")
