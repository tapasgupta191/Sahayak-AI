"""Adaptive endpointing lab. Keep phase16.py and its dependencies alongside this file."""
import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor, Future
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

import numpy as np
import database
import phase16 as base
from phase15_piper import render

# Each frame is 20 ms. Only whole social utterances bypass the booking agent.
def social(raw):
    t = " ".join(re.findall(r"[a-z]+", raw.lower()))
    if re.fullmatch(r"(?:(?:thank you|thanks|dhanyavaad) )?(?:bye|bye bye|good ?bye|exit|quit|stop listening|end the call|please end this call|alvida)", t):
        return "bye"
    if re.fullmatch(r"(?:ji |okay |ok |haan )?(?:thanks|thank you|dhanyava+d|dhanyawa+d|shukriya)(?: ji| so much| very much)?", t):
        return "thanks"
    if t in ("namaste", "namaskar", "hello", "hello ji", "hey", "hi"):
        return "hello"
    return None


def unfinished(raw):
    # A heuristic, not a trained turn detector. Use the unmodified transcript.
    t = " ".join(raw.lower().split()).strip(" ,.!?…")
    if social(t):
        return False
    return (not t or t == "[no speech]" or
            bool(re.search(r"\b(?:to|for|at|on|from|and|but|my|is|until|um+|uh+|actually|let me think|one moment|ke liye|mera naam|mujhe|aur|lekin|ek minute|subah|shaam)$", t))
            or bool(re.search(r"\b(?:at|to) (?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)$",t)))


def segment(frames, submit, quick=30, long=160):
    """Keep reading frames while a worker transcribes a tentative turn."""
    pre, recent = deque(maxlen=15), deque(maxlen=5)
    data = []
    job = None
    result = None
    silence = voiced = version = 0
    for frame, speech, stamp in frames:
        if not data:
            pre.append(frame)
            recent.append(speech)
            if sum(recent) < 3:
                continue
            data = list(pre)
            voiced = sum(recent)
        else:
            data.append(frame)
            voiced += int(speech)
        if speech:
            version += 1
            last_voice = stamp
            silence = 0
            result = None
        else:
            silence += 1
        if len(data) >= 1250:
            raise ValueError("25-second limit. Please repeat a shorter request.")
        if silence >= quick and voiced < 8:
            data.clear()
            recent.clear()
            pre.clear()
            voiced = silence = 0
            continue
        if job is not None and job.done():
            decoded = job.result()
            job = None
            if submitted == version:
                result = decoded
                wait = long if unfinished(decoded[0]) else quick
                print(f"[Pause] {wait*20} ms target | {decoded[0]}")
            else:
                print("[Pause] Speech resumed. Ignored earlier transcript.")
        if silence >= quick and result is None and job is None:
            submitted = version
            job = submit(b"".join(data))
        if result is not None and silence >= wait:
            return result[0], last_voice, silence*0.02, result[1]
    return None


