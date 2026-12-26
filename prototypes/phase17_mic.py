"""17.6D: Local browser microphone to Python. No recording or transcription."""
import sys
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
import phase17_token as access

import asyncio
from array import array
from contextlib import asynccontextmanager


def peak(data):
    return max(map(abs, array("h", bytes(data))), default=0) / 32768


async def monitor(stream):
    count = 0
    high = 0
    try:
        async for event in stream:
            frame = event.frame
            high = max(high, peak(frame.data))
            count += frame.samples_per_channel
            if count >= 16000:
                bar = "#" * min(30, round(high * 100))
                print(f"Customer audio | peak {high:6.1%} | {bar}", flush=True)
                high = count = 0
    finally:
        await stream.aclose()
        print("Audio stream ended.")


@asynccontextmanager
async def lifespan(app):
    if app.state.testing:
        yield
        return
    from livekit import api, rtc
    room = rtc.Room()
    readers = {}

    def done(task):
        if not task.cancelled() and task.exception():
            print("Audio reader failed:", task.exception())

    @room.on("track_subscribed")
    def start(track, pub, participant):
        if participant.identity != access.IDENTITY or track.kind != rtc.TrackKind.KIND_AUDIO:
            return
        if pub.sid in readers:
            readers[pub.sid].cancel()
        print("Subscribed to customer microphone. Speak now.", flush=True)
        stream = rtc.AudioStream(track, sample_rate=16000, num_channels=1)
        task = asyncio.create_task(monitor(stream))
        readers[pub.sid] = task
        task.add_done_callback(done)

    @room.on("track_unsubscribed")
    def stop(track, pub, participant):
        task = readers.pop(pub.sid, None)
        if task:
            task.cancel()

    @room.on("disconnected")
    def disconnected(*args):
        print("Agent disconnected. Restart this script to reconnect.")

    try:
        token = access.ticket(api, access.ROOM, "agent")
        await asyncio.wait_for(room.connect(access.URL, token), 20)
        print("Agent connected. Waiting for Chrome in", access.ROOM, flush=True)
        yield
    finally:
        tasks = list(readers.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await room.disconnect()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.state.testing = False
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
app.post("/token")(access.token)


@app.get("/")
def home():
    return HTMLResponse(PAGE, headers={
        "Cache-Control": "no-store", "X-Frame-Options": "DENY",
        "Permissions-Policy": "microphone=(self), camera=()",
    })


PAGE = """<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="data:,">
<title>Car service · Microphone</title>
<style>
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;
background:#eff5f4;color:#142e30;font:16px/1.5 system-ui;padding:16px}
main{width:min(100%,460px);background:white;border-radius:22px;padding:clamp(20px,5vw,36px);
box-shadow:0 16px 46px #1233;border:1px solid #dde8e7}
small{font-weight:750;letter-spacing:.1em;color:#07695f}
h1{margin:14px 0 0;font-size:30px;letter-spacing:-1px}
p,dt{color:#50676a}p{margin:6px 0 22px}
dl{display:grid;grid-template-columns:1fr auto;gap:12px;margin:24px 0}
dd{margin:0;font-weight:600;overflow-wrap:anywhere;text-align:right}
output{display:block;padding:14px;border-radius:10px;background:#edf5f4;font-weight:600}
output[data-live=true]{background:#d6f6e7;color:#035d43}
button{border:0;border-radius:10px;background:#06695e;color:white;width:100%;
padding:14px;cursor:pointer;font:inherit;font-weight:650}
button:disabled{opacity:.6;cursor:wait}#leave{background:#943735}
</style>
<main><small>CAR SERVICE / LOCAL DEMO</small>
<h1>Microphone check</h1><p>Join first, then start the mic. Watch the Python terminal for volume changes. Leave to stop sharing.</p>
<output id="status" role="status">Loading LiveKit…</output>
<dl><dt>Room</dt><dd id="room">—</dd><dt>Participant</dt><dd id="who">—</dd>
<dt>Other participants</dt><dd id="count">—</dd></dl>
<button id="mic" hidden style="margin-bottom:10px">Start microphone</button>
<button id="join" disabled>Join room</button><button id="leave" hidden>Leave room</button>
</main>
<script src="https://cdn.jsdelivr.net/npm/livekit-client@2.26.3/dist/livekit-client.umd.min.js"></script>
<script>
const el = id => document.getElementById(id);
const sdk = window.LivekitClient;
let current = null;
function show(message, room=null) {
  el('status').textContent = message;
  el('status').dataset.live = String(message === 'Connected');
  el('room').textContent = room ? room.name : '—';
  el('who').textContent = room ? room.localParticipant.identity : '—';
  el('count').textContent = room ? room.remoteParticipants.size : '—';
  el('mic').hidden = !room;
  if (!room) {
    el('mic').textContent = 'Start microphone';
    el('mic').disabled = false;
  }
  el('join').hidden = !!room;
  el('leave').hidden = !room;
  el('join').disabled = !!current || !sdk;
}
show(sdk ? 'Disconnected' : 'LiveKit failed to load. Check internet access to jsDelivr and refresh.');
el('join').onclick = async () => {
  if (current || !sdk) return;
  const r = current = new sdk.Room();
  let joined = false;
  let error = 'Token request failed. Check the FastAPI terminal.';
  show('Requesting access…');
  try {
    const response = await fetch('/token', {method:'POST', cache:'no-store', signal:AbortSignal.timeout(8000)});
    if (!response.ok) throw Error();
    const data = await response.json();
    if (!data.url || !data.token) throw Error();
    error = 'Could not join. Check LiveKit on port 7880 and retry.';
    show('Joining LiveKit…');
    const E = sdk.RoomEvent;
    const refresh = () => {
      if (current === r && joined) show(r.state === 'connected' ? 'Connected' : 'Reconnecting…',r);
    };
    for (const event of [E.ParticipantConnected,E.ParticipantDisconnected,E.Reconnecting,E.Reconnected])
      r.on(event,refresh);
    r.on(E.Disconnected, () => {
      if (current === r && joined) { current = null; show('Disconnected'); }
    });
    await r.connect(data.url,data.token,{autoSubscribe:false});
    if (r.name !== data.room || r.localParticipant.identity !== data.identity || r.state !== 'connected')
      throw Error();
    joined = true;
    refresh();
  } catch {
    await r.disconnect().catch(()=>{});
    current = null;
    show(error);
  }
};
el('mic').onclick = async () => {
  const r = current;
  if (!r || r.state !== 'connected') return;
  const button = el('mic');
  button.disabled = true;
  button.textContent = 'Waiting for microphone…';
  try {
    const pub = await r.localParticipant.setMicrophoneEnabled(true);
    if (r !== current) { pub?.track?.stop(); return; }
    if (!pub) throw Error();
    button.textContent = 'Mic on · Speak now';
  } catch (e) {
    if (current !== r) return;
    await r.disconnect().catch(()=>{});
    if (current === r) current = null;
    show('Mic failed (' + e.name + '). Check Chrome permissions and rejoin.');
  }
};
el('leave').onclick = async () => {
  const r = current;
  if (!r) return;
  el('leave').disabled = true;
  try { await r.disconnect(); }
  catch { if (current === r) show('Leave failed. Close this tab.',r); return; }
  finally { el('leave').disabled = false; }
  if (current === r) { current = null; show('Disconnected'); }
};
</script></html>"""


def test():
    from fastapi.testclient import TestClient
    app.state.testing = True
    assert peak(bytes(640)) == 0
    assert peak(array("h", [-32768, 0])) == 1
    assert peak(array("h", [16384])) == 0.5
    origin = "http://127.0.0.1:8000"
    with TestClient(app, base_url=origin) as client:
        page = client.get("/")
        assert page.status_code == 200 and "Join room" in page.text
        assert "microphone=(self)" in page.headers["permissions-policy"]
        assert client.post("/token").status_code == 403
        res = client.post("/token", headers={"Origin": origin})
        assert res.status_code == 200
        data = res.json()
        assert data["room"] == access.ROOM and data["identity"] == access.IDENTITY
        assert data["url"] == access.URL and len(data["token"].split(".")) == 3
    app.state.testing = False
    print("PASS - audio levels, page policy and token route. No live audio tested.")


if __name__ == "__main__":
    if "--test" in sys.argv:
        test()
    else:
        import uvicorn
        uvicorn.run(app, host="127.0.0.1", port=8000)
