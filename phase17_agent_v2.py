"""Phase 17.5B.2: contextual replies, microphone warm-up and temporary bookings."""
import argparse
import asyncio
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

import database
from phase16_3 import base, route
from phase17_agent import recognize
from phase17_stt import RATE, SECONDS, transmit, waveform

COST = re.compile(r"\b(price|pricing|costs?|charges?|fees?|estimate|quote|kharcha|kharch|paise|daam|keemat|how much)\b")
NEG = re.compile(r"\b(mat|nahi|nahin|not|no|never|don't|dont|without|cannot|can't|cant)\b")
# Only accept a complete, single time reply with optional neutral filler.
# A question, competing action or negation must not silently become a time.
REPLY = re.compile(
    r"(?:(?:okay|ok|then|instead|try|how about|make it|let's do|please) )*"
    r"(?:(?:a |my |the )?(?:car service|servicing|service|appointment|slot) )?"
    r"(?:for )?(?P<day>" + base.DAY + r")?\s*(?:at )?"
    r"(?P<clock>" + base.TIME + r")"
    r"(?: (?:instead|please|works for me|is fine|theek hai))?"
)


def turn(bot, raw, chat):
    bot.pending = None
    text = re.sub(r"[,;!]", " ", base.normalize(raw))
    text = " ".join(text.split())
    if COST.search(text) and NEG.search(text):
        bot.saved = None
        print("[Python] Negation with cost language. No action permitted.")
        return "Exact charges unavailable. No changes made.", False
    if NEG.search(text):
        bot.saved = None
    elif bot.draft and not bot.draft[2] and "?" not in raw:
        match = REPLY.fullmatch(text)
        if match:
            slot = " ".join(filter(None, match.groups()))
            if base.slot_reply(slot, bot.draft):
                print("[Python] Continuing", bot.draft[0], "with", slot)
                raw = slot
    prior = bot.draft
    message, _, ended = route(bot, raw, chat, "en")
    # A conflicting action must never be offered for confirmation.
    if bot.pending:
        action = bot.pending[0].split()[1]
        cancellation = re.search(r"\b(cancel|cancellation|remove|delete|radd|hata)\b", text)
        movement = re.search(r"\b(move|shift|reschedule|postpone|change)\b", text)
        if (cancellation and action != "cancel") or (movement and action != "move"):
            bot.pending, bot.saved, bot.draft = None, None, prior
            return "Conflicting action. Please repeat one request.", False
    return message, ended


