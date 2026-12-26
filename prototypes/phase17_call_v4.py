"""17.6E v4. One local browser, one Python agent, disposable database."""
import argparse
import re
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import json
from pathlib import Path
from queue import Queue, Full
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
import phase17_token as access
import phase17_stream as pipeline

TOPIC = "service-demo"
base = pipeline.base


def listen(q, pool, model):
    import webrtcvad
    from phase14_hinglish import decode
    vad = webrtcvad.Vad(2)
    incoming = ((pcm, vad.is_speech(pcm, pipeline.RATE), stamp)
                for pcm, stamp in pipeline.packets(q))
    # 22 x 20 ms gives Swift 200 ms more trailing audio than phase 16.
    return pipeline.segment(incoming, lambda pcm: pool.submit(
        decode, model, pipeline.waveform(pcm), "en"), early=22)


# Match a complete positive instruction with one explicit slot. A question,
# additional clause, price inquiry, or negation cannot match this grammar.
BOOK = re.compile(
    r"(?:please |i want to |i would like to |i'd like to )?"
    r"(?:book|schedule|arrange) (?:my |a |the )?(?:new |fresh )?"
    r"(?:car service|service|servicing|appointment|car servicing)(?: appointment)? "
    r"(?:for )?(?P<slot>" + base.DAY + r" (?:at )?" + base.TIME + r")(?: please)?"
)
BAD_CLOCK = re.compile(r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\s*(?:am|pm)\b")


# Explicit cancellations use SQLite matching. Reject unsupported model suggestions.
# Reject ambiguous requests even if a tool call is syntactically valid.
class UnclearAction(Exception):
    pass


def clear_cancel(text):
    return bool(re.fullmatch(
        r"(?:(?:please|i want to|i would like to|can you|could you|kindly) )?"
        r"(?:(?:cancel|remove|delete) (?:my |the )?(?:existing )?(?:car )?(?:service )?(?:appointment|booking)"
        r"|take (?:my |the )?(?:service )?(?:appointment|booking) off the calendar"
        r"|(?:meri |mera |my )?(?:service )?(?:appointment|booking) (?:cancel|radd|hata) (?:kar ?do|kardo|kar dijiye|do))"
        r"(?: please)?", text))


def logged(chat, text):
    def request(**kwargs):
        result = chat(**kwargs)
        calls = result.message.tool_calls or []
        if len(calls) != 1:
            print(f"[Router] {len(calls)} tool calls. Falling back to clarify.")
        else:
            fn = calls[0].function
            if fn.name not in base.ALLOWED or fn.arguments != {}:
                print("[Router] Invalid tool name or arguments. Falling back to clarify.")
            else:
                print("[Model choice]", fn.name)
                if fn.name == "cancel" and not clear_cancel(text):
                    raise UnclearAction
        return result
    return request


CANCEL = re.compile(
    r"(?:(?:please|i want to|i would like to|can you|could you|kindly) )?"
    r"(?:cancel|remove|delete) (?:my |the )?(?:existing )?(?:car )?(?:servicing |service )?"
    r"(?:appointment|booking)(?: (?:for |on )?(?P<day>"+base.DAY+r"))?"
    r"(?: (?:at )?(?P<clock>"+base.TIME+r"))?(?: please)?"
)
FOLLOW = re.compile(r"(?:the |at )?("+base.TIME+r")(?: one| please)?")

def cancel_preview(bot, text):
    from contextlib import closing
    from datetime import date, timedelta
    follow = getattr(bot, "cancel_options", None)
    bot.cancel_options = None
    match = CANCEL.fullmatch(text)
    reply = FOLLOW.fullmatch(text) if follow else None
    if not (match or reply or clear_cancel(text) or text in ("cancel it","please cancel it")):
        return None
    bot.pending = bot.draft = bot.saved = None
    if text in ("cancel it","please cancel it"):
        return "Which booking? Please say cancel my appointment with the day and time."
    with closing(pipeline.database.get_connection()) as db:
        rows = [tuple(row) for row in db.execute(
            "SELECT id, customer_name, vehicle, appointment_date, appointment_time "
            "FROM appointments WHERE customer_name=? AND vehicle=? AND status='confirmed' "
            "ORDER BY appointment_date, appointment_time", ("Tapas","Honda City"))]
    if reply:
        rows = [row for row in rows if row in follow]
    if match and match["day"]:
        relative = base.extract_date(match["day"])
        if relative not in base.OFFSETS:
            return "Please repeat the booking date."
        day = (date.today()+timedelta(days=base.OFFSETS[relative])).isoformat()
        rows = [r for r in rows if r[3] == day]
    clock = reply[1] if reply else match and match["clock"]
    if clock:
        value = base.extract_time(clock)
        rows = [r for r in rows if r[4] == value]
    print("[Python] Matching confirmed bookings:", len(rows))
    if not rows:
        return "No matching booking found. Nothing changed."
    if len(rows)>1:
        bot.cancel_options = rows
        slots = " or ".join(f"{r[3]} {r[4]}" for r in rows[:3])
        return f"Which booking should I cancel? {slots}? Please say one time."
    old = rows[0]
    bot.pending = (f"confirm cancel {old[0]}", old, None)
    return f"Review cancellation of #{old[0]} {old[1]} | {old[2]} | {old[3]} {old[4]}."


def speech(message, pending, language):
    if pending and pending[0].startswith("confirm cancel "):
        old = pending[1]
        slot = " ".join(old[3:])
        if language == "hi":
            return f"क्या बुकिंग नंबर {old[0]}, {base.hindi_slot(slot)} वाली, रद्द कर दूँ?"
        return base.spoken(f"Cancel booking #{old[0]} for {slot}?")
    if language == "hi":
        if message.startswith("Which booking"):
            return "कौन सी बुकिंग रद्द करनी है? कृपया तारीख और समय के साथ पूरा अनुरोध दोहराएँ।"
        if message.startswith("No matching booking"):
            return "ऐसी कोई बुकिंग नहीं मिली। कोई बदलाव नहीं हुआ।"
        if message.startswith("Cancelled #"):
            return "बुकिंग नंबर " + message.split("#")[1].split(".")[0] + " रद्द हो गई।"
    return base.script(message, pending, language)


def synthesize(text):
    start = perf_counter()
    wav, _, _ = pipeline.render(voice, text, config)
    middle = perf_counter()
    samples = pipeline.convert(wav)
    print(f"[Audio] Piper {middle-start:.2f}s | conversion {perf_counter()-middle:.2f}s", flush=True)
    return samples


def route(bot, raw, chat):
    text = base.normalize(raw)
    if BAD_CLOCK.search(text):
        bot.cancel_options = None
        bot.pending = bot.saved = None
        print("[Python] Ambiguous AM/PM. No lookup.")
        return "I heard conflicting time markers. Please repeat the request with one time.", False
    answer = cancel_preview(bot, text)
    if answer is not None:
        return answer, False
    if re.match(r"^(?:i (?:have )?|i've )?(?:already )?(?:booked|scheduled|arranged)\b", text):
        bot.pending = bot.saved = None
        print("[Python] Possible past booking. Asking before taking action.")
        if bot.draft and bot.draft[0] == "new_booking" and bot.draft[1] and not bot.draft[2]:
            return "For the new booking, please say just the time with AM or PM.", False
        return "Is this a new request or an existing booking? Please repeat the full request.", False
    match = BOOK.fullmatch(text)
    if match and "?" not in raw and base.extract_time(match["slot"]) not in (None,"invalid"):
        # Start a fresh draft and reuse the existing details path. It checks
        # business hours and SQLite, then creates a preview only if available.
        bot.pending = bot.saved = None
        bot.draft = ("new_booking", None, None)
        print("[Python] Explicit new booking:", match["slot"])
        return pipeline.turn(bot, match["slot"], logged(chat, text))
    draft = bot.draft
    try:
        return pipeline.turn(bot, raw, logged(chat, text))
    except UnclearAction:
        bot.pending = bot.saved = None
        bot.draft = draft
        print("[Python] Unsupported cancellation blocked.")
        return "No changes made. Please repeat the action you want.", False


class Call:
    def __init__(self, room, peer, source):
        self.room, self.peer, self.source = room, peer, source
        self.bot = base.Agent()
        self.nonce = None
        self.choice = None
        self.q = None
        self.transcript = self.answer = ""

    def accept(self, sender, data):
        if (sender != self.peer or not self.nonce or self.choice.done()
                or not isinstance(data, dict) or data.get("id") != self.nonce):
            return
        typed = data.get("typed")
        if isinstance(typed, str) and typed in ("", self.bot.pending[0]):
            self.choice.set_result(typed)

    async def update(self, state):
        info = dict(state=state, heard=self.transcript, answer=self.answer,
                    id=self.nonce, phrase=self.bot.pending[0] if self.nonce else "")
        print(state, self.answer, flush=True)
        await self.room.local_participant.publish_data(
            json.dumps(info).encode(), reliable=True, topic=TOPIC,
            destination_identities=[access.IDENTITY])

    async def speak(self, text, last=None, routed=None, decoded=None):
        from livekit import rtc
        start = perf_counter()
        pcm = await asyncio.to_thread(synthesize, text)
        ready = perf_counter()
        first = True
        for data in pipeline.frames(pcm):
            frame = rtc.AudioFrame(data=data, sample_rate=pipeline.RATE,
                                   num_channels=1, samples_per_channel=pipeline.BLOCK)
            await asyncio.wait_for(self.source.capture_frame(frame), 4)
            if first and last is not None:
                import numpy as np
                if np.max(np.abs(np.frombuffer(data, dtype=np.int16).astype(float))) > 164:
                    first = False
                    print(f"[Timing] end of speech to transcript {decoded-last:.2f}s | "
                          f"routing {routed-decoded:.2f}s | Piper + conversion {ready-start:.2f}s | "
                          f"total to first nonquiet frame queued {perf_counter()-last:.2f}s", flush=True)
        await asyncio.wait_for(self.source.wait_for_playout(), 8)
        await asyncio.sleep(.4)

    async def review(self):
        self.choice = asyncio.get_running_loop().create_future()
        self.nonce = uuid4().hex
        try:
            await self.update("Review change · 60 seconds")
            try:
                typed = await asyncio.wait_for(self.choice, 60)
            except asyncio.TimeoutError:
                typed = ""
            self.answer = self.bot.confirm(typed)
        finally:
            self.nonce = self.choice = None
            self.bot.pending = None

    async def receive(self, stream):
        async for event in stream:
            if self.q is not None:
                self.q.put_nowait((bytes(event.frame.data), perf_counter()))

    async def dialogue(self):
        await self.update("Connected")
        while True:
            self.q = Queue(maxsize=600)
            try:
                await self.update("Listening")
                result = await asyncio.to_thread(listen, self.q, pool, model)
            except ValueError as exc:
                self.answer = str(exc)
                continue
            finally:
                q, self.q = self.q, None
                try:
                    q.put_nowait(None)
                except Full:
                    pass
            if not result or result[0] in ("", "[no speech]"):
                continue
            self.transcript, last, _, elapsed = result
            decoded = perf_counter()
            self.answer = ""
            print(f"Swift {elapsed:.2f}s | {self.transcript}", flush=True)
            await self.update("Thinking")
            if pipeline.farewell(self.transcript):
                self.answer, end = "Goodbye. Have a good day!", True
            else:
                self.answer, end = await asyncio.to_thread(
                    route, self.bot, self.transcript, chat)
            routed = perf_counter()
            await self.update("Speaking")
            await self.speak(speech(self.answer, self.bot.pending, lang), last, routed, decoded)
            if end:
                await self.update("Finished")
                return
            if self.bot.pending:
                await self.review()
                await self.update("Speaking")
                await self.speak(speech(self.answer, None, lang))

    async def run(self, stream):
        tasks = [asyncio.create_task(self.receive(stream)), asyncio.create_task(self.dialogue())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except Exception as exc:
            print("Call error:", repr(exc), flush=True)
            self.nonce = None
            self.answer = "Check the Python terminal and rejoin."
            await self.update("Call error")
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await stream.aclose()


@asynccontextmanager
async def lifespan(app):
    from livekit import api, rtc
    room = rtc.Room()
    source = rtc.AudioSource(pipeline.RATE, 1)
    active = {}
    tasks = set()

    def stop():
        if active:
            active["task"].cancel()
            active.clear()
            source.clear_queue()

    @room.on("track_subscribed")
    def start(track, pub, peer):
        if peer.identity != access.IDENTITY or track.kind != rtc.TrackKind.KIND_AUDIO:
            return
        stop()
        call = Call(room, peer.sid, source)
        stream = rtc.AudioStream(track, sample_rate=pipeline.RATE, num_channels=1)
        task = asyncio.create_task(call.run(stream))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        active.update(call=call, task=task, track=pub.sid)

    @room.on("track_unsubscribed")
    def unsubscribe(track, pub, peer):
        if active.get("track") == pub.sid:
            stop()

    @room.on("participant_disconnected")
    def left(peer):
        if active and active["call"].peer == peer.sid:
            stop()

    @room.on("data_received")
    def choice(packet):
        if active and packet.participant and packet.topic == TOPIC and len(packet.data) < 512:
            try:
                active["call"].accept(packet.participant.sid, json.loads(bytes(packet.data)))
            except (ValueError, UnicodeError):
                pass

    try:
        await asyncio.wait_for(room.connect(access.URL, access.ticket(api, access.ROOM, "agent")), 20)
        track = rtc.LocalAudioTrack.create_audio_track("agent-voice", source)
        opts = rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
        await asyncio.wait_for(room.local_participant.publish_track(track, opts), 15)
        print("Agent ready. Open http://127.0.0.1:8000", flush=True)
        yield
    finally:
        stop()
        await asyncio.gather(*tasks, return_exceptions=True)
        await room.disconnect()
        await source.aclose()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost","127.0.0.1"])
app.post("/token")(access.token)


@app.get("/")
def home():
    return HTMLResponse(PAGE, headers={"Cache-Control":"no-store","X-Frame-Options":"DENY",
                                      "Permissions-Policy":"microphone=(self), camera=()"})


PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Car service · Voice call</title><link rel="icon" href="data:,">
<style>
*{box-sizing:border-box}body{margin:0;background:#edf4f2;color:#102f32;font:16px/1.5 system-ui;
min-height:100vh;display:grid;place-items:center;padding:18px}
main{background:white;padding:clamp(20px,5vw,36px);width:min(100%,540px);border-radius:22px;box-shadow:0 12px 40px #1232}
small{letter-spacing:.09em;font-weight:700;color:#096d62}h1{margin:8px 0;font-size:30px;letter-spacing:-1px}
p{font-size:14px;color:#53676a}output{display:block;border-radius:10px;padding:14px;background:#d8f5ea;font-weight:bold}
section{padding:16px 0;border-bottom:1px solid #dae6e4;overflow-wrap:anywhere}
button,input{width:100%;font:inherit;padding:12px;margin-top:10px;border-radius:10px;border:1px solid #ccd9d6}
button{background:#076b5b;color:white;border:none;font-weight:650;cursor:pointer}
button:disabled{opacity:.6}#leave{background:#91372c}#discard{color:#174541;background:#e8efed}
form{background:#fff5db;padding:14px;border-radius:12px;margin-top:12px}
</style>
<main><small>CAR SERVICE / LOCAL DEMO</small><h1>Service appointment</h1>
<p>Tapas · Honda City · Moves apply to #1. Confirm the exact booking before cancelling. The demo resets when Python restarts.</p>
<output role="status" id="status">Loading…</output>
<section><small>YOU</small><div id="heard">—</div></section>
<section><small>ASSISTANT</small><div id="answer">Wait for Listening before speaking.</div></section>
<form hidden id="review"><label>Type <b id="phrase"></b> to approve this change.
<input id="typed" autocomplete="off" required></label>
<button>Confirm change</button><button type="button" id="discard">Discard</button></form>
<button id="start" disabled>Start call with microphone</button>
<button id="leave" hidden>End call</button>
<audio id="audio" autoplay controls hidden></audio></main>
<script src="https://cdn.jsdelivr.net/npm/livekit-client@2.26.3/dist/livekit-client.umd.min.js"></script>
<script>
const $=id=>document.getElementById(id), sdk=window.LivekitClient;
let room=null, preview=null;
const statusText=s=>$('status').textContent=s;
statusText(sdk?'Ready':'Check internet access to jsDelivr and refresh.');
$('start').disabled=!sdk;
async function finish(message){
  const r=room; room=null; preview=null;
  $('review').hidden=$('leave').hidden=$('audio').hidden=true;
  $('audio').srcObject=null;
  statusText(message);
  if(r){r.localParticipant.audioTrackPublications.forEach(pub=>pub.track?.stop()); await r.disconnect().catch(()=>{});}
  $('start').hidden=false; $('start').disabled=false;
}
$('leave').onclick=()=>finish('Call ended');
$('start').onclick=async()=>{
  $('start').disabled=true;
  $('heard').textContent=$('answer').textContent='—';
  const r=room=new sdk.Room(), E=sdk.RoomEvent;
  statusText('Connecting…');
  r.startAudio().catch(()=>{$('audio').hidden=false});
  let subscribed;
  const ready=new Promise(resolve=>subscribed=resolve);
  r.on(E.TrackSubscribed,(track,pub,peer)=>{
    if(room!==r || peer.identity!=='agent' || track.kind!=='audio') return;
    track.attach($('audio')); subscribed();
    $('audio').play().catch(()=>{if(room===r) $('audio').hidden=false});
  });
  r.on(E.DataReceived,(bytes,peer,kind,topic)=>{
    if(room!==r || peer?.identity!=='agent' || topic!=='service-demo') return;
    const data=JSON.parse(new TextDecoder().decode(bytes));
    $('heard').textContent=data.heard||'—';
    $('answer').textContent=data.answer||'—';
    statusText(data.state);
    preview=data.id?data:null;
    $('review').hidden=!preview;
    $('phrase').textContent=data.phrase;
    $('typed').value='';
    if(preview) $('typed').focus();
    if(['Finished','Call error'].includes(data.state)) finish(data.state);
  });
  r.on(E.Disconnected,()=>{if(room===r) finish('Disconnected')});
  r.on(E.ParticipantDisconnected,p=>{if(room===r && p.identity==='agent') finish('Agent left')});
  try{
    const response=await fetch('/token',{method:'POST',signal:AbortSignal.timeout(8000)});
    if(!response.ok) throw Error('Token request failed');
    const data=await response.json();
    await r.connect(data.url,data.token,{autoSubscribe:true});
    await Promise.race([ready,new Promise((_,reject)=>setTimeout(()=>reject(Error('Agent audio unavailable')),12000))]);
    if(room!==r)return;
    $('start').hidden=true; $('leave').hidden=false;
    statusText('Allow microphone access…');
    await r.localParticipant.setMicrophoneEnabled(true,{echoCancellation:true,noiseSuppression:true});
    if(room!==r) {r.localParticipant.audioTrackPublications.forEach(pub=>pub.track?.stop()); await r.disconnect();}
  }catch(e){if(room===r) finish('Call failed · '+e.name+' · Check mic permission and Python logs.')}
};
async function decide(typed){
  if(!preview || !room)return;
  if(typed && typed!==preview.phrase){statusText('Type the exact confirmation shown.');return}
  const id=preview.id;preview=null;$('review').hidden=true;
  statusText('Waiting for Python…');
  try{
    await room.localParticipant.publishData(new TextEncoder().encode(JSON.stringify({id,typed})),
      {reliable:true,topic:'service-demo',destinationIdentities:['agent']});
  }catch{statusText('Delivery uncertain. Check the terminal before retrying.')}
}
$('review').onsubmit=e=>{e.preventDefault();decide($('typed').value)};
$('discard').onclick=()=>decide('');
</script></html>"""


def test_cancel_guard():
    from types import SimpleNamespace as Obj
    def cancel(**kwargs):
        fn = Obj(name="cancel", arguments={})
        return Obj(message=Obj(tool_calls=[Obj(function=fn)]))
    old = base.current()
    bot = base.Agent()
    route(bot, "Book my car service tomorrow at 3PM.", cancel)
    draft = bot.draft
    assert draft and draft[0] == "new_booking"
    for raw in ("Booked my car service tomorrow at 10AM.", "I already booked my appointment.",
                "Can I get a service?", "Cancel mat karna", "What is the cancellation fee?",
                "I cancelled last month.", "Don't cancel my appointment."):
        reply, _ = route(bot, raw, cancel)
        assert not bot.pending and "/status" not in reply and base.current() == old
    assert bot.draft == draft
    route(bot, "10AM.", cancel)
    assert bot.pending and bot.pending[0] == "confirm book"
    bot.confirm("")
    for raw in ("Cancel my appointment.", "Meri booking cancel kar do.",
                "Please take my service appointment off the calendar."):
        route(bot, raw, cancel)
        assert bot.pending and bot.pending[0] == "confirm cancel 1"
        bot.confirm("")
        assert base.current() == old
    print("PASS - unsupported cancel blocked, draft preserved, explicit cancellation preview only.")


def test_multiple():
    def unexpected(**kwargs):
        raise AssertionError("Clear cancellation should not depend on Qwen.")
    bot = base.Agent()
    old = base.current()
    day = old[3]
    other = base.book_appointment("Tapas","Honda City",day,"10:00")
    assert other
    for text in ("I want to cancel my appointment for tomorrow.",
                 "Cancel my car servicing appointment for tomorrow."):
        answer, _ = route(bot,text,unexpected)
        assert "Which booking" in answer and not bot.pending
        route(bot,"10 AM.",unexpected)
        assert bot.pending[1][0] == other
        assert f"number {other}" in speech("review",bot.pending,"en")
        bot.confirm("")
        assert not base.check_availability(day,"10:00")
    for text in ("Cancel it.", "Cancel my appointment today.", "Cancel my appointment tomorrow at 3PM."):
        route(bot,text,unexpected)
        assert not bot.pending
    route(bot,"Cancel my appointment tomorrow at 10AM.",unexpected)
    assert "Discarded" in bot.confirm("confirm cancel 1")
    route(bot,"Cancel my appointment tomorrow at 10AM.",unexpected)
    assert "Cancelled" in bot.confirm(f"confirm cancel {other}")
    assert base.current()==old and base.check_availability(day,"10:00")
    print("PASS - two bookings, time selection, wrong ID, discard, targeted cancellation.")


def test_bookings():
    def unexpected(**kwargs):
        raise AssertionError("Unexpected model request for an explicit slot")
    bot = base.Agent()
    old = base.current()
    def say(text):
        reply, _ = route(bot, text, unexpected)
        print(text, "=>", reply)
        return reply
    assert "Slot taken" in say("Book my car service tomorrow at 3PM.")
    assert not bot.pending
    assert "conflicting" in say("Book my car service tomorrow at 10PMAM.")
    assert not bot.pending and not bot.saved
    assert "Review new booking" in say("Book my car service tomorrow at 10AM.")
    phrase, _, slot = bot.pending
    assert phrase == "confirm book" and slot == (old[3], "10:00")
    assert base.check_availability(*slot)
    bot.confirm("")
    assert base.check_availability(*slot)
    assert "Review new booking" in say("Please schedule a service for tomorrow at ten a.m.")
    assert "Saved" in bot.confirm("confirm book")
    assert not base.check_availability(*slot)
    assert "Slot taken" in say("Book a service tomorrow at 10 AM.")
    say("Book my car service tomorrow at 8 AM.")
    assert not bot.pending
    assert "charges" in say("Meri booking cancel mat karna sirph price batao.")
    assert not bot.pending and base.current() == old
    for phrase in ("Don't book a service tomorrow at 10 AM", "I booked a service yesterday",
                   "Book my car service tomorrow at 4 PM or 5 PM",
                   "How much to book a service tomorrow at 10 AM", "Cancel my service tomorrow at 4 PM"):
        assert not BOOK.fullmatch(base.normalize(phrase))
    print("PASS - explicit bookings, occupied slot, malformed clock, confirmation and negation.")


async def test_review():
    from types import SimpleNamespace as Obj
    def fake(**kwargs):
        fn = Obj(name="reschedule", arguments={})
        return Obj(message=Obj(tool_calls=[Obj(function=fn)]))
    async def send(data, **kwargs):
        assert json.loads(data)["phrase"] == "confirm move 1"
    room = Obj(local_participant=Obj(publish_data=send))
    call = Call(room, "browser1", None)
    old = base.current()
    for typed in ["", "confirm move 1"]:
        call.answer, _ = route(call.bot, "Move my appointment to tomorrow at 4 PM.", fake)
        assert call.bot.pending
        job = asyncio.create_task(call.review())
        await asyncio.sleep(0)
        valid = {"id":call.nonce, "typed":"confirm move 1"}
        call.accept("browser2", valid)
        call.accept("browser1", dict(valid, id="stale"))
        call.accept("browser1", dict(valid, typed="confirm cancel 1"))
        assert not call.choice.done() and base.current() == old
        call.accept("browser1", dict(valid, typed=typed))
        call.accept("browser1", valid)
        await asyncio.wait_for(job, 1)
        call.accept("browser1", valid)
        assert call.bot.pending is None
        if not typed:
            assert base.current() == old
        else:
            assert base.current()[4] == "16:00"
    print("PASS - temporary SQLite move, discard, wrong sender, stale, wrong and repeated approvals.")
    print("Simulated Qwen and transport. No microphone, browser or live models tested.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--lang", choices=["en","hi"], default="en")
    parser.add_argument("--test", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory() as folder, patch.object(pipeline.database,"DB_PATH",Path(folder)/"call.db"):
        base.seed()
        if args.test:
            asyncio.run(test_review())
            test_cancel_guard()
            test_multiple()
            test_bookings()
        else:
            import uvicorn
            from ollama import Client
            from faster_whisper import WhisperModel
            from phase14_hinglish import SWIFT
            from piper_tts import SynthesisConfig
            lang = args.lang
            print("Loading Swift, Piper and Qwen. Keep LiveKit and Ollama running.")
            model = WhisperModel(SWIFT, device="cpu", compute_type="int8")
            voice = pipeline.load(lang)
            config = SynthesisConfig(length_scale=1.0 if lang=="en" else .90, sentence_silence=.15)
            print("[Warm-up] Preparing speech before the first call…")
            synthesize("How can I help with your service?" if lang == "en" else "नमस्ते। आपकी क्या मदद कर सकती हूँ?")
            chat = Client(timeout=45).chat
            base.SYSTEM += "\nA request to get a car serviced is new_booking unless changing an existing visit. Never cancel a negated request."
            base.classify("How much does service cost?", "No active request", chat)
            with ThreadPoolExecutor(max_workers=1) as pool:
                uvicorn.run(app, host="127.0.0.1", port=8000)
