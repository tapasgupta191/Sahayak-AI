"""Paired local Whisper test. No recordings saved or agent actions triggered."""
import re
import time
import unicodedata
from phase14_v2 import record, prepare_audio

# Read exactly as shown. The third column is a Devanagari reference.
CASES = [
    ("English", "I want to book a car service appointment tomorrow at eleven AM.", ""),
    ("Hindi", "Mujhe kal subah das baje apni gaadi ki servicing karwani hai.",
     "मुझे कल सुबह दस बजे अपनी गाड़ी की सर्विसिंग करवानी है"),
    ("Hinglish", "Bhai meri Honda City ki appointment kal shaam four PM pe reschedule kardo.",
     "भाई मेरी होंडा सिटी की अपॉइंटमेंट कल शाम फोर पीएम पे रीशेड्यूल कर दो"),
]


def words(text):
    text = unicodedata.normalize("NFC", text.lower())
    text = re.sub(r"([ap])\s*\.\s*m\.?", r"\1m", text)
    text = re.sub(r"([0-9])(am|pm)\b", r"\1 \2", text)
    aliases = {"eleven":"11","das":"10","दस":"10","four":"4","फोर":"4","पीएम":"pm",
               "शाम":"shaam","कल":"kal","होंडा":"honda","सिटी":"city","की":"ki",
               "अपॉइंटमेंट":"appointment","पे":"pe","मेरी":"meri","भाई":"bhai",
               "रीशेड्यूल":"reschedule","कर":"kar","दो":"do"}
    text = re.sub(r"[^a-z0-9\u0900-\u0963]+", " ", text.replace("kardo","kar do"))
    return [aliases.get(w,w) for w in text.split()]


def wer(reference, result):
    # Minimum number of insertions, deletions and substitutions per reference word.
    a, b = words(reference), words(result)
    row = list(range(len(b)+1))
    for i, x in enumerate(a, 1):
        nxt = [i]
        for j, y in enumerate(b, 1):
            nxt.append(min(row[j]+1, nxt[-1]+1, row[j-1]+(x != y)))
        row = nxt
    return row[-1] / len(a)


def evaluate(model, clips, beam_size):
    times = []
    for (label, roman, hindi), audio in zip(CASES, clips):
        start = time.perf_counter()
        segments, info = model.transcribe(
            audio,
            beam_size=beam_size,
            vad_filter=True,
            condition_on_previous_text=False,
            initial_prompt=(
                "Car service centre customer conversation. "
                "Appointment booking, cancellation, rescheduling, "
                "vehicle maintenance, service charges, "
                "Honda, Hyundai, Maruti Suzuki, Toyota. "
                "Hindi and English conversation."
            )
        )
        text = "".join(s.text for s in segments).strip()
        elapsed = time.perf_counter() - start
        times.append(elapsed)
        use_hindi = bool(hindi and re.search(r"[\u0900-\u097f]", text))
        reference = hindi if use_hindi else roman
        print(f"\n{label} | {info.language} | {elapsed:.2f}s | RTF {elapsed*16000/len(audio):.3f}")
        print("Transcript:", text or "[empty]")
        print("Reference:", reference)
        print(f"Approx. normalized WER: {wer(reference,text):.1%}")
    print(f"Mean transcription time: {sum(times)/len(times):.2f}s")


def main():
    import sounddevice as sd
    from faster_whisper import WhisperModel
    clips = []
    for label, sentence, _ in CASES:
        print("\n", label, "-", sentence)
        while True:
            input("Press Enter to record for 10 seconds. Read the sentence exactly. ")
            samples, rate = record(sd, None, 10)
            if not samples.any():
                print("Silent input. Check the microphone.")
                continue
            if input("Enter to keep, or r to record again: ").strip().lower() != "r":
                clips.append(prepare_audio(samples, rate))
                break
    for size in ("base", "small"):
        print("\nLoading", size, "on CPU...")
        model = WhisperModel(size, device="cpu", compute_type="int8")
        for beam in (1, 5):
            print(f"\nModel: {size} | Beam size: {beam}")
            evaluate(model, clips, beam)

        del model
        

if __name__ == "__main__":
    main()
