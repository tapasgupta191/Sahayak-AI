"""17.5C: two audio tracks in a shared local room. Buffered, turn-based demo."""
import argparse
import asyncio
import io
import wave
from contextlib import AsyncExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import numpy as np
import database
from phase17_room import URL, ticket
from phase17_stt import RATE, BLOCK, waveform
from phase17_agent_v2 import base, turn as original_turn, record, recognize
from phase15_piper import load, render


def convert(wav):
    from scipy.signal import resample_poly
    with wave.open(io.BytesIO(wav), "rb") as f:
        if f.getsampwidth() != 2 or f.getnchannels() != 1:
            raise ValueError("Expected mono 16-bit Piper audio.")
        rate = f.getframerate()
        samples = waveform(f.readframes(f.getnframes()))
    if rate != RATE:
        samples = resample_poly(samples, RATE, rate)
    return np.clip(np.rint(samples * 32768), -32768, 32767).astype(np.int16)


def frames(samples):
    flat = np.asarray(samples, dtype=np.int16).reshape(-1)
    flat = np.pad(flat, (0, (-len(flat)) % BLOCK))
    for frame in flat.reshape(-1, BLOCK):
        yield frame.tobytes()


class Link:
    """One sender and the opposite participant's receiver."""
    def __init__(self, sender, receiver, identity):
        self.sender = sender
        self.identity = identity
        self.remote = asyncio.get_running_loop().create_future()
        self.buffer = None

        @receiver.on("track_subscribed")
        def subscribed(track, publication, participant):
            from livekit import rtc
            if (participant.identity == identity and track.kind == rtc.TrackKind.KIND_AUDIO
                    and not self.remote.done()):
                self.remote.set_result(track)

    async def start(self, stack):
        from livekit import rtc
        self.source = rtc.AudioSource(RATE, 1)
        stack.push_async_callback(self.source.aclose)
        self.track = rtc.LocalAudioTrack.create_audio_track(self.identity+"-voice", self.source)
        opts = rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
        await asyncio.wait_for(self.sender.local_participant.publish_track(self.track, opts), 15)
        remote = await asyncio.wait_for(self.remote, 15)
        self.stream = rtc.AudioStream(remote, sample_rate=RATE, num_channels=1)
        stack.push_async_callback(self.stream.aclose)
        self.worker = asyncio.create_task(self.read())
        stack.push_async_callback(self.stop)
        print("Subscribed to", self.identity)

    async def stop(self):
        self.worker.cancel()
        await asyncio.gather(self.worker, return_exceptions=True)

    async def read(self):
        async for event in self.stream:
            if self.buffer is not None:
                self.buffer.extend(bytes(event.frame.data))

    async def send(self, samples):
        from livekit import rtc
        self.buffer = bytearray()
        try:
            for data in frames(samples):
                packet = rtc.AudioFrame(data=data, sample_rate=RATE,
                                        num_channels=1, samples_per_channel=BLOCK)
                await asyncio.wait_for(self.source.capture_frame(packet), 5)
            await asyncio.wait_for(self.source.wait_for_playout(), 8)
            await asyncio.sleep(.45)
            if self.worker.done():
                await self.worker
                raise RuntimeError("Remote audio stream ended.")
            return bytes(self.buffer)
        finally:
            self.buffer = None


import re

# Match whole farewell utterances only. "Before I say goodbye, move my
# appointment" must still reach the agent.
FAREWELL = re.compile(
    r"(?:(?:ok|okay|thanks|thank you|ji|dhanyavaad|alright) )*"
    r"(?:good ?bye|bye|alvida)(?: (?:good ?bye|bye|alvida))*"
    r"(?: (?:thanks|thank you|have a (?:nice|good|great) day|take care|ji))*"
)


def turn(bot, raw, chat):
    clean = " ".join(re.sub(r"[.,!?;:]+", " ", raw.casefold()).split())
    if FAREWELL.fullmatch(clean):
        bot.pending = bot.draft = bot.saved = None
        return "Goodbye. Have a good day!", True

    previous = bot.draft
    reply, ended = original_turn(bot, raw, chat)
    # The old router clears the draft before it checks for multiple times.
    # Restore only the unfinished draft, never an approval or preview.
    if previous and reply == "Give just one target day and time." and not ended:
        bot.draft, bot.pending, bot.saved = previous, None, None
        print("[Python] Kept unfinished request:", previous)
        if previous[1] and not previous[2]:
            reply = "At what time? Include AM or PM."
    return reply, ended


