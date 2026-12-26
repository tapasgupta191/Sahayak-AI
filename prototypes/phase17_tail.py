"""Compare identical utterances with different amounts of actual trailing audio."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import AsyncExitStack
from uuid import uuid4
import numpy as np
from phase17_stt_check import capture, Link, URL, ticket, RATE, PROMPTS


def variants(full, live):
    # Locate the actual Swift input inside the continuous received stream.
    # Reject ambiguous positions instead of guessing where to add the tail.
    if live is None or not len(live):
        raise ValueError("No segment")
    raw, key = full.tobytes(), live.tobytes()
    pos = raw.find(key)
    if pos < 0 or pos % full.itemsize or raw.find(key, pos+1) >= 0:
        raise ValueError("Cannot locate a unique live segment")
    start = pos // full.itemsize
    end = start + len(live)
    for ms in (0, 200, 400):
        stop = end + RATE * ms // 1000
        if stop <= len(full):
            yield ms, full[start:stop]


def report(full, live, selected, model, decode):
    if live is None:
        print("No complete live turn. Repeat.")
        return False
    try:
        clips = list(variants(full, selected))
    except ValueError as exc:
        print(exc)
        return False
    print("Original live:", live[0])
    for ms, clip in clips:
        text, seconds = decode(model, clip, "en")
        print(f"+{ms} ms | {seconds:.2f}s decode | {text}")
    print("Full received:", decode(model, full, "en")[0])
    if len(clips) < 3:
        print("Insufficient trailing audio. Finish speaking earlier.")
        return False
    return True


async def run():
    import sounddevice as sd
    from livekit import api, rtc
    from faster_whisper import WhisperModel
    from phase14_hinglish import SWIFT, decode
    print("Mic:", sd.query_devices(kind="input")["name"])
    model = WhisperModel(SWIFT, device="cpu", compute_type="int8")
    customer, agent = rtc.Room(), rtc.Room()
    link = Link(customer, agent, "customer")
    name = "tail-"+uuid4().hex[:8]
    async with AsyncExitStack() as stack:
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=1))
        for room, who in [(agent,"agent"), (customer,"customer")]:
            await asyncio.wait_for(room.connect(URL, ticket(api,name,who)),20)
            stack.push_async_callback(room.disconnect)
        await link.start(stack)
        for i, idx in enumerate([3,2,1,3,2,1],1):
            print(f"\n{i}/6  {PROMPTS[idx]}")
            while True:
                if (await asyncio.to_thread(input,"Enter for 7 seconds, or exit: ")).strip()=="exit":
                    return
                try:
                    _, full, live, selected = await capture(link, sd, pool, model)
                    if await asyncio.to_thread(report, full, live, selected, model, decode):
                        break
                except ValueError as exc:
                    print(exc)


def test():
    audio = np.arange(RATE*3, dtype=np.float32)
    live = audio[320:16320]
    clips = list(variants(audio, live))
    assert [len(c) for _,c in clips] == [16000,19200,22400]
    for _, clip in clips:
        assert np.array_equal(clip[:len(live)],live)
        assert np.array_equal(clip, audio[320:320+len(clip)])
    assert len(list(variants(audio,audio[-16000:]))) == 1
    for signal in (np.tile(audio,2),audio[:300]):
        try:
            list(variants(signal,live))
        except ValueError:
            continue
        raise AssertionError("Missing or ambiguous segment accepted")
    print("PASS - matching, identical starts, tail lengths and invalid inputs only.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true")
    if parser.parse_args().test:
        test()
    else:
        asyncio.run(run())
