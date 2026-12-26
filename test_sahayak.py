import unittest, tempfile, asyncio
from datetime import datetime, date
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import patch
from service import Agent
from when import parse,clean

class Conversations(unittest.TestCase):
    def setUp(self):
        f=tempfile.TemporaryDirectory()
        self.addCleanup(f.cleanup)
        self.path=Path(f.name)/"demo.db"
        self.now=datetime(2026,12,26,8)
        self.a=self.new()
    def new(self):return Agent(self.path,"Example","Honda City",account="test",now=lambda:self.now)
    def say(self,s):return self.a.handle(s)[0]
    def commit(self,s):
        answer=self.say(s)
        self.assertTrue(self.a.pending,(s,answer))
        return self.a.confirm(self.a.pending[0])
    def book(self):
        return self.commit("Book my car service tomorrow at ten AM.")
    def test_greeting(self):
        self.assertIn("Sahayak",self.a.greeting())
        self.assertIn("Sahayak",self.say("hello"))
        self.assertTrue(self.a.handle("Ok, good bye have a nice day.")[1])
    def test_scope(self):
        for x in ("How's the weather today?", "Tell me a joke.", "Who is India's president?", "Book a flight tomorrow at 11AM","What is machine learning?"):
            self.assertIn("only help",self.say(x),x)
            self.assertFalse(self.a.pending)
    def test_draft_interruption(self):
        self.say("I would like to book a car service")
        self.say("Weather today?")
        self.say("How much does servicing cost?")
        self.say("tomorrow")
        self.assertIn("token ID is 1",self.commit("four PM"))
    def test_restart(self):
        self.assertIn("confirmed",self.book())
        self.a=self.new()
        self.assertIn("27 December",self.say("What is the status of booking number 1?"))
        self.assertIn("token ID is still 1",self.commit("Move token 1 to next Friday at 4 PM"))
        self.a=self.new()
        self.assertIn("rescheduled",self.say("show my booking history"))
        self.assertIn("cancelled",self.commit("cancel token 1"))
        self.assertIn("cancelled",self.new().handle("status of token 1")[0])
        self.assertEqual(len(self.new().history()),3)
    def test_calendar(self):
        for t,expected in [
          ("dayaftertom","2026-12-28"),("yesterday","2026-12-25"),("day before yesterday","2026-12-24"),
          ("next Friday","2027-01-01"),("in three days","2026-12-29"),("2 days ago","2026-12-24"),
          ("Friday 1st January 2027","2027-01-01"),("28/12/2026","2026-12-28"),("2028-02-29","2028-02-29"),
          ("day after tomorrow 28 December 20 26","2026-12-28"),("January twenty fifth 2027","2027-01-25"),
          ("twenty eighth of December 2026","2026-12-28")]:
            with self.subTest(t=t):self.assertEqual(parse(clean(t),self.now.date())[0],expected)
    def test_past(self):
        self.book()
        self.now=datetime(2026,12,28,8)
        self.assertIn("Token ID 1", self.say("What was my booking yesterday?"))
        self.assertIn("Token ID 1", self.say("What did I book 2 days ago?"))
        self.assertIn("passed", self.say("Book my service yesterday at 4 PM"))
        self.assertFalse(self.a.pending)
    def test_booking_details(self):
        self.assertIn("2:30 PM",self.commit("Schedule my car service on 15 March 2028 at 2:30 pm"))
        self.assertIn("2028",self.commit("Book a service on 29/02/2028 at 16:00"))
    def test_invalid(self):
        for t in ("31 February 2028","tomorrow 28 December 2026", "tomorrow at 3 PM or 4 PM","yesterday","tomorrow at 8 am","tomorrow at 6 pm","tomorrow at 10PMAM","today at 27:00"):
            self.say("book my car service "+t)
            self.assertFalse(self.a.pending,t)
    def test_hinglish(self):
        self.assertIn("10 AM",self.commit("Mujhe kal subah das baje gaadi ki servicing karvaani hai"))
        self.assertIn("price",self.say("Meri booking cancel mat karna sirph price batao"))
        self.assertIn("4 PM",self.commit("Meri booking kal shaam chaar baje reschedule kar do"))
        self.assertIn("cancelled",self.commit("Meri appointment cancel kar do"))
    def test_move_followup(self):
        self.book()
        self.assertIn("time",self.say("I want to move my existing appointment to tomorrow"))
        self.assertIn("4 PM",self.commit("4PM"))
    def test_multiple(self):
        self.book()
        self.commit("Book a service tomorrow at 11 AM")
        self.assertIn("Which", self.say("I want to cancel my appointment for tomorrow."))
        self.assertIn("ID was 1",self.commit("10 AM"))
        self.assertEqual(self.a.active()[0]["token"],2)
    def test_select(self):
        self.book()
        self.commit("Book my service tomorrow at 2 PM")
        self.say("move my appointment to friday at 3 pm")
        self.assertIn("still 2",self.commit("token two"))
    def test_no_side_effects(self):
        self.book()
        for s in ("Don't cancel my visit","Cancerate.","I already moved my appointment yesterday","I booked a service yesterday","cancel mat karna","Meri booking cancel mat karna sirf price batao","How can I cancel?","confirm cancel 1"):
            self.say(s)
            self.assertFalse(self.a.pending,s)
        self.say("Cancel my appointment")
        self.a.confirm("confirm cancel 2")
        self.assertEqual(len(self.a.active()),1)
    def test_availability(self):
        self.assertIn("available",self.say("Is tomorrow at noon free?"))
        self.assertIn("12 PM",self.commit("book it"))
        self.assertIn("taken",self.say("Book a service tomorrow at noon"))
        self.assertIn("2 PM",self.commit("Try 2PM instead"))
    def test_conflict(self):
        second=self.new()
        second.handle("Book my car service tomorrow at ten AM")
        self.book()
        self.assertIn("changed",second.confirm("confirm book"))
        self.assertEqual(len(second.history()),1)
    def test_stale(self):
        self.book()
        b=self.new()
        b.handle("cancel token 1")
        self.commit("move token 1 to Friday at 2PM")
        self.assertIn("changed",b.confirm("confirm cancel 1"))
        self.assertEqual(len(b.active()),1)
    def test_no_other_profile(self):
        self.book()
        b=Agent(self.path,name="Rohit",car="Honda City",account="other",now=lambda:self.now)
        self.assertFalse(b.history())
        b.handle("cancel token 1")
        self.assertFalse(b.pending)
    def test_fallback(self):
        for label in ["cancel","move","book nonsense","other"]:
            self.a.handle("My car is blue",lambda **kw:Obj(message=Obj(content=label)))
            self.assertFalse(self.a.pending)
    def test_voice_flow(self):
        import sahayak as app
        async def check():
            msgs=[]
            async def publish(data,**kw):
                if call.nonce:
                    valid=dict(id=call.nonce,typed="confirm book")
                    call.accept("wrong",valid)
                    call.accept("chrome",dict(valid,id="old"))
                    self.assertFalse(call.choice.done())
                    call.accept("chrome",valid)
            async def speak(s,*args):msgs.append(s)
            with patch.object(app,"new_agent",self.new),patch.object(app,"listen",side_effect=[
                 ("book my service tomorrow at 10 am",0,0,0),("goodbye",0,0,0)]),patch.object(app,"pool",None,create=True),patch.object(app,"model",None,create=True):
                call=app.Call(Obj(local_participant=Obj(publish_data=publish)),"chrome",None)
                call.speak=speak
                await asyncio.wait_for(call.dialogue(),3)
                self.assertIn("Sahayak",msgs[0])
                self.assertIn("token ID is 1",msgs[2])
                self.assertEqual(len(self.new().history()),1)
        asyncio.run(check())
    def test_token_recall(self):
        self.book()
        self.assertIn("Token ID 1",self.say("What is my token ID?"))
        self.assertIn("Token ID 1",self.say("What is my next appointment?"))
        self.assertIn("10 AM",self.say("What was my last booking?"))
    def test_future_hours(self):
        self.assertIn("9 AM",self.say("What are your working hours?"))
        self.assertIn("10:30 AM",self.commit("May I book my service day after tomorrow 28 December 20 26 at 10.30 AM?"))
    def test_spoken_token(self):
        self.book()
        self.assertIn("still 1",self.commit("Please reschedule my booking ID one to 28 December 2026 at 4 pm"))
        self.assertIn("4 PM",self.say("Show booking number one"))
    def test_service_information(self):
        self.assertIn("filters",self.say("What does a car service include?"))
        self.assertIn("price list",self.say("What are service charges?"))
        self.assertIn("only help",self.say("Who won the cricket match?"))
    def test_past_vs_history(self):
        self.book()
        self.now=datetime(2026,12,27,9)
        self.assertIn("Token ID 1",self.say("What did I book yesterday?"))
        self.assertIn("couldn't find",self.say("What was my appointment yesterday?"))
        self.assertIn("passed",self.say("Book me yesterday at 4 PM"))
    def test_contradiction(self):
        self.say("Book a service tomorrow 28 December 20 26 at 2 PM")
        self.assertFalse(self.a.pending)
        self.assertFalse(self.a.history())
    def test_hindi_voice(self):
        h=Agent(self.path,"Example","Honda City",account="test",lang="hi",now=lambda:self.now)
        self.assertIn("सहायक",h.greeting())
        h.handle("Mujhe kal subah das baje service karani hai")
        self.assertIn("टोकन नंबर 1",h.confirm("confirm book"))
    def test_voice_startup(self):
        """Run model preparation and WAV conversion without model downloads."""
        import audio,sys
        class Voice:
            @staticmethod
            def load(model, config_path, use_cuda):
                assert config_path==model+".json" and not use_cuda
                return Voice()
            def synthesize_wav(self,text,wav,syn_config):
                wav.setparams((1,2,22050,0,"NONE",""))
                wav.writeframes(bytes(4410))
        with patch.dict(sys.modules,{"piper_tts":Obj(PiperVoice=Voice),
                "huggingface_hub":Obj(hf_hub_download=lambda repo,filename:filename)}):
            for lang in ("en","hi"):
                voice=audio.load(lang)
                data,duration,elapsed=audio.render(voice,"Test",None)
                self.assertAlmostEqual(duration,.1)
                self.assertEqual(len(list(audio.frames(audio.convert(data)))),5)

    def test_natural_farewell(self):
        for line in ("No, thank you. Bye bye.", "No thanks, goodbye!", "Ji, shukriya. Alvida.",
                     "Okay, that's all. Bye, have a nice day.", "Good bye, bye.", "Please end this call."):
            self.assertTrue(self.a.handle(line)[1],line)

    def test_mixed_farewells(self):
        for line in ("Don't say goodbye.", "Before I say bye, what is my booking ID?",
                     "No thanks, how much is servicing?", "Goodbye, book my car service tomorrow at 9 AM."):
            self.assertFalse(self.new().handle(line)[1],line)
        self.assertIn("welcome",self.say("No, thank you."))
        self.assertIn("price list",self.say("Ok, thank you. Apart from this, I want to know about the car servicing price."))

