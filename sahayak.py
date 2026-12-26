"""Sahayak. Local Honda voice and text service assistant."""
import argparse
import re
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import json
from pathlib import Path
from queue import Queue, Full

from time import perf_counter

from uuid import uuid4

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
import access
from reception import Reception, MODELS
from fastapi import Request, HTTPException
from fastapi.responses import JSONResponse
import time
import threading
import audio as pipeline
from playback import SpeechGate, Timing
interruptions=False

TOPIC = "service-demo"



def listen(q, pool, model, check_model=False):
    import webrtcvad
    from audio import decode
    vad = webrtcvad.Vad(2)
    incoming = ((pcm, vad.is_speech(pcm, pipeline.RATE), stamp)
                for pcm, stamp in pipeline.packets(q))
    # 22 x 20 ms gives Swift 200 ms more trailing audio than phase 16.
    return pipeline.segment(incoming, lambda pcm: pool.submit(
        decode, model, pipeline.waveform(pcm), "en",check_model), early=22)


def synthesize(text):
    start = perf_counter()
    wav, _, _ = pipeline.render(voice, text, config)
    middle = perf_counter()
    samples = pipeline.convert(wav)
    print(f"[Audio] Piper {middle-start:.2f}s | conversion {perf_counter()-middle:.2f}s", flush=True)
    return samples


class Call:
    def __init__(self, room, peer, source, bot=None, identity=access.IDENTITY):
        self.room, self.peer, self.source = room, peer, source
        self.bot = bot or new_agent()
        self.identity = identity
        self.pick_id=self.picked=None
        self.nonce = None
        self.choice = None
        self.q = None
        self.gate = self.output = None
        self.timing = Timing()
        self.transcript = self.answer = ""

    def accept(self, sender, data):
        if (sender==self.peer and self.q is not None and self.pick_id and isinstance(data,dict)
                and data.get("pick")==self.pick_id and (data.get("model") in MODELS and self.bot.name or Reception.typed_name(data.get("customerName")))):
            try:self.q.put_nowait(None)
            except Full:return
            self.picked=("name",Reception.typed_name(data["customerName"])) if Reception.typed_name(data.get("customerName")) else ("model",data["model"])
            self.pick_id=None
            return
        if (sender != self.peer or not self.nonce or self.choice.done()
                or not isinstance(data, dict) or data.get("id") != self.nonce):
            return
        typed = data.get("typed")
        if isinstance(typed, str) and typed in ("", self.bot.pending[0]):
            self.choice.set_result(typed)

    async def update(self, state):
        info = dict(state=state,pick=self.pick_id, heard=self.transcript, answer=self.answer,
                    id=self.nonce, phrase=self.bot.pending[0] if self.nonce else "")
        print(state, self.answer, flush=True)
        await self.room.local_participant.publish_data(
            json.dumps(info).encode(), reliable=True, topic=TOPIC,
            destination_identities=[self.identity])

    def incoming(self,data,stamp):
        if self.q is not None:
            self.q.put_nowait((data,stamp))
        elif self.gate is not None:
            frames=self.gate.feed(data,stamp)
            if frames:
                self.q=Queue(maxsize=600)
                for frame in frames:self.q.put_nowait(frame)
                self.gate=None
                self.timing.interruptions+=1
                self.output.cancel()
                self.source.clear_queue()
                print("[Voice] Interrupted. Preserved caller audio.",flush=True)

    async def speak(self,text,last=None,routed=None,decoded=None):
        self.output=asyncio.create_task(self.play(text,last,routed,decoded))
        try:
            await self.output
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling() or self.q is None:raise
        finally:
            self.gate=self.output=None

    async def play(self, text, last=None, routed=None, decoded=None):
        from livekit import rtc
        start = perf_counter()
        pcm = await asyncio.to_thread(synthesize, text)
        ready = perf_counter()
        # Keep reviews and sign-off uninterrupted. No speech can commit a booking.
        if interruptions and not self.bot.pending and not getattr(self,"ending",False):
            import webrtcvad
            self.gate=SpeechGate(webrtcvad.Vad(3))
        first = True
        for data in pipeline.frames(pcm):
            frame = rtc.AudioFrame(data=data, sample_rate=pipeline.RATE,
                                   num_channels=1, samples_per_channel=pipeline.BLOCK)
            await asyncio.wait_for(self.source.capture_frame(frame), 4)
            if first and last is not None:
                import numpy as np
                if np.max(np.abs(np.frombuffer(data, dtype=np.int16).astype(float))) > 164:
                    first = False
                    if not self.picked:self.timing.record(last,decoded,routed,start,ready)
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
            self.incoming(bytes(event.frame.data),perf_counter())

    async def dialogue(self):
        self.answer = self.bot.greeting()
        await self.update("Speaking")
        await self.speak(self.answer)
        while True:
            if self.q is None:self.q = Queue(maxsize=600)
            choosing=bool(self.bot.name and not getattr(self.bot,"ready",True))
            self.pick_id=uuid4().hex if not getattr(self.bot,"ready",True) else None
            self.picked=None
            try:
                await self.update("Listening")
                result = await asyncio.to_thread(listen, self.q, pool, model, choosing and not self.bot.car)
            except (RuntimeError, ValueError) as exc:
                self.answer = str(exc)
                continue
            finally:
                self.pick_id=None
                q, self.q = self.q, None
                try:
                    q.put_nowait(None)
                except Full:
                    pass
            if self.picked:
                result=(("Honda " if self.picked[0]=="model" else "")+self.picked[1],perf_counter(),0,0)
            if not result or result[0] in ("", "[no speech]"):
                continue
            self.transcript, last, _, elapsed = result
            decoded = perf_counter()
            self.answer = ""
            print(f"Swift {elapsed:.2f}s | {self.transcript}", flush=True)
            await self.update("Thinking")
            if self.picked:
                self.answer,end=(self.bot.pick_name if self.picked[0]=="name" else self.bot.pick_model)(self.picked[1])
            else:
                self.answer, end = await asyncio.to_thread(self.bot.handle, self.transcript, chat)
            self.ending=end
            routed = perf_counter()
            await self.update("Speaking")
            await self.speak(self.answer, last, routed, decoded)
            if end:
                await self.update("Finished")
                return
            if self.bot.pending:
                await self.review()
                await self.update("Speaking")
                await self.speak(self.answer)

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
            print("[Call summary]",self.timing.summary(),flush=True)
            await stream.aclose()


