"""Speech-only comparison. No booking logic, database writes, or audio files."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import AsyncExitStack
from queue import Queue
from uuid import uuid4
import numpy as np
from phase17_stream import Link, URL, ticket, RATE, BLOCK, detect, waveform

PROMPTS = [
    "How much does car servicing cost?",
    "Move my appointment to tomorrow at four PM.",
    "Meri booking cancel mat karna, sirf price batao.",
    "Mujhe kal subah das baje gaadi ki servicing karwani hai.",
]


class Tap(Queue):
    """Save a copy before the existing endpoint detector selects a segment."""
    def __init__(self):
        super().__init__()
        self.remote = bytearray()

    def put(self, item, *args, **kwargs):
        if item is not None:
            self.remote.extend(item[0])
        super().put(item, *args, **kwargs)


class TracePool:
    """Retain the actual audio sent for the last speculative decode."""
    def __init__(self, pool):
        self.pool = pool
        self.last = None

    def submit(self, fn, model, audio, language):
        self.last = audio
        return self.pool.submit(fn, model, audio, language)


async def capture(link, sd, pool, model):
    q = Tap()
    trace = TracePool(pool)
    mic_bytes = bytearray()
    worker = None
    try:
        with sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=BLOCK) as mic:
            link.inbox = q
            worker = asyncio.create_task(asyncio.to_thread(detect, q, trace, model))
            print("Speak now. One sentence only. Keep quiet afterwards.", flush=True)
            # Keep capturing for the control even if the live detector ends early.
            for _ in range(7 * RATE // BLOCK):
                block, lost = await asyncio.to_thread(mic.read, BLOCK)
                if lost:
                    raise ValueError("Mic overflow. Repeat this sample.")
                data = bytes(block)
                mic_bytes.extend(data)
                await link.push(data)
        print("Recording ended. Comparing...")
        await asyncio.wait_for(link.source.wait_for_playout(), 6)
        await asyncio.sleep(.45)
    finally:
        link.inbox = None
        q.put(None)
        if worker is not None:
            await asyncio.gather(worker, return_exceptions=True)
    return waveform(mic_bytes), waveform(q.remote), worker.result(), trace.last


def report(mic, remote, live, selected, model, baseline, decode):
    for label, audio in [("A Mic", mic), ("B LiveKit full", remote)]:
        peak = float(np.max(np.abs(audio))) if len(audio) else 0
        text = decode(model, audio, "en")[0] if peak else "[no signal]"
        print(f"{label} ({len(audio)/RATE:.2f}s, peak {peak:.1%}): {text}")
    if live and selected is not None:
        print(f"C Live endpoint ({len(selected)/RATE:.2f}s): {live[0]}")
        parts, _ = model.transcribe(selected, task="transcribe", language="en",
            beam_size=5, temperature=0.0, vad_filter=False, condition_on_previous_text=False)
        print("D Same segment, inner VAD off:", " ".join(s.text.strip() for s in parts) or "[empty]")
    else:
        print("C No completed live turn. D skipped.")
    if baseline is not None:
        print("E Whisper base, same mic:", decode(baseline, mic, "en")[0])


async def main(args):
    import sounddevice as sd
    from livekit import api, rtc
    from faster_whisper import WhisperModel
    from phase14_hinglish import SWIFT, decode
    print("Microphone:", sd.query_devices(kind="input")["name"])
    model = WhisperModel(SWIFT, device="cpu", compute_type="int8")
    baseline = WhisperModel("base", device="cpu", compute_type="int8") if args.base else None
    name = "listen-"+uuid4().hex[:8]
    customer, agent = rtc.Room(), rtc.Room()
    link = Link(customer, agent, "customer")
    async with AsyncExitStack() as stack:
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=1))
        for room, who in [(agent,"agent"), (customer,"customer")]:
            await asyncio.wait_for(room.connect(URL, ticket(api, name, who)), 20)
            stack.push_async_callback(room.disconnect)
        await link.start(stack)
        for i, ref in enumerate(PROMPTS, 1):
            while True:
                print(f"\n{i}. {ref}")
                if (await asyncio.to_thread(input,"Enter to start a 7s test, or exit: ")).strip()=="exit":
                    return
                try:
                    sample = await capture(link, sd, pool, model)
                except ValueError as exc:
                    print(exc)
                    continue
                await asyncio.to_thread(report, *sample, model, baseline if i<=2 else None, decode)
                if args.play:
                    for label, audio in zip(("mic","received"),sample[:2]):
                        if len(audio):
                            print("Playing", label)
                            await asyncio.to_thread(sd.play, audio, RATE, blocking=True)
                break


def test():
    from types import SimpleNamespace as Obj
    q = Tap()
    q.put((bytes([0,64]), 1.0))
    q.put(None)
    assert waveform(q.remote)[0] == .5 and q.get()[1] == 1 and q.get() is None
    seen = []
    def fake(model, audio, language):
        seen.append(len(audio))
        return "[simulated]", .01
    with ThreadPoolExecutor(max_workers=1) as pool:
        trace = TracePool(pool)
        trace.submit(fake, None, np.zeros(8000), "en").result()
        def transcribe(audio, **kwargs):
            assert audio is trace.last and kwargs["vad_filter"] is False
            return [Obj(text="[simulated]")], None
        report(np.ones(16000), np.ones(20000), ("[simulated]",), trace.last,
               Obj(transcribe=transcribe), True, fake)
    assert seen == [8000,16000,20000,16000]
    print("PASS - simulated routing only.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for flag in ("--base", "--play", "--test"):
        parser.add_argument(flag, action="store_true")
    args = parser.parse_args()
    if args.test:
        test()
    else:
        asyncio.run(main(args))
