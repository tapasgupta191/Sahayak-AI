"""Phase 17.4: send a short microphone clip through a local LiveKit room."""
import asyncio
from uuid import uuid4

RATE = 16000
BLOCK = 320  # 20 ms of mono audio
SECONDS = 5


def measure(pcm):
    import numpy as np
    values = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    return len(values), float(np.max(np.abs(values))) / 32768


def compare(clip, received):
    """Compare volume patterns in 20 ms blocks, allowing for transport delay."""
    import numpy as np

    def envelope(pcm):
        x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
        blocks = x[:len(x) // BLOCK * BLOCK].reshape(-1, BLOCK)
        return np.sqrt(np.mean(blocks ** 2, axis=1))

    x, y = envelope(clip), envelope(received)
    if not (SECONDS - 0.5 <= len(y) / 50 <= SECONDS + 2):
        return False, "Unexpected receive duration"
    if measure(clip)[1] <= .005 or measure(received)[1] <= .005:
        return False, "Signal too quiet"
    best = 0.0
    for lag in range(-25, min(101, len(y) - len(x) + 26)):
        start, stop = max(0, -lag), min(len(x), len(y) - lag)
        if stop - start < .9 * len(x):
            continue
        u, v = x[start:stop], y[start+lag:stop+lag]
        if u.std() > 0 and v.std() > 0:
            best = max(best, float(np.corrcoef(u, v)[0, 1]))
    return best >= .65, f"Volume pattern correlation {best:.2f} (demo threshold 0.65)"


async def receive(stream, received):
    async for event in stream:
        received.extend(bytes(event.frame.data))


async def main():
    import sounddevice as sd
    from livekit import api, rtc
    from phase17_room import URL, ticket

    print("Mic:", sd.query_devices(kind="input")["name"])
    await asyncio.to_thread(input, "Press Enter when ready to record: ")
    print("Speak now for 5 seconds!", flush=True)
    clip = await asyncio.to_thread(sd.rec, RATE * SECONDS, samplerate=RATE,
                                   channels=1, dtype="int16", blocking=True)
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
        print(f"Mic clip: {len(clip)/RATE:.2f}s | Receiver stream including padding: {len(received)/(2*RATE):.2f}s")
        passed, detail = compare(clip, received)
        print("PASS" if passed else "CHECK", "-", detail)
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


if __name__ == "__main__":
    import sys
    if "--test" in sys.argv:
        from array import array
        assert measure(array("h", [0] * BLOCK)) == (320, 0)
        assert measure(array("h", [-16384, 10])) == (2, 0.5)
        assert measure(array("h", [-32768])) == (1, 1)
        import numpy as np
        # Synthetic numeric fixtures only. No microphone, playback or server.
        rng = np.random.default_rng(17)
        x = np.repeat(rng.integers(0, 5000, SECONDS * 50, dtype=np.int16), BLOCK)
        assert compare(x, np.pad(x // 2, (3200, 6400)))[0]
        assert not compare(x, x[::-1].copy())[0]
        assert not compare(x, np.zeros_like(x))[0]
        assert not compare(x, np.pad(x, (165 * RATE, 0)))[0]
        assert not compare(x, x[:RATE])[0]
        print("PASS - offline checks for levels, delay, mismatch, silence and duration.")
    else:
        try:
            asyncio.run(main())
        except asyncio.TimeoutError:
            raise SystemExit("Timeout. Check the server terminal and the last completed step.")
