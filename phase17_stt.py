"""Phase 17.5A. Compare Swift on a mic clip and the same clip via LiveKit."""
import asyncio
import sys
from uuid import uuid4

import numpy as np
from phase17_audio_v2 import RATE, BLOCK, SECONDS, measure, compare, receive


def waveform(pcm):
    """LiveKit and the microphone both provide 16 kHz mono signed int16."""
    return np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0


async def transmit(clip):
    from livekit import api, rtc
    from phase17_room import URL, ticket

    name = "audio-demo-" + uuid4().hex[:8]
    customer, agent = rtc.Room(), rtc.Room()
    ready = asyncio.get_running_loop().create_future()
    received = bytearray()
    stream = reader = source = None
    joined = []

    @agent.on("track_subscribed")
    def on_track(track, publication, participant):
        if (participant.identity == "customer" and
                track.kind == rtc.TrackKind.KIND_AUDIO and not ready.done()):
            ready.set_result(track)

    try:
        for room, who in [(agent, "agent"), (customer, "customer")]:
            await asyncio.wait_for(room.connect(URL, ticket(api, name, who)), 20)
            joined.append(room)
            print("Connected:", who)
        source = rtc.AudioSource(RATE, 1)
        local = rtc.LocalAudioTrack.create_audio_track("customer-mic", source)
        options = rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
        await asyncio.wait_for(customer.local_participant.publish_track(local, options), 15)
        print("Customer published microphone track.")
        remote = await asyncio.wait_for(ready, 15)
        stream = rtc.AudioStream(remote, sample_rate=RATE, num_channels=1)
        reader = asyncio.create_task(receive(stream, received))
        print("Mic peak: {:.1%}. Sending the clip...".format(measure(clip)[1]))
        for start in range(0, len(clip), BLOCK):
            frame = rtc.AudioFrame(data=clip[start:start+BLOCK].tobytes(),
                                   sample_rate=RATE, num_channels=1, samples_per_channel=BLOCK)
            await asyncio.wait_for(source.capture_frame(frame), 5)
        await asyncio.wait_for(source.wait_for_playout(), 8)
        await asyncio.sleep(0.45)
        if reader.done():
            await reader
        return bytes(received)
    finally:
        if reader:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
        if stream:
            await stream.aclose()
        for room in reversed(joined):
            await room.disconnect()
        if source:
            await source.aclose()


def report(clip, received, model, decode):
    print(f"Mic {len(clip)/RATE:.2f}s | Received {len(received)/(2*RATE):.2f}s including padding")
    passed, detail = compare(clip, received)
    print("PASS" if passed else "CHECK", "-", detail)
    for label, data in [("Mic", clip), ("LiveKit", received)]:
        if not len(data) or measure(data)[1] <= .005:
            print(label, "No usable signal")
            continue
        text, seconds = decode(model, waveform(data), "en")
        print(f"{label} transcript ({seconds:.2f}s): {text}")


def main():
    import sounddevice as sd
    from faster_whisper import WhisperModel
    from phase14_hinglish import SWIFT, decode

    print("Loading Swift on CPU...")
    model = WhisperModel(SWIFT, device="cpu", compute_type="int8")
    print("Mic:", sd.query_devices(kind="input")["name"])
    while input("Enter to record, or type exit: ").strip().lower() != "exit":
        print(f"Speak now for {SECONDS} seconds!", flush=True)
        clip = sd.rec(RATE * SECONDS, samplerate=RATE, channels=1, dtype="int16", blocking=True)
        received = asyncio.run(transmit(clip))
        report(clip, received, model, decode)


def test():
    # Different inputs make accidental reuse of the mic clip detectable.
    x = np.zeros((RATE*SECONDS, 1), dtype=np.int16)
    x[1000] = 16384
    y = np.pad(x.flatten(), (BLOCK, BLOCK)) // 2
    seen = []
    def fake_decode(model, audio, language):
        assert audio.ndim == 1 and audio.dtype == np.float32 and language == "en"
        seen.append((len(audio), float(audio.max())))
        return "[mock]", 0
    report(x, y.tobytes(), None, fake_decode)
    assert seen == [(len(x), .5), (len(y), .25)]
    print("PASS - separate inputs and sample conversion only. No network or speech model.")


if __name__ == "__main__":
    if "--test" in sys.argv:
        test()
    else:
        try:
            main()
        except asyncio.TimeoutError:
            raise SystemExit("LiveKit timeout. Check the server and last completed step.")
