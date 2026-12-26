"""17.5D: live mic uplink, adaptive turns, buffered Piper synthesis and live downlink."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import AsyncExitStack
from pathlib import Path
from queue import Queue, Empty
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
import re
import numpy as np
import database
from phase16_3 import segment
from phase17_voice_v2 import (Link as OriginalLink, FAREWELL, turn, frames, waveform,
    base, RATE, BLOCK, URL, ticket, uuid4, render, load, convert, test_dialogue)


def farewell(text):
    # Allow a single polite address only in an otherwise complete farewell.
    clean = " ".join(re.sub(r"[.,!?;:]", " ", text.casefold()).split())
    clean = re.sub(r"\b(good ?bye|bye|alvida) (friend|buddy|bro|sir|ma'am|bhai|dost)\b", r"\1", clean)
    return bool(FAREWELL.fullmatch(clean))


class Link(OriginalLink):
    inbox = None

    async def read(self):
        async for event in self.stream:
            if self.inbox is not None:
                self.inbox.put((bytes(event.frame.data), perf_counter()))

    async def push(self, data):
        from livekit import rtc
        packet = rtc.AudioFrame(data=data, sample_rate=RATE, num_channels=1, samples_per_channel=BLOCK)
        await asyncio.wait_for(self.source.capture_frame(packet), 3)


def packets(q):
    # LiveKit may deliver 10 ms packets. The VAD expects exactly 20 ms.
    buf = bytearray()
    while True:
        try:
            item = q.get(timeout=3)
        except Empty:
            raise RuntimeError("No audio received for three seconds. Check the LiveKit tracks.")
        if item is None:
            return
        part, stamp = item
        buf.extend(part)
        while len(buf) >= BLOCK*2:
            yield bytes(buf[:BLOCK*2]), stamp
            del buf[:BLOCK*2]


def detect(q, pool, model):
    import webrtcvad
    from phase14_hinglish import decode
    vad = webrtcvad.Vad(2)
    def incoming():
        for i, (data, stamp) in enumerate(packets(q)):
            if i >= 2250:
                return
            yield data, vad.is_speech(data, RATE), stamp
    return segment(incoming(), lambda pcm: pool.submit(decode, model, waveform(pcm), "en"))


async def listen(up, sd, pool, model):
    q = Queue()
    detector = asyncio.create_task(asyncio.to_thread(detect, q, pool, model))
    try:
        with sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=BLOCK) as mic:
            up.inbox = q
            print("Speak now. Pause when finished.", flush=True)
            while not detector.done():
                data, lost = await asyncio.to_thread(mic.read, BLOCK)
                if lost:
                    raise ValueError("Microphone overflow. Please repeat.")
                await up.push(bytes(data))
        return await detector
    finally:
        up.inbox = None
        q.put(None)
        await asyncio.gather(detector, return_exceptions=True)


def play(q, sd, last_voice):
    first = None
    with sd.RawOutputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=BLOCK) as out:
        for block, _ in packets(q):
            if first is None and np.max(np.abs(waveform(block))) > .005:
                first = perf_counter()
                if last_voice is not None:
                    print(f"Agent's last received speech to first nonquiet speaker write: {first-last_voice:.2f}s")
            out.write(block)
    if first is None:
        raise RuntimeError("No speech detected on return track.")


async def play_remote(down, pcm, sd, last_voice):
    q = Queue()
    down.inbox = q
    player = asyncio.create_task(asyncio.to_thread(play, q, sd, last_voice))
    try:
        for data in frames(pcm):
            if player.done():
                await player
            await down.push(data)
        await asyncio.wait_for(down.source.wait_for_playout(), 8)
        await asyncio.sleep(.35)  # tail allowance, playback has already begun
    finally:
        down.inbox = None
        q.put(None)
        await player


async def demo(args):
    import sounddevice as sd
    from piper_tts import SynthesisConfig
    from livekit import api, rtc
    if not args.speaker_test:
        import ollama
        from faster_whisper import WhisperModel
        from phase14_hinglish import SWIFT, decode
        model = WhisperModel(SWIFT, device="cpu", compute_type="int8")
        base.SYSTEM += """
