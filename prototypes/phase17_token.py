"""Phase 17.6B. Single-laptop exercise with LiveKit development credentials."""
import sys
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from phase17_room import URL, ticket

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1","localhost"])
ROOM = "car-service-demo"
IDENTITY = "customer"
ORIGINS = {"http://127.0.0.1:8000", "http://localhost:8000"}


@app.get("/")
def home():
    return HTMLResponse(PAGE, headers={"Cache-Control":"no-store", "X-Frame-Options":"DENY"})


def issue():
    from livekit import api
    return ticket(api, ROOM, IDENTITY)


@app.post("/token")
def token(request: Request):
    # Only the local demo page should use this endpoint. No production login here.
    origin = request.headers.get("origin")
    if origin not in ORIGINS or origin != "http://" + request.headers.get("host", ""):
        raise HTTPException(403, "Open the local demo page and use its button.")
    return JSONResponse({"token": issue(), "room": ROOM, "identity": IDENTITY,
                         "url": URL}, headers={"Cache-Control":"no-store"})


PAGE = """<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Car service · Room access</title>
<style>
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;
background:#f0f5f4;color:#152e31;font:16px/1.5 system-ui;padding:18px}
main{width:min(100%,480px);padding:clamp(22px,5vw,38px);background:white;border-radius:22px;
box-shadow:0 14px 46px #2343;border:1px solid #dae6e4}
small{font-weight:700;letter-spacing:.1em;color:#087367}h1{font-size:30px;letter-spacing:-1px;margin:12px 0}
p,dt{color:#52686b}button{width:100%;color:white;background:#05685e;padding:14px;border:0;
border-radius:10px;font:inherit;font-weight:650;cursor:pointer}button:hover{background:#03564e}
dl{display:grid;grid-template-columns:1fr auto;gap:10px;margin:22px 0}dd{margin:0;font-weight:600}
output{display:block;background:#edf5f4;border-radius:10px;padding:14px;margin:16px 0}
</style>
<main><small>CAR SERVICE / LOCAL DEMO</small><h1>Check room access</h1>
<p>Request a five-minute pass from Python. This check leaves your microphone off.</p>
<button id="request">Request access token</button>
<output id="status" aria-live="polite">Ready to test</output>
<dl><dt>Room</dt><dd id="room">—</dd><dt>Participant</dt><dd id="who">—</dd>
<dt>Call</dt><dd>Disconnected</dd></dl>
</main>
<script>
const el = id => document.getElementById(id);
el('request').onclick = async () => {
  el('request').disabled = true;
  el('status').textContent = 'Requesting access…';
  el('room').textContent = el('who').textContent = '—';
  try {
    const response = await fetch('/token', {method:'POST', cache:'no-store'});
    if (!response.ok) throw Error('HTTP ' + response.status);
    const data = await response.json();
    if (!data.token) throw Error('Missing token');
    el('room').textContent = data.room;
    el('who').textContent = data.identity;
    el('status').textContent = 'Token received. No call started.';
  } catch (err) {
    el('status').textContent = err.message + ' — check the Python terminal.';
  } finally { el('request').disabled = false; }
};
</script></html>"""


def test():
    from fastapi.testclient import TestClient
    origin = "http://127.0.0.1:8000"
    with TestClient(app, base_url=origin) as client:
        assert client.get("/").status_code == 200
        assert client.get("/token").status_code == 405
        assert client.post("/token", headers={"Origin":"https://example.org"}).status_code == 403
        response = client.post("/token", headers={"Origin":origin})
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        result = response.json()
        assert result["room"] == ROOM and result["identity"] == IDENTITY
        assert len(result["token"].split(".")) == 3
    print("PASS - local HTTP routes and token format. No LiveKit connection attempted.")


if __name__ == "__main__":
    if "--test" in sys.argv:
        test()
    else:
        import uvicorn
        uvicorn.run(app, host="127.0.0.1", port=8000)
