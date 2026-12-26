"""Push-to-talk lab. Speech only proposes actions. A typed command commits the preview."""
import argparse
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

import database
from phase13 import Assistant, seed
from phase14_hinglish import SWIFT, decode, prepare_audio, record

NUMBERS = dict(zip("one two three four five six seven eight nine ten eleven twelve".split(), range(1,13)))
NUMBERS.update(dict(zip("ek do teen chaar paanch chhe saat aath nau das gyarah barah".split(), range(1,13))))
NUMBERS.update({"char":4, "panch":5, "che":6, "gyaarah":11, "baara":12})


def normalize(text):
    text = text.lower().replace("’", "'")
    text = re.sub(r"([ap])\s*\.\s*m\.?", r"\1m", text)
    text = re.sub(r"(\d)(am|pm)\b", r"\1 \2", text)
    # Restrict number conversion to time phrases. 'kar do' must stay 'kar do'.
    text = re.sub(r"\b([a-z]+)\s+(?=am\b|pm\b|baje\b)",
                  lambda m: str(NUMBERS.get(m[1], m[1])) + " ", text)
    return " ".join(text.split()).strip(" .,?!")


class Demo:
    def __init__(self):
        self.bot = Assistant("Tapas", "Honda City")
        self.clear()

    def clear(self):
        self.bot.new = self.bot.pending = None
        self.expected = None

    def hear(self, raw, chat):
        # Every new recording invalidates any earlier proposal.
        self.clear()
        text = normalize(raw)
        text = re.sub(r"^((?:please )?)moves\b", r"\1move", text)
        print("Normalized:", text)
        if re.search(r"\b(price|charges?|cost|kharcha|fees?)\b", text):
            return "Exact price unavailable. No appointment changed."
        if re.search(r"\b(mat|nahi|nahin|no|not|don't|never|dont|without)\b", text):
            return "No action. Please repeat the single action you want."
        if re.search(r"\bis\s+schedule\b", text):
            return "New booking or change? Say 'Move my appointment to tomorrow at 4 PM' to change it."
        if re.search(r"\bpencil\b", text):
            return "I heard 'pencil'. No change. Repeat the action or type: text cancel my appointment"
        if not text or text.startswith("/") or re.search(r"\b(confirm|yes|haan)\b", text):
            return "Voice cannot confirm. Repeat a complete request."
        if re.search(r"\b(cancel|cancelled|cancellation|kansel)\b", text):
            action = "cancel"
        elif re.search(r"\b(move|shift|change|reschedule|postpone|badal)\b", text):
            action = "move"
        elif re.search(r"\b(book|booking|service|servicing|available|availability|check)\b", text):
            action = "new"
        else:
            return "Please say book, move or cancel in a complete request."

        if action == "new":
            self.bot.turn("/new", chat)
            message = self.bot.turn(text, chat)
            if self.bot.new.pending:
                self.expected = "confirm book"
                return message.splitlines()[0]
            return message

        # One existing booking in this exercise. Never take an ID from the transcript.
        self.bot.turn("/manage 1", chat)
        message = self.bot.turn(text, chat)
        if self.bot.pending:
            phrase = self.bot.pending[0]
            if phrase != f"confirm {action} 1":
                self.clear()
                return "Qwen and Python disagreed on the action. Please repeat."
            self.expected = phrase
            return message.splitlines()[0]
        return message

    def typed(self, answer, chat):
        try:
            if not self.expected or answer.strip().lower() != self.expected:
                return "Discarded. Nothing changed."
            command = "yes" if self.expected == "confirm book" else self.expected
            return self.bot.turn(command, chat)
        finally:
            self.clear()


def test():
    from types import SimpleNamespace as Obj
    from booking_tools import check_availability, get_appointment
    def fake(**kw):
        name = kw["tools"][0]["function"]["name"]
        if name == "preview_cancel" and "move" in kw["messages"][-1]["content"]:
            name = "preview_move"
        call = Obj(function=Obj(name=name, arguments={}))
        return Obj(message=Obj(tool_calls=[call]))
    day = seed()
    d = Demo()
    assert "taken" in d.hear("Book tomorrow at 11 a.m.", fake)
    d.hear("Mujhe kal subah das baje apni gaadi ki servicing karvaani hai.", fake)
    assert d.expected == "confirm book" and check_availability(day,"10:00")
    d.typed("confirm book", fake)
    assert not check_availability(day,"10:00")
    assert "change?" in d.hear("kal shaam 4PM par is schedule kar do", None)
    assert "price" in d.hear("Meri booking cancel mat karna sirph price batao.", None)
    d.hear("Cancel my booking", fake)
    d.hear("confirm cancel 1", None)
    assert "Discarded" in d.typed("confirm cancel 1", fake)
    assert "pencil" in d.hear("Pencil my appointment.", None)
    assert d.expected is None and get_appointment(1)["status"] == "confirmed"
    d.hear("Moves my appointment to tomorrow at 4PM.", fake)
    assert d.expected == "confirm move 1"
    assert "Discarded" in d.typed("confirm cancel 1", fake)
    d.hear("Move my appointment to tomorrow at four PM", fake)
    assert get_appointment(1)["appointment_time"] == "11:00"
    d.typed("confirm move 1", fake)
    assert get_appointment(1)["appointment_time"] == "16:00"
    d.hear("Cancel my booking", fake)
    d.typed("no", fake)
    assert get_appointment(1)["status"] == "confirmed"
    d.hear("Cancel my appointment.", fake)
    d.typed("confirm cancel 1", fake)
    assert get_appointment(1)["status"] == "cancelled"
    assert check_availability(day, "16:00")
    print("PASS - simulated transcripts and Qwen, temporary SQLite")


def run(seconds):
    import ollama
    import sounddevice as sd
    from faster_whisper import WhisperModel
    model = WhisperModel(SWIFT, device="cpu", compute_type="int8")
    seed()
    demo = Demo()
    print("Temporary demo. Tapas, Honda City. Existing #1 tomorrow 11 AM. 3 PM occupied.")
    print("Move/cancel refers only to #1. Speak one request with a complete day and time.")
    while True:
        entry = input("Enter to record | text <request> | exit: ").strip()
        if entry.lower() == "exit":
            break
        try:
            if entry.lower().startswith("text "):
                raw = entry[5:].strip()
                print("Typed request (microphone skipped):", raw)
            elif entry:
                print("No pending confirmation. No action taken. Press Enter to record.")
                continue
            else:
                samples, rate = record(sd, None, seconds)
                if not samples.any():
                    print("Silent input. Check the microphone.")
                    continue
                raw, elapsed = decode(model, prepare_audio(samples,rate), "en")
                print(f"Swift ({elapsed:.2f}s): {raw}")
            start = perf_counter()
            message = demo.hear(raw, ollama.chat)
            print(f"Agent ({perf_counter()-start:.2f}s): {message}")
            if demo.expected:
                answer = input(f"Type '{demo.expected}' to accept, anything else to discard: ")
                if answer.strip().lower() == "exit":
                    break
                print(demo.typed(answer, ollama.chat))
        except (ValueError, ConnectionError, ollama.ResponseError, sd.PortAudioError) as error:
            print("Request failed:", error)
        finally:
            demo.clear()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--seconds", type=int, choices=range(3,31), default=8)
    args = parser.parse_args()
    with TemporaryDirectory() as folder, patch.object(database, "DB_PATH", Path(folder)/"demo.db"):
        if args.test:
            test()
        else:
            run(args.seconds)