def listen(args, model, pool):
    import sounddevice as sd
    import webrtcvad
    from phase14_hinglish import decode
    vad = webrtcvad.Vad(2)

    def transcribe(pcm):
        audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)/32768.0
        return decode(model, audio, "en")

    with sd.RawInputStream(device=args.device, samplerate=16000, channels=1,
                           dtype="int16", blocksize=320) as mic:
        print("Listening... Ctrl+C to stop", flush=True)
        def frames():
            for _ in range(3000):
                block, overflow = mic.read(320)
                if overflow:
                    raise ValueError("Input overflow. Discarded this turn. Please repeat.")
                data = bytes(block)
                yield data, vad.is_speech(data, 16000), perf_counter()
        return segment(frames(), lambda pcm: pool.submit(transcribe, pcm),
                       (args.quick+19)//20, (args.long+19)//20)


RESPONSES = {
    "hello": ("Hello! How can I help with your car service?", "नमस्ते। मैं आपकी क्या मदद कर सकती हूँ?"),
    "thanks": ("You're welcome!", "आपका स्वागत है।"),
    "bye": ("Goodbye. Have a good day!", "धन्यवाद। आपका दिन शुभ हो।"),
    "time": ("Please repeat the time, including A M or P M.", "कृपया समय दोबारा बताइए। सुबह या शाम भी बताइए।"),
    "more": ("Please finish your request.", "कृपया अपनी बात पूरी कीजिए।"),
    "unclear": ("Could you say that again?", "कृपया फिर से बोलिए।"),
}


def route(bot, raw, chat, lang):
    bot.pending = None
    kind = social(raw)
    if not kind and unfinished(raw):
        kind = "more"
    if not kind:
        before = bot.draft
        answer = bot.hear(raw, chat)
        # A garbled answer must not wipe out the day or the active workflow.
        if before and answer.startswith("Please describe"):
            bot.draft = before
            bot.saved = None
            kind = "time" if before[1] and not before[2] else "unclear"
        else:
            return answer, base.script(answer,bot.pending,lang), False
    en, hi = RESPONSES[kind]
    return en, hi if lang=="hi" else en, kind=="bye"


def say(voice, text, lang, start=None):
    import winsound
    from piper_tts import SynthesisConfig
    audio, duration, elapsed = render(voice,text,SynthesisConfig(
        length_scale=base.SCALE[lang],sentence_silence=0.15))
    print(f"Piper {elapsed:.2f}s | response length {duration:.2f}s")
    if start is not None:
        print(f"Last voiced frame to playback request: {perf_counter()-start:.2f}s")
    winsound.PlaySound(audio,winsound.SND_MEMORY)


def run(args):
    import ollama
    if not args.text:
        import sounddevice as sd
        from phase14_hinglish import SWIFT
        from faster_whisper import WhisperModel
        print("Mic:",sd.query_devices(args.device,"input")["name"])
        model = WhisperModel(SWIFT,device="cpu",compute_type="int8")
    voice = base.load(args.lang)
    ollama.chat(model=base.MODEL,messages=[],keep_alive="15m")
    bot = base.Agent()
    print("Temporary demo: only booking #1 can be moved or cancelled. Confirm by typing.")
    say(voice, RESPONSES["hello"][args.lang=="hi"],args.lang)
    with ThreadPoolExecutor(max_workers=1) as pool:
        while True:
            try:
                if args.text:
                    raw, start = input("You: ").strip(), None
                else:
                    item = listen(args,model,pool)
                    if item is None:
                        print("Listening window expired.")
                        return
                    raw,start,gap,stt = item
                    print(f"Swift {stt:.2f}s | observed quiet {gap:.2f}s (overlap) | {raw}")
                if not raw or raw=="[no speech]":
                    continue
                t = perf_counter()
                message, speech, finished = route(bot,raw,ollama.chat,args.lang)
                print(f"Agent {perf_counter()-t:.2f}s | {message}")
                say(voice,speech,args.lang,start)
                if finished:
                    return
                if bot.pending:
                    typed=input(f"Type '{bot.pending[0]}' to accept, Enter to discard, exit to stop: ")
                    if typed.strip().lower()=="exit":
                        return
                    result=bot.confirm(typed)
                    print(result)
                    say(voice,base.script(result,None,args.lang),args.lang)
            except (ValueError,sqlite3.Error,ollama.ResponseError,ConnectionError) as error:
                bot.pending=None
                print("Turn stopped:",error)


def test():
    from types import SimpleNamespace as Obj
    def fake(label):
        return lambda **kw: Obj(message=Obj(tool_calls=[Obj(function=Obj(name=label,arguments={}))]))
    def ready(text):
        future=Future()
        future.set_result((text,0.1))
        return future
    def frames(flags):
        for i, speech in enumerate(flags):
            yield b'x',speech,i/50
    assert segment(frames([0]*200),None) is None
    assert segment(frames([1]*20+[0]*200),lambda _:ready("Four PM."))[2]<0.7
    assert segment(frames([1]*20+[0]*200),lambda _:ready("I want to move it to..."))[2]==3.2
    for delayed in (False,True):
        pending=Future()
        snapshots=[]
        def submit(data):
            snapshots.append(len(data))
            if len(snapshots)==1:
                return pending if delayed else ready("Move it to...")
            return ready("Move it to tomorrow at 4 PM.")
        def stream():
            for frame in frames([1]*20+[0]*100+[1]*25+[0]*200):
                if delayed and frame[2]>=2.5 and not pending.done():
                    pending.set_result(("Stale result",0.1))
                yield frame
        assert segment(stream(),submit)[0]=="Move it to tomorrow at 4 PM."
        assert len(snapshots)==2 and snapshots[1]>snapshots[0]
    bot=base.Agent()
    route(bot,"Move my appointment to tomorrow",fake("reschedule"),"en")
    prior=bot.draft
    route(bot,"Take time for pain.",fake("clarify"),"en")
    assert prior and bot.draft==prior
    route(bot,"4 PM",None,"en")
    assert bot.pending[0]=="confirm move 1"
    bot.confirm("")
    assert route(bot,"Ji dhanyavaad.",None,"hi")[1]=="आपका स्वागत है।"
    assert social("Thanks, cancel my appointment") is None
    assert route(bot,"Goodbye",None,"en")[2]
    print("PASS - simulated pauses, resumed speech, clarification, thanks and exit")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--lang",choices=["en","hi"],default="en")
    parser.add_argument("--device",type=int)
    parser.add_argument("--quick",type=int,default=600)
    parser.add_argument("--long",type=int,default=3200)
    parser.add_argument("--text",action="store_true")
    parser.add_argument("--test",action="store_true")
    args=parser.parse_args()
    if not 300<=args.quick<args.long<=6000:
        parser.error("Use 300 <= quick < long <= 6000 milliseconds.")
    try:
        with TemporaryDirectory() as folder, patch.object(database,"DB_PATH",Path(folder)/"demo.db"):
            base.seed()
            if args.test:
                test()
            else:
                run(args)
    except (KeyboardInterrupt,EOFError):
        print("Session ended.")
