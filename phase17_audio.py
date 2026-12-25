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


async def receive(stream, stats):
    async for event in stream:
        size, level = measure(event.frame.data)
        stats["samples"] += size
        stats["peak"] = max(stats["peak"], level)


async def main():
    import sounddevice as sd
    from livekit import api, rtc
    from phase17_room import URL, ticket

    name = "audio-demo-" + uuid4().hex[:8]
    customer, agent = rtc.Room(), rtc.Room()
    ready = asyncio.get_running_loop().create_future()
    stats = {"samples": 0, "peak": 0.0}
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
        reader = asyncio.create_task(receive(stream, stats))
        print("Agent subscribed. Mic:", sd.query_devices(kind="input")["name"])
        await asyncio.to_thread(input, "Press Enter when ready to record: ")
        print("Speak now for 5 seconds!", flush=True)
        clip = await asyncio.to_thread(sd.rec, RATE * SECONDS, samplerate=RATE,
                                       channels=1, dtype="int16", blocking=True)
        print("Mic peak: {:.1%}. Sending the clip...".format(measure(clip)[1]))
        for start in range(0, len(clip), BLOCK):
            frame = rtc.AudioFrame(data=clip[start:start+BLOCK].tobytes(),
                                   sample_rate=RATE, num_channels=1, samples_per_channel=BLOCK)
            await asyncio.wait_for(source.capture_frame(frame), 5)
        await asyncio.wait_for(source.wait_for_playout(), 8)
        await asyncio.sleep(1)
        if reader.done():
            await reader
        duration = stats["samples"] / RATE
        print("Agent received {:.2f}s | peak {:.1%}".format(duration, stats["peak"]))
        if duration >= 1 and stats["peak"] > 0.005:
            print("PASS - agent received audio above the demo threshold.")
        else:
            print("CHECK - too little audio or very low level. Compare mic and agent peaks.")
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
        print("PASS - sample counting and peak calculation only.")
    else:
        try:
            asyncio.run(main())
        except asyncio.TimeoutError:
            raise SystemExit("Timeout. Check the server terminal and the last completed step.")
