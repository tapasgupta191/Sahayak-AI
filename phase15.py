"""Phase 15. Offline Windows speech output with a temporary booking session."""
import argparse
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch


def spoken(text):
    """Read dates, 24-hour times and IDs in conversational English."""
    def slot(match):
        dt = datetime.strptime(match[0], "%Y-%m-%d %H:%M")
        minutes = dt.strftime(" %M") if dt.minute else ""
        return f"{dt:%B} {dt.day}, {dt.year} at {dt.hour % 12 or 12}{minutes} {dt:%p}"
    text = re.sub(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", slot, text)
    return text.replace("#", "number ").replace(" | ", ", ")


def speak(text):
    # Pass text as data, never interpolate it into a PowerShell command.
    command = """$ErrorActionPreference = 'Stop'
$voice = New-Object -ComObject SAPI.SpVoice
foreach ($item in $voice.GetVoices()) {
    if ($item.GetDescription() -match 'English') {
        $voice.Voice = $item
        break
    }
}
[void]$voice.Speak($env:VOICE_DEMO_TEXT, 16)
"""
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                   env=dict(os.environ, VOICE_DEMO_TEXT=spoken(text)), check=True, timeout=45)


def respond(agent, text, chat, say, ask):
    start = perf_counter()
    answer = agent.hear(text, chat)
    print(f"Agent ({perf_counter()-start:.2f}s): {answer}")
    say(answer + (" Check the preview and type your confirmation." if agent.pending else ""))
    if agent.pending:
        reply = ask(f"Type '{agent.pending[0]}' to accept, or Enter to discard: ")
        if reply.strip().lower() == "exit":
            return False
        result = agent.confirm(reply)
        print(result)
        say(result)
    return True


def run(args):
    import ollama
    from phase14_semantic_v2 import Agent, current
    if not args.text:
        import sounddevice as sd
        from faster_whisper import WhisperModel
        from phase14_hinglish import SWIFT, decode, record, prepare_audio
        model = WhisperModel(SWIFT, device="cpu", compute_type="int8")
    agent = Agent()
    print("Demo only. #1 tomorrow 11 AM, 3 PM taken. Commands: /status, /reset, exit")
    speak("How can I help with your car service appointment?")
    while True:
        line = input("You: " if args.text else "Press Enter to record or type a request: ").strip()
        if line.lower() == "exit":
            return
        if line == "/reset":
            agent = Agent()
            print("Draft cleared. Saved bookings are unchanged.")
            continue
        if line == "/status":
            row = current()
            message = f"Booking #1 for {row[1]}, {row[2]}, on {row[3]} {row[4]}." if row else "Booking #1 is no longer active."
            print(message)
            speak(message)
            continue
        if not line:
            if args.text:
                continue
            samples, rate = record(sd, None, args.seconds)
            line, duration = decode(model, prepare_audio(samples,rate), "en")
            print(f"Swift ({duration:.2f}s): {line}")
        try:
            if not respond(agent, line, ollama.chat, speak, input):
                return
        except (ValueError, ConnectionError, ollama.ResponseError) as exc:
            print("Request stopped:", exc)
            agent = Agent()


def test():
    from types import SimpleNamespace as Obj
    from phase14_semantic_v2 import Agent, current
    def fake(**kwargs):
        return Obj(message=Obj(tool_calls=[Obj(function=Obj(name="reschedule",arguments={}))]))
    assert spoken("2026-12-25 16:00") == "December 25, 2026 at 4 PM"
    assert "12 PM" in spoken("2026-12-25 12:00")
    heard = []
    agent = Agent()
    respond(agent, "Move my appointment tomorrow", fake, heard.append, None)
    assert "time" in heard[-1]
    respond(agent, "Four PM.", None, heard.append, lambda _: "")
    assert current()[-1] == "11:00"
    respond(agent, "Move my appointment tomorrow at 4 pm", fake, heard.append, lambda _: "confirm move 1")
    assert current()[-1] == "16:00" and "Moved" in heard[-1]
    print("PASS - simulated speech output and Qwen, temporary SQLite")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    for mode in ("speaker", "text", "test"):
        group.add_argument("--"+mode, action="store_true")
    parser.add_argument("--seconds", type=int, choices=range(3,31), default=8)
    options = parser.parse_args()
    try:
        if options.speaker:
            speak("Hello Tapas. This is a speaker test. Your example appointment is at 4 PM.")
            print("Playback command completed. Check that you heard the voice.")
        else:
            import database
            from phase13 import seed
            with TemporaryDirectory() as folder, patch.object(database, "DB_PATH", Path(folder)/"demo.db"):
                seed()
                if options.test:
                    test()
                else:
                    run(options)
    except (FileNotFoundError, subprocess.SubprocessError) as exc:
        print("Check Windows PowerShell and the default audio output. Error:", exc)
    except (KeyboardInterrupt, EOFError):
        print("Stopped.")
