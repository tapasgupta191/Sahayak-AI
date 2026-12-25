"""Local LiveKit development check. Two participants, no microphone or AI models."""
import asyncio
from datetime import timedelta
from uuid import uuid4

URL = "ws://127.0.0.1:7880"


def ticket(api, room_name, identity):
    # Public local --dev defaults only. Never use these for a deployed server.
    return (api.AccessToken("devkey", "secret")
            .with_identity(identity)
            .with_ttl(timedelta(minutes=5))
            .with_grants(api.VideoGrants(room_join=True, room=room_name))
            .to_jwt())


async def check(make_room, token):
    name = "service-demo-" + uuid4().hex[:8]
    print("Room:", name)
    customer, agent = make_room(), make_room()
    joined = []
    try:
        for room, identity in [(customer,"customer"), (agent,"agent")]:
            await asyncio.wait_for(room.connect(URL, token(name,identity)), 20)
            joined.append(room)
            print("Connected:", identity)

        # The first participant may need a moment to receive the join event.
        for _ in range(100):
            if ("agent" in customer.remote_participants and
                    "customer" in agent.remote_participants):
                print("Customer sees agent. Agent sees customer.")
                break
            await asyncio.sleep(0.1)
        else:
            raise RuntimeError("Joined, but both identities did not appear within 10 seconds.")
    finally:
        for room in reversed(joined):
            await asyncio.wait_for(room.disconnect(), 10)
    print("PASS - both participants saw each other and disconnected.")


async def main():
    try:
        from livekit import api, rtc
    except ImportError as exc:
        raise SystemExit(f"{exc}\nRun python -m pip install livekit livekit-api") from exc
    try:
        await check(rtc.Room, lambda name, who: ticket(api, name, who))
    except Exception as exc:
        raise SystemExit(f"Connection check failed: {type(exc).__name__} {exc}\n"
                         "Keep livekit-server.exe --dev running in a separate terminal on this PC. "
                         "Check that port 7880 is available.") from exc


if __name__ == "__main__":
    asyncio.run(main())