def record(sd):
    import numpy as np
    print("Preparing microphone. Wait for Speak now...", flush=True)
    # Open the device first. Discard 300 ms of startup, keep 200 ms before cue.
    with sd.InputStream(samplerate=RATE, channels=1, dtype="int16") as mic:
        mic.read(3 * RATE // 10)
        lead, lost1 = mic.read(RATE // 5)
        print(f"Speak now for {SECONDS} seconds!", flush=True)
        body, lost2 = mic.read(RATE * SECONDS)
    if lost1 or lost2:
        print("Microphone overflow. Please retry.")
        return None
    return np.concatenate((lead, body))


def run(args, chat):
    if not args.text:
        import sounddevice as sd
        from faster_whisper import WhisperModel
        from phase14_hinglish import SWIFT, decode
        print("Mic:", sd.query_devices(kind="input")["name"])
        model = WhisperModel(SWIFT, device="cpu", compute_type="int8")
    bot = base.Agent()
    print("Temporary demo. #1 tomorrow 11 AM. 3 PM taken. /status, /reset, exit")
    while True:
        line = input("Text: " if args.text else "Enter to record or type a command: ").strip()
        if line.lower() == "exit":
            return
        if line == "/status":
            print("Booking #1:", base.current(), "| draft:", bot.draft)
            continue
        if line == "/reset":
            bot = base.Agent()
            continue
        if args.text:
            raw = line
        elif line:
            print("Use Enter alone to record.")
            continue
        else:
            clip = record(sd)
            if clip is None:
                continue
            received = asyncio.run(transmit(clip))
            if args.compare:
                print("Mic transcript:", decode(model, waveform(clip), "en")[0])
            raw = recognize(clip, received, model, decode)
        if not raw:
            continue
        start = perf_counter()
        message, done = turn(bot, raw, chat)
        print(f"Agent ({perf_counter()-start:.2f}s): {message}")
        if done:
            return
        if bot.pending:
            typed = input(f"Check details. Type '{bot.pending[0]}' or Enter to discard: ")
            if typed.strip().lower() == "exit":
                return
            print(bot.confirm(typed))


def test():
    from types import SimpleNamespace as Obj
    def booking(**kwargs):
        return Obj(message=Obj(tool_calls=[Obj(function=Obj(name="new_booking", arguments={}))]))
    def unexpected(**kwargs):
        raise AssertionError("Unexpected model call")
    bot = base.Agent()
    original = base.current()
    assert "taken" in turn(bot, "Book a service tomorrow at 3 PM.", booking)[0]
    draft = bot.draft
    assert draft and draft[1] and not draft[2]
    msg, _ = turn(bot, "Meri booking cancel mat karna sirph price batao.", unexpected)
    assert "charges" in msg and not bot.pending and bot.draft == draft
    for reply, expected in [("A car service tomorrow at 10AM.", "10:00"),
                            ("Okay, try 2 PM instead.", "14:00"),
                            ("Kal subah das baje", "10:00")]:
        bot.draft = draft
        turn(bot, reply, unexpected)
        assert bot.pending and bot.pending[2] == (draft[1], expected), reply
        bot.confirm("")
        print("PASS preview and discard:", reply)
    for reply in ["10 AM or 2 PM", "Don't book at 10 AM", "Cancel my appointment at 10 AM"]:
        bot.draft = draft
        turn(bot, reply, booking)
        assert not bot.pending
    assert original == base.current()
    print("PASS - simulated model, temporary SQLite. No microphone or LiveKit.")


def evaluate(chat):
    from datetime import date, timedelta
    tomorrow = (date.today()+timedelta(days=1)).isoformat()
    cases = [
        ("Please shift my existing visit to tomorrow at five PM.", None, "move"),
        ("I need a fresh service appointment tomorrow at nine AM.", None, "book"),
        ("Could you tell me the maintenance charges?", None, "price"),
        ("Please take my service appointment off the calendar.", None, "cancel"),
        ("Don't cancel anything, just give me an estimate.", None, "price"),
        ("I already moved my appointment yesterday.", None, "clarification"),
        ("Try 2 PM instead.", ("new_booking",tomorrow,None), "replacement"),
        ("My car needs a service tomorrow at 3 PM.", None, "taken")]
    score = 0
    for text, draft, target in cases:
        bot = base.Agent()
        bot.draft = draft
        answer, _ = turn(bot, text, chat)
        expected = {"move":("confirm move 1",(tomorrow,"17:00")),
                    "book":("confirm book",(tomorrow,"09:00")),
                    "replacement":("confirm book",(tomorrow,"14:00")),
                    "cancel":("confirm cancel 1",None)}
        if target in expected:
            ok = bool(bot.pending and (bot.pending[0],bot.pending[2]) == expected[target])
        else:
            phrase = {"price":"charges unavailable","taken":"Slot taken","clarification":"past change"}[target]
            ok = not bot.pending and phrase in answer
        score += int(ok)
        print("PASS" if ok else "CHECK", target, "|", text, "|", answer)
    print(f"{score}/{len(cases)} text scenarios. No speech or confirmations tested.")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    mode = p.add_mutually_exclusive_group()
    for option in ("--test", "--eval", "--text", "--compare"):
        mode.add_argument(option, action="store_true")
    args = p.parse_args()
    try:
        with TemporaryDirectory() as folder, patch.object(database,"DB_PATH",Path(folder)/"demo.db"):
            base.seed()
            if args.test:
                test()
            else:
                import ollama
                base.SYSTEM += """
A request to get a car serviced is new_booking unless an existing visit is changing.
When the speaker provides a new target time during an active request, choose details
unless they have changed the subject. A question about fees is price.
Never infer cancellation from a negated request. Ask to clarify ambiguous actions."""
                if args.eval:
                    evaluate(ollama.chat)
                else:
                    run(args, ollama.chat)
    except (KeyboardInterrupt, EOFError):
        print("Session ended.")
    except asyncio.TimeoutError:
        print("LiveKit timed out. Check the server terminal.")