@asynccontextmanager
async def lifespan(app):
    if text_only:
        yield
        return
    from livekit import api, rtc
    room = rtc.Room()
    source = rtc.AudioSource(pipeline.RATE, 1)
    active = {}
    tasks = set()

    def stop():
        if active:
            calling.discard(active["call"].identity)
            active["task"].cancel()
            active.clear()
            source.clear_queue()

    @room.on("track_subscribed")
    def start(track, pub, peer):
        if track.kind != rtc.TrackKind.KIND_AUDIO:
            return
        with guard:
            link=links.pop(peer.identity,None)
            if not link or link[1]<time.monotonic() or link[0] not in sessions:return
            key=link[0]
            bot=sessions[key][0]
        stop()
        calling.add(peer.identity)
        call = Call(room, peer.sid, source, bot, peer.identity)
        stream = rtc.AudioStream(track, sample_rate=pipeline.RATE, num_channels=1)
        task = asyncio.create_task(call.run(stream))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        task.add_done_callback(lambda _:calling.discard(peer.identity))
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
links={}
calling=set()


@app.get("/")
def home():
    return HTMLResponse(Path(__file__).with_name("index.html").read_text(encoding="utf8"), headers={"Cache-Control":"no-store","X-Frame-Options":"DENY",
                                      "Permissions-Policy":"microphone=(self), camera=()"})


path=Path(__file__).resolve().with_name("sahayak.sqlite3")
lang="en"
text_only=True
chat=None
sessions={}
guard=threading.Lock()

def new_agent():
    return Reception(path,lang)

def local(request):
    origin=request.headers.get("origin")
    if origin not in access.ORIGINS or origin!="http://"+request.headers.get("host",""):
        raise HTTPException(403,"Use the local browser page.")

def prune():
    now=time.monotonic()
    for k in list(sessions):
        if now-sessions[k][3]>1800:del sessions[k]
    for k in list(links):
        if links[k][1]<now:del links[k]

def cached(data):
    return JSONResponse(data,headers={"Cache-Control":"no-store"})

@app.post("/restore")
def restore(request:Request,body:dict):
    local(request)
    bot=new_agent()
    if not bot.restore(str(body.get("code",""))):raise HTTPException(404,"Check the return code.")
    with guard:
        prune()
        key=uuid4().hex
        sessions[key]=(bot,None,0,time.monotonic())
    return cached(dict(session=key,greeting=bot.greeting()))