A request to get a car serviced is new_booking unless an existing visit is changing.
When the speaker provides a new target time during an active request, choose details
unless they have changed the subject. A question about fees is price.
Never infer cancellation from a negated request. Ask to clarify ambiguous actions."""
    voice = load(args.lang)
    config = SynthesisConfig(length_scale=1.0 if args.lang == "en" else .90,
                             sentence_silence=.15)
    print("Speakers:", sd.query_devices(kind="output")["name"])
    name = "two-way-"+uuid4().hex[:8]
    print("Room:", name)
    customer, agent = rtc.Room(), rtc.Room()
    down = Link(agent, customer, "agent")
    up = Link(customer, agent, "customer")
    async with AsyncExitStack() as stack:
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=1))
        for room, who in [(customer,"customer"), (agent,"agent")]:
            await asyncio.wait_for(room.connect(URL, ticket(api, name, who)), 20)
            stack.push_async_callback(room.disconnect)
        await down.start(stack)
        if not args.speaker_test:
            await up.start(stack)

        async def speak(text, last_voice=None):
            print("Speaking:", text)
            wav, duration, elapsed = await asyncio.to_thread(render, voice, text, config)
            pcm = await asyncio.to_thread(convert, wav)
            print(f"Piper {elapsed:.2f}s | reply length {duration:.2f}s")
            await play_remote(down, pcm, sd, last_voice)

        await speak("Welcome. How can I help with your car service?" if args.lang=="en"
                    else "नमस्ते। गाड़ी की सर्विस में मैं आपकी क्या मदद कर सकती हूँ?")
        if args.speaker_test:
            return
        bot = base.Agent()
        print("Temporary demo. #1 tomorrow 11 AM. 3 PM taken. /status, /reset, exit")
        while True:
            line = (await asyncio.to_thread(input, "Enter to record or type a command: ")).strip().lower()
            if line == "exit":
                return
            if line == "/status":
                print("#1:", base.current(), "Draft:", bot.draft)
                continue
            if line == "/reset":
                bot = base.Agent()
                continue
            if line:
                print("Press Enter alone to record.")
                continue
            try:
                result = await listen(up, sd, pool, model)
            except ValueError as exc:
                print(exc)
                continue
            if not result or result[0] in ("", "[no speech]"):
                print("No speech. Try again.")
                continue
            raw, last, quiet, stt = result
            print(f"Swift {stt:.2f}s | quiet {quiet:.2f}s (overlap) | {raw}")
            start = perf_counter()
            if farewell(raw):
                answer, done = "Goodbye. Have a good day!", True
            else:
                answer, done = await asyncio.to_thread(turn, bot, raw, ollama.chat)
            print(f"Agent {perf_counter()-start:.2f}s | {answer}")
            await speak(base.script(answer, bot.pending, args.lang), last)
            if done:
                return
            if bot.pending:
                typed = await asyncio.to_thread(input, f"Check preview. Type '{bot.pending[0]}' or Enter to discard: ")
                if typed.strip().lower()=="exit":
                    return
                result = bot.confirm(typed)
                print(result)
                await speak(base.script(result, None, args.lang))


def test():
    test_dialogue()
    assert farewell("Ok, goodbye friend, have a nice day.")
    assert not farewell("Goodbye friend, cancel my appointment.")
    assert not farewell("Do not say goodbye.")
    q = Queue()
    for n in [100,220,960]:
        q.put((bytes(n), 1.0))
    q.put(None)
    assert [len(data) for data, _ in packets(q)] == [640,640]
    print("PASS - offline dialogue, farewells and frame assembly. No live devices.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--lang", choices=["en","hi"], default="en")
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--speaker-test", action="store_true")
    args = parser.parse_args()
    try:
        if args.test:
            test()

        elif args.speaker_test:
            asyncio.run(demo(args))
        else:
            with TemporaryDirectory() as folder, patch.object(database,"DB_PATH",Path(folder)/"demo.db"):
                base.seed()
                asyncio.run(demo(args))
    except asyncio.TimeoutError:
        raise SystemExit("LiveKit timeout. Check server and last completed step.")
    except (KeyboardInterrupt,EOFError):
        print("Session ended.")
