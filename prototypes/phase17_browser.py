"""17.6C: Chrome joins the local LiveKit room without capturing audio."""
import sys
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
import phase17_token as access

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
app.post("/token")(access.token)


@app.get("/")
def home():
    return HTMLResponse(PAGE, headers={
        "Cache-Control": "no-store", "X-Frame-Options": "DENY",
        "Permissions-Policy": "microphone=(), camera=()",
    })


PAGE = """<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="data:,">
<title>Car service · Room check</title>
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
<h1>LiveKit room check</h1><p>Join as a customer. Your microphone and camera stay off.</p>
<output id="status" role="status">Loading LiveKit…</output>
<dl><dt>Room</dt><dd id="room">—</dd><dt>Participant</dt><dd id="who">—</dd>
<dt>Other participants</dt><dd id="count">—</dd></dl>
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
    origin = "http://127.0.0.1:8000"
    with TestClient(app, base_url=origin) as client:
        page = client.get("/")
        assert page.status_code == 200 and "Join room" in page.text
        assert "microphone=()" in page.headers["permissions-policy"]
        assert client.post("/token").status_code == 403
        res = client.post("/token", headers={"Origin": origin})
        assert res.status_code == 200
        data = res.json()
        assert data["room"] == access.ROOM and data["identity"] == access.IDENTITY
        assert data["url"] == access.URL and len(data["token"].split(".")) == 3
    print("PASS - page, microphone policy and token route. Join in Chrome to test LiveKit.")


if __name__ == "__main__":
    if "--test" in sys.argv:
        test()
    else:
        import uvicorn
        uvicorn.run(app, host="127.0.0.1", port=8000)