@app.post("/token")
def voice_token(request:Request,body:dict):
    local(request)
    if text_only:raise HTTPException(409,"Voice disabled")
    from livekit import api
    bot=new_agent()
    with guard:
        prune()
        if calling or links: raise HTTPException(409,"A call is already open.")
        prior=sessions.get(str(body.get("session","")))
        if prior and prior[0].ready:
            bot.restore(prior[0].account)
            if not bot.ready:
                bot.name,bot.car,bot.ready=prior[0].name,prior[0].car,True
        key=uuid4().hex
        identity="customer-"+uuid4().hex
        sessions[key]=(bot,None,0,time.monotonic())
        links[identity]=(key,time.monotonic()+45)
    return cached(dict(session=key,token=access.ticket(api,access.ROOM,identity),url=access.URL))

@app.post("/records")
def records(request:Request,body:dict):
    local(request)
    with guard:
        prune()
        key=str(body.get("session",""))
        item=sessions.get(key)
        bot=item[0] if item else new_agent()
        if item:sessions[key]=(*item[:3],time.monotonic())
        rows=bot.rows() if bot.ready else []
        return cached(dict(models=MODELS,editing=not bot.ready,choosing=bool(bot.name and not bot.ready),name=bot.name,car=bot.car,voice=not text_only,greeting=bot.greeting(),
            code=bot.account if rows else "",bookings=[dict(token=r["token"],state=r["state"],slot=r["slot"]) for r in rows],
            events=[dict(r) for r in bot.history()] if rows else []))

@app.post("/message")
def message(request:Request, body:dict):
    local(request)
    with guard:
        now=time.monotonic()
        for k in list(sessions):
            if now-sessions[k][3]>1800:del sessions[k]
        key=str(body.get("session",""))
        if key not in sessions:
            key=uuid4().hex
            sessions[key]=(new_agent(),None,0,now)
        bot,nonce,expiry,_=sessions[key]
        ended=False
        if "customerName" in body:
            try: reply,ended=bot.pick_name(body["customerName"])
            except ValueError:raise HTTPException(400,"Invalid name or already confirmed.")
        elif "model" in body:
            try: reply,ended=bot.pick_model(body["model"])
            except ValueError:raise HTTPException(400,"Invalid model selection.")
        elif "id" in body:
            if not nonce or nonce!=body["id"] or now>expiry:
                bot.pending=None
                reply="This preview is no longer valid. Please request a fresh review."
            else:
                reply=bot.confirm(str(body.get("typed","")))
        else:
            line=str(body.get("text","")).strip()
            if not line or len(line)>400:raise HTTPException(400,"Please send one short request.")
            bot.pending=None
            reply,ended=bot.handle(line,chat)
            if ended:bot=new_agent()
        nonce=uuid4().hex if bot.pending else None
        sessions[key]=(bot,nonce,time.monotonic()+60,now)
        return JSONResponse(dict(session=key,ended=ended,id=nonce,answer=reply,phrase=bot.pending[0] if nonce else ""),
                            headers={"Cache-Control":"no-store"})

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--lang",choices=["en","hi"],default="en")

    parser.add_argument("--text",action="store_true",help="Start without LiveKit or speech models")
    parser.add_argument("--test",action="store_true")
    parser.add_argument("--interrupt",action="store_true",help="Experimental voice interruption with a headset")
    args=parser.parse_args()
    interruptions=args.interrupt
    if args.test:
        import unittest
        unittest.main(module="test_sahayak",argv=["tests"],verbosity=2)
    import uvicorn
    lang,text_only=args.lang,args.text
    print("Persistent local records:",path)
    new_agent()
    if not text_only:
        from faster_whisper import WhisperModel
        from piper_tts import SynthesisConfig
        from ollama import Client
        chat=Client(timeout=8).chat
        print("Preparing Swift and Piper…")
        model=WhisperModel(pipeline.SWIFT,device="cpu",compute_type="int8")
        voice=pipeline.load(lang)
        config=SynthesisConfig(length_scale=1.0 if lang=="en" else .90,sentence_silence=.15)
        synthesize(new_agent().greeting())
        # Warm the recognizer before the first caller speaks.
        import numpy as np
        pipeline.decode(model,np.zeros(pipeline.RATE,dtype=np.float32),"en")
    with ThreadPoolExecutor(max_workers=1) as pool:
        uvicorn.run(app,host="127.0.0.1",port=8000)
