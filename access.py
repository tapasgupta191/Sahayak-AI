"""LiveKit loopback dev server only."""
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from uuid import uuid4
from datetime import timedelta
URL = "ws://127.0.0.1:7880"


def ticket(api, room_name, identity):
    # Public local --dev defaults only. Never use these for a deployed server.
    return (api.AccessToken("devkey", "secret")
            .with_identity(identity)
            .with_ttl(timedelta(minutes=5))
            .with_grants(api.VideoGrants(room_join=True, room=room_name))
            .to_jwt())


ROOM = "sahayak-"+uuid4().hex
IDENTITY = "customer"
ORIGINS = {"http://127.0.0.1:8000", "http://localhost:8000"}


def issue():
    from livekit import api
    return ticket(api, ROOM, IDENTITY)



def token(request: Request):
    # Only the local demo page should use this endpoint. No production login here.
    origin = request.headers.get("origin")
    if origin not in ORIGINS or origin != "http://" + request.headers.get("host", ""):
        raise HTTPException(403, "Open the local demo page and use its button.")
    return JSONResponse({"token": issue(), "room": ROOM, "identity": IDENTITY,
                         "url": URL}, headers={"Cache-Control":"no-store"})


