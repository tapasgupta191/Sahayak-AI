"""Phase 17.5B. One LiveKit clip per turn. Temporary demo, typed approvals only."""
import argparse
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

import database
from phase16_3 import base, route
from phase17_stt import RATE, SECONDS, compare, transmit, waveform


def recognize(clip, received, model, decode):
    passed, detail = compare(clip, received)
    print("Audio:", detail)
    if not passed:
        print("Audio check failed. Repeat the request.")
        return ""
    # Only the agent-side audio goes into Swift.
    text, seconds = decode(model, waveform(received), "en")
    print(f"LiveKit transcript ({seconds:.2f}s): {text}")
    return "" if text.strip() in ("", "[no speech]") else text


def run(text_mode):
    import ollama
    if not text_mode:
        import sounddevice as sd
        from faster_whisper import WhisperModel
        from phase14_hinglish import SWIFT, decode
        print("Loading Swift. Mic:", sd.query_devices(kind="input")["name"])
        model = WhisperModel(SWIFT, device="cpu", compute_type="int8")
    base.SYSTEM += """
A request to get a car serviced is new_booking unless changing an existing visit.
An existing appointment time change is reschedule. A price question with
a negated cancellation is price. If unsure, clarify."""
    ollama.chat(model=base.MODEL, messages=[], keep_alive="15m")
    bot = base.Agent()
    print("Temporary demo. Only #1 can move or cancel. Tomorrow 11 AM booked, 3 PM taken.")
    print("Commands: /status for #1, /reset for draft, exit. Changes require typed approval.")
    while True:
        line = input("Text: " if text_mode else "Enter to record or type a command: ").strip()
        if line.lower() == "exit":
            return
        if line == "/status":
            print("Booking #1:", base.current())
            continue
        if line == "/reset":
            bot = base.Agent()
            print("Draft cleared.")
            continue
        if text_mode:
            raw = line
        elif line:
            print("Press Enter without typing to record.")
            continue
        else:
            print(f"Speak now for {SECONDS} seconds!", flush=True)
            clip = sd.rec(RATE*SECONDS, samplerate=RATE, channels=1, dtype="int16", blocking=True)
            received = asyncio.run(transmit(clip))
            raw = recognize(clip, received, model, decode)
        if not raw:
            continue
        start = perf_counter()
        answer, _, finished = route(bot, raw, ollama.chat, "en")
        print(f"Agent ({perf_counter()-start:.2f}s): {answer}")
        if finished:
            return
        if bot.pending:
            typed = input(f"Review carefully. Type '{bot.pending[0]}' or Enter to discard: ")
            if typed.strip().lower() == "exit":
                return
            print(bot.confirm(typed))


def test():
    from types import SimpleNamespace as Obj
    import numpy as np
    def fake(label):
        call = Obj(function=Obj(name=label, arguments={}))
        return lambda **kw: Obj(message=Obj(tool_calls=[call]))
    x = np.zeros(RATE*SECONDS, dtype=np.int16)
    x[400] = 16384
    def decoder(model, audio, lang):
        assert audio.max() == .25
        return "Move my appointment to tomorrow at 4 PM.", 0
    raw = recognize(x, (x//2).tobytes(), None, decoder)
    bot = base.Agent()
    old = base.current()
    route(bot, "Meri booking cancel mat karna sirph price batao.", fake("cancel"), "en")
    assert not bot.pending and old == base.current()
    route(bot, "Book my car service tomorrow at 11.", fake("new_booking"), "en")
    assert not bot.pending
    bot = base.Agent()
    route(bot, raw, fake("reschedule"), "en")
    assert bot.pending[0] == "confirm move 1" and base.current() == old
    bot.confirm("")
    assert base.current() == old
    route(bot, raw, fake("reschedule"), "en")
    bot.confirm("confirm move 1")
    assert base.current()[4] == "16:00"
    print("PASS - simulated speech and Qwen, temporary SQLite. No network.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--text", action="store_true")
    args = parser.parse_args()
    try:
        with TemporaryDirectory() as folder, patch.object(database, "DB_PATH", Path(folder)/"demo.db"):
            base.seed()
            if args.test:
                test()
            else:
                run(args.text)
    except (EOFError, KeyboardInterrupt):
        print("Session ended.")