def test_dialogue():
    from types import SimpleNamespace as Obj
    def fake(label):
        def chat(**kwargs):
            return Obj(message=Obj(tool_calls=[Obj(function=Obj(name=label, arguments={}))]))
        return chat
    def unexpected(**kwargs):
        raise AssertionError("Unexpected model call")
    with TemporaryDirectory() as folder, patch.object(database, "DB_PATH", Path(folder)/"test.db"):
        base.seed()
        old = base.current()
        for noisy in ("4PM SOURPM 4PM.", "4 PM or 5 PM", "Tomorrow or today at 4 PM"):
            bot = base.Agent()
            turn(bot, "Move my existing appointment to tomorrow at court.", fake("reschedule"))
            draft = bot.draft
            assert draft and draft[0] == "reschedule" and draft[1] and not draft[2]
            turn(bot, noisy, fake("details"))
            assert bot.draft == draft and not bot.pending and base.current() == old
            answer, _ = turn(bot, "Tomorrow at 4PM.", unexpected)
            assert bot.pending == ("confirm move 1", old, (draft[1], "16:00"))
            assert base.current() == old
            print("Recovered:", answer)
            bot.confirm("")
            assert base.current() == old
        bot = base.Agent()
        _, ended = turn(bot, "Ok, good bye, good bye, have a nice day.", unexpected)
        assert ended
        _, ended = turn(bot, "Before I say goodbye, how much does servicing cost?", fake("price"))
        assert not ended and not bot.pending
        assert not FAREWELL.fullmatch("don't say goodbye")
        assert not FAREWELL.fullmatch("bye cancel my booking")
        print("PASS - repeated and conflicting times, safe retry, farewell and mixed requests.")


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
        for room, who in [(customer,"customer"), (agent,"agent")]:
            await asyncio.wait_for(room.connect(URL, ticket(api, name, who)), 20)
            stack.push_async_callback(room.disconnect)
        await down.start(stack)
        if not args.speaker_test:
            await up.start(stack)

        async def speak(text):
            print("Speaking:", text)
            wav, duration, elapsed = await asyncio.to_thread(render, voice, text, config)
            pcm = await asyncio.to_thread(convert, wav)
            audio = waveform(await down.send(pcm))
            if not len(audio) or np.max(np.abs(audio)) < .001:
                raise RuntimeError("No audible return signal. Check room logs.")
            print(f"Piper {elapsed:.2f}s | sent {duration:.2f}s | customer received {len(audio)/RATE:.2f}s")
            # Play only the audio received by the customer over the network.
            await asyncio.to_thread(sd.play, audio, RATE, blocking=True)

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
            clip = await asyncio.to_thread(record, sd)
            if clip is None:
                continue
            received = await up.send(clip)
            raw = await asyncio.to_thread(recognize, clip, received, model, decode)
            if not raw:
                await speak("Please repeat." if args.lang=="en" else "कृपया दोबारा बोलें।")
                continue
            answer, done = await asyncio.to_thread(turn, bot, raw, ollama.chat)
            print("Agent:", answer)
            await speak(base.script(answer, bot.pending, args.lang))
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
    from types import SimpleNamespace as Obj
    data = io.BytesIO()
    with wave.open(data,"wb") as f:
        f.setparams((1,2,22050,0,"NONE","none"))
        f.writeframes(np.full(22050,1000,dtype=np.int16).tobytes())
    pcm = convert(data.getvalue())
    assert len(pcm)==16000 and abs(int(pcm[8000])-1000)<5
    blocks = list(frames(pcm[:-1]))
    assert len(blocks)==50 and len(blocks[-1])==640 and blocks[-1][-2:]==bytes(2)
    async def simulate():
        class Receiver:
            def on(self, event):
                return lambda fn: fn
        link = Link(None, Receiver(), "agent")
        async def packets():
            for value in [1,2,3]:
                link.buffer = collected if value==2 else None
                yield Obj(frame=Obj(data=bytes([value,0])))
        collected = bytearray()
        link.stream = packets()
        await link.read()
        assert collected == bytes([2,0])
    asyncio.run(simulate())
    print("PASS - local resampling, frame padding and receive window only.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--lang", choices=["en","hi"], default="en")
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--speaker-test", action="store_true")
    args = parser.parse_args()
    try:
        if args.test:
            test()
            test_dialogue()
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