from reception import Reception
class Desk(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'test.sqlite3'
        self.new=lambda:Reception(self.path,now=lambda:datetime(2026,12,26,8))
        self.a=self.new()
    def turn(self,s):return self.a.handle(s)[0]
    def identify(self):
        self.turn("Naina Patel")
        self.turn("Amaze")
        self.turn("yes")
        self.assertTrue(self.a.ready)
    def saved(self):
        self.identify()
        self.turn("Book my service tomorrow at 10 am")
        self.assertIn("token ID is 1",self.a.confirm("confirm book"))
    def test_exact_caller(self):
        self.turn("Aayashaah, myself tapas gupta and I want to book my car service appointment for my car Honda City at tomorrow 9AM.")
        self.assertEqual((self.a.name,self.a.car),("Tapas Gupta","Honda City"))
        self.assertIsNone(self.a.pending)
        self.assertIn("9 AM",self.turn("yes"))
        self.assertFalse(self.a.rows())
        self.assertIn("return code",self.a.confirm("confirm book"))
    def test_new_caller(self):
        self.assertIn("name",self.a.greeting())
        self.assertFalse(self.a.name or self.a.car)
        self.identify()
        self.assertEqual(self.a.car,"Honda Amaze")
    def test_custom_model(self):
        self.turn("My name is Mira")
        self.turn("Honda N-Box")
        self.assertEqual(self.a.car.lower(),"honda n-box")
    def test_brand(self):
        self.turn("Raman")
        self.turn("Toyota Fortuner")
        self.turn("yes")
        self.assertFalse(self.a.ready or self.a.car)
        self.turn("Honda Civic")
        self.turn("yes")
        self.turn("book my Toyota tomorrow at 11 am")
        self.assertFalse(self.a.pending)
    def test_correction(self):
        self.turn("My name is Riya")
        self.turn("Honda Jazz")
        self.turn("My name is Priya")
        self.turn("Honda Elevate")
        self.turn("yes")
        self.assertEqual((self.a.name,self.a.car),("Priya","Honda Elevate"))
    def test_early_booking(self):
        self.turn("Book my service day after tomorrow at 4 pm")
        self.identify()
        self.assertEqual(self.a.pending[3],"2026-12-28 16:00")
    def test_am(self):
        self.turn("Hi, I am Noor and I would like to book a service for my Honda CR-V next Friday at 11 am")
        self.assertIn("11 AM",self.turn("yes"))
    def test_hinglish(self):
        self.turn("Mera naam Amar hai")
        self.turn("Meri gaadi Honda City hai")
        self.turn("haan")
        self.assertIn("10 AM",self.turn("Mujhe kal subah das baje gaadi ki servicing karvaani hai"))
    def test_same_name(self):
        self.saved()
        original=self.a
        self.a=self.new()
        self.identify()
        self.assertFalse(self.a.history() or self.a.rows())
        self.turn("Cancel token 1")
        self.assertFalse(self.a.pending)
        self.assertFalse(self.a.restore("1"))
        self.assertTrue(self.a.restore(original.account))
        self.assertTrue(self.a.history())
        self.assertIn("token ID 1",self.turn("Cancel token 1"))
    def test_old(self):
        import sqlite3,legacy,service
        from contextlib import closing
        old=self.path.with_name("old.db")
        with closing(sqlite3.connect(old)) as db,db:
            db.executescript(service.SCHEMA)
            db.execute("INSERT INTO visits(owner,car,slot,state) VALUES('Sam','Honda City','2026-12-30 10:00','confirmed')")
        a=Reception(old)
        self.assertFalse(a.rows())
        code=legacy.migrate(old)[0][2]
        self.assertEqual(legacy.migrate(old)[0][2],code)
        self.assertTrue(a.restore(code))
        self.assertEqual(a.rows()[0]["token"],1)
    def test_web(self):
        import sahayak as app
        from fastapi.testclient import TestClient
        with patch.object(app,'new_agent',self.new),TestClient(app.app,base_url="http://127.0.0.1:8000",headers={"origin":"http://127.0.0.1:8000"}) as c:
            def post(url,**kw):
                r=c.post('/'+url,json=kw)
                self.assertEqual(r.status_code,200,r.text)
                return r.json()
            k=""
            for s in ["Alice","Honda Jazz","yes","book my service tomorrow at 11 am"]:
                x=post("message",session=k,text=s)
                k=x["session"]
            post("message",session=k,id=x["id"],typed="confirm book")
            code=post("records",session=k)["code"]
            self.assertTrue(code)
            self.assertFalse(post("records")["bookings"])
            k2=post("restore",code=code)["session"]
            self.assertEqual(post("records",session=k2)["bookings"][0]["token"],1)
            post("message",session=k2,text="Bye")
            self.assertFalse(post("records",session=k2)["bookings"])
    def test_voice_desk(self):
        import sahayak as app
        async def check():
            states=[]
            async def publish(data,**kw):
                self.assertEqual(kw['destination_identities'],['customer-private'])
                if call.nonce:call.accept('peer',dict(id=call.nonce,typed='confirm book'))
            async def speak(text,*args):states.append(text)
            lines=['My name is Noor','Honda Elevate','yes book tomorrow at 11 AM','No thank you. Bye bye.']
            with patch.object(app,"listen",side_effect=[(s,0,0,0) for s in lines]),patch.object(app,"pool",None,create=True),patch.object(app,"model",None,create=True):
                call=app.Call(Obj(local_participant=Obj(publish_data=publish)),'peer',None,self.a,'customer-private')
                call.speak=speak
                await asyncio.wait_for(call.dialogue(),3)
            self.assertIn('name',states[0])
            self.assertIn('token ID is 1',states[-2])
            self.assertIn('Goodbye',states[-1])
            self.assertEqual(self.a.rows()[0]['owner'],'Noor')
        asyncio.run(check())
    def test_unknown(self):
        self.turn("Namaste sahaayak, myself raahul sharma.")
        for s in ["Honda any way","Paanda anyway","Honda Imaginary","yes"]:
            self.turn(s)
            self.assertFalse(self.a.ready or self.a.car)
        self.turn("Honda amiz")
        self.assertEqual(self.a.car,"Honda Amaze")
        self.assertFalse(self.a.ready)
    def test_repair(self):
        self.turn("Rahul Sharma")
        for s in ["Model","Rome model","No, it's wrong model.","Wrong model","my model is incorrect"]:
            self.turn("Honda Amaze")
            self.turn(s)
            self.assertEqual(self.a.car,"",s)
            self.assertEqual(self.a.name,"Rahul Sharma")
        self.turn("E L E V A T E")
        self.assertEqual(self.a.car,"Honda Elevate")
    def test_catalog(self):
        from reception import MODELS
        self.turn("Neha")
        for m in MODELS:
            self.a.pick_model(m)
            self.assertEqual(self.a.car,"Honda "+m)
        with self.assertRaises(ValueError):self.a.pick_model("Any Way")
    def test_types(self):
        self.identify()
        self.assertIn("brakes",self.turn("What kind of servicing do you provide?"))
    def test_retry(self):
        import audio,numpy as np
        calls=[]
        def tx(x,**kw):
            calls.append(kw)
            return [Obj(text="Honda any way" if len(calls)==1 else "Honda Elevate")],None
        text,_=audio.decode(Obj(transcribe=tx),np.zeros(16000),"en",True)
        self.assertEqual(text,"Honda Elevate")
        self.assertEqual(len(calls),2)
        self.assertFalse(calls[1]["vad_filter"])
    def test_picker_voice(self):
        import sahayak as app
        async def check():
            self.turn("Mira")
            async def publish(data,**kw):
                if call.pick_id and not call.bot.car:
                    packet=dict(pick=call.pick_id,model="Elevate")
                    call.accept("other",packet)
                    self.assertIsNone(call.picked)
                    call.accept("peer",packet)
            async def speak(text,*args):pass
            with patch.object(app,"listen",side_effect=[None,("yes",0,0,0),("bye",0,0,0)]),patch.object(app,"pool",None,create=True),patch.object(app,"model",None,create=True):
                call=app.Call(Obj(local_participant=Obj(publish_data=publish)),'peer',None,self.a)
                call.speak=speak
                await asyncio.wait_for(call.dialogue(),3)
                self.assertTrue(self.a.ready)
                self.assertEqual(self.a.car,"Honda Elevate")
        asyncio.run(check())
    def test_correction_saved(self):
        from correct_model import correct
        self.saved()
        old=self.a.rows()[0]
        self.assertFalse(correct(self.a,1,"Elevate",lambda m:False))
        self.assertTrue(correct(self.a,1,"Elevate",lambda m:True))
        b=self.new()
        self.assertTrue(b.restore(self.a.account))
        self.assertEqual(b.car,"Honda Elevate")
        self.assertEqual(b.rows()[0]["slot"],old["slot"])
        self.assertEqual(b.rows()[0]["token"],1)
    def test_rashmi(self):
        self.turn("Hello sir, I am myself rashmi from jammoo.")
        self.assertEqual(self.a.name,"Rashmi")
        self.turn("My model is Honda Jazz.")
        self.turn("Yes.")
        self.assertIn("close",self.turn("Actually I want to make my car servicing appointment for tomorrow 10PM, if possible."))
        self.assertIn("more than one",self.turn("5 35PM, 05 30PM."))
        self.assertFalse(self.a.pending)
        self.assertIn("5:45 PM",self.turn("5 45PM."))
        self.assertEqual(self.a.pending[3],"2026-12-27 17:45")
        self.assertIn("welcome",self.a.confirm("confirm book") + self.turn("Ok bhai ok bhai, thank you."))
        self.assertIn("price list",self.turn("Thanks bhai, what's the service price?"))
    def test_intro_boundaries(self):
        from reception import name_from
        for s,name in [("I'm myself Asha Patel from Mumbai","Asha Patel"),("My name is Anu Singh calling from Delhi","Anu Singh"),("Nisha Rao based in Pune","Nisha Rao"),("Myself Deepak from Jammu","Deepak")]:
            self.assertEqual(name_from(clean(s),True),name)
    def test_split_minutes(self):
        for s in ["5 45PM","05 45 p.m.","five 45 PM","five forty five PM","5:45 pm"]:
            self.assertEqual(parse(clean(s),datetime.now().date())[1],"17:45",s)
        for s in ["5 70PM","5 35PM 05 30PM","I PM"]:
            with self.assertRaises(ValueError):parse(clean(s),datetime.now().date())
    def test_manual_name(self):
        self.turn("My name is Rashmee")
        self.turn("Honda City")
        self.a.pick_name("Rashmi Gupta")
        self.assertEqual(self.a.car,"Honda City")
        self.assertEqual(self.a.name,"Rashmi Gupta")
        self.turn("yes")
        with self.assertRaises(ValueError):self.a.pick_name("Another caller")
    def test_two_slots(self):
        self.turn("Rashmi Gupta")
        self.turn("Honda Legend")
        self.turn("Yes, it is right.")
        self.assertTrue(self.a.ready)
        reply=self.turn("I was thinking to make my servicing on my car tomorrow at 02.15PM or 02.45PM either of the slot available.")
        self.assertIn("2:15 PM",reply)
        self.assertIn("2:45 PM",reply)
        self.assertFalse(self.a.pending)
        self.assertIn("2:05 PM",self.turn("02.05 PM."))
        self.turn("Take a slot for this time.")
        self.assertEqual(self.a.pending[3],"2026-12-27 14:05")
        self.assertFalse(self.a.rows())
    def test_interruption(self):
        import sahayak as app
        from playback import SpeechGate
        async def run():
            clears=[]
            call=app.Call(None,'peer',Obj(clear_queue=lambda:clears.append(True)),self.a)
            async def fake(*args):
                call.gate=SpeechGate(Obj(is_speech=lambda data,rate:bool(data[0])))
                await asyncio.sleep(10)
            call.play=fake
            task=asyncio.create_task(call.speak('hello'))
            while call.gate is None:await asyncio.sleep(0)
            for _ in range(15):call.incoming(bytes(320),1)
            for _ in range(15):call.incoming(bytes([1])*320,2)
            self.assertFalse(clears)
            call.incoming(bytes([1])*320,3)
            call.incoming(bytes([1])*640,4)
            await task
            self.assertEqual(clears,[True])
            self.assertGreaterEqual(call.q.qsize(),16)
            self.assertEqual(call.timing.interruptions,1)
        asyncio.run(asyncio.wait_for(run(),2))
    def test_timing(self):
        from playback import Timing
        x=Timing(self.path.with_suffix('.csv'))
        x.record(0,.8,1,1,1.4,1.5)
        x.record(0,.8,1,1,1.4,2.5)
        self.assertIn("median 2.00s | p95 2.50s",x.summary())
        self.assertEqual(len(x.path.read_text().splitlines()),3)
