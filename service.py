"""Local multi-profile booking service. Only confirm() can commit a change."""
import re
import sqlite3
from contextlib import closing
from datetime import datetime, date, timedelta
from when import clean, parse, numbers

SCHEMA="""
CREATE TABLE IF NOT EXISTS visits(
 token INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT, car TEXT, slot TEXT,
 state TEXT, version INTEGER DEFAULT 1);
CREATE UNIQUE INDEX IF NOT EXISTS one_start ON visits(slot) WHERE state='confirmed';
CREATE TABLE IF NOT EXISTS events(
 seq INTEGER PRIMARY KEY, token INTEGER, action TEXT, before_slot TEXT, slot TEXT, happened TEXT);
"""
def fmt(slot,hi=False):
    d=datetime.fromisoformat(slot)
    h=d.hour%12 or 12
    tm=str(h)+(f":{d.minute:02d}" if d.minute else "")
    if hi:
        month="जनवरी फरवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split()[d.month-1]
        return f"{d.day} {month} {d.year}, "+("सुबह " if d.hour<12 else "दोपहर " if d.hour<16 else "शाम ")+tm+" बजे"
    return f"{d.day} {d:%B %Y} at {tm} "+("AM" if d.hour<12 else "PM")

def pick_id(s):
    found=[]
    def remove(m):
        n=numbers.get(m[1],m[1])
        if not str(n).isdigit() or not 0<int(n)<2**63: raise ValueError("Please repeat the numeric booking ID.")
        found.append(int(n))
        return " "
    s=re.sub(r"(?:\b(?:booking|appointment|token)(?: (?:id|number|no\.?))?(?: is)?\s*#?\s*|#)(\d+|"+"|".join(numbers)+r")\b(?!\s*(?:am|pm|:|baje|/|-|january|february|march|april|may|june|july|august|september|october|november|december))",remove,s)
    if len(set(found))>1: raise ValueError("Please give one booking ID at a time.")
    return (found[0] if found else None," ".join(s.split()))

# Match complete social turns so a goodbye inside a question never ends a call.
def social_turn(text):
    words = " ".join(re.findall(r"[\w']+", text))
    farewell = r"(?:good ?bye|bye|alvida|exit|quit|hang up|end (?:the |this )?call|call band kar do)"
    polite = r"(?:no|nope|no more|nothing else|that's all|that is all|i'm done|all done|bas|nahi|nahin|theek hai|ok|okay|thanks|thank you|thanks a lot|thank you so much|ji|shukriya|dhanyava+d|please|sahayak|friend|buddy|bro|sir|take care|have a (?:nice|good|great) day)"
    if re.fullmatch(rf"(?:{polite} )*{farewell}(?: (?:{polite}|{farewell}))*", words):
        return "bye"
    if re.fullmatch(r"(?:no|nope|nothing else|that's all|nahi|nahin|bas)(?: ji)? (?:thank you|thanks|shukriya|dhanyava+d)(?: so much| ji)?",words):
        return "decline"
    return None


class Agent:
    def __init__(self,path,name,car,lang="en",now=datetime.now,*,account):
        self.account=account
        self.path,self.name,self.car,self.hi,self.now=path,name,car,lang=="hi",now
        self.pending=self.draft=self.focus=None
        self.last=""
        with closing(self.db()) as db, db:
            db.executescript(SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            if 'account' not in {r[1] for r in db.execute('PRAGMA table_info(visits)')}:
                db.execute("ALTER TABLE visits ADD COLUMN account TEXT")
            db.execute("CREATE TABLE IF NOT EXISTS profiles(account TEXT PRIMARY KEY, name TEXT, car TEXT)")

    def db(self):
        db=sqlite3.connect(self.path,timeout=4)
        db.row_factory=sqlite3.Row
        return db

    def t(self,en,hi): return hi if self.hi else en
    def show(self,slot): return fmt(slot,self.hi)
    def greeting(self):
        return self.t("Hello, I'm Sahayak, your car service assistant. How may I help you today?",
                      "नमस्ते, मैं सहायक हूँ। गाड़ी की सर्विस के लिए मैं आपकी क्या मदद कर सकती हूँ?")
    def scope(self):
        return self.t("I can only help with car servicing. Would you like to check a slot, manage a booking or ask about service?",
                      "मैं सिर्फ गाड़ी की सर्विस से जुड़े सवालों में मदद कर सकती हूँ। क्या आपको बुकिंग करनी है?")
    def rows(self):
        with closing(self.db()) as db:
            return db.execute("SELECT * FROM visits WHERE owner=? AND car=? AND account=? ORDER BY slot",(self.name,self.car,self.account)).fetchall()
    def history(self):
        with closing(self.db()) as db:
            return db.execute("""SELECT e.* FROM events e JOIN visits v ON v.token=e.token
                WHERE v.owner=? AND v.car=? AND v.account=? ORDER BY seq DESC""",(self.name,self.car,self.account)).fetchall()
    def is_free(self,slot):
        with closing(self.db()) as db:
            return not db.execute("SELECT 1 FROM visits WHERE slot=? AND state='confirmed'",(slot,)).fetchone()
    def active(self):
        return [r for r in self.rows() if r['state']=='confirmed' and datetime.fromisoformat(r['slot'])>self.now()]
    def describe(self,r):
        state=r['state']
        if state=='confirmed' and datetime.fromisoformat(r['slot'])<=self.now(): state='past'
        return self.t(f"Token ID {r['token']}, {state}, {self.show(r['slot'])}.",
                      f"टोकन नंबर {r['token']}, "+dict(confirmed="पुष्ट",cancelled="रद्द",past="पुरानी बुकिंग")[state]+", "+self.show(r['slot'])+"।")
    def confirm(self,typed):
        pending,self.pending=self.pending,None
        if not pending or typed.strip().lower()!=pending[0]:
            return self.t("Nothing changed.","कोई बदलाव नहीं हुआ।")
        _,action,old,slot=pending
        when=self.show(slot)
        stale=self.t("The booking or slot has changed. Please check again.","बुकिंग या समय बदल गया है। दोबारा जाँच करें।")
        try:
            with closing(self.db()) as db,db:
                db.execute("BEGIN IMMEDIATE")
                now=self.now()
                if datetime.fromisoformat(slot)<=now or (old and datetime.fromisoformat(old['slot'])<=now): return stale
                if action=="book":
                    if not (self.account and self.name and self.car):return stale
                    db.execute("INSERT OR IGNORE INTO profiles VALUES(?,?,?)",(self.account,self.name,self.car))
                    token=db.execute("INSERT INTO visits(owner,car,slot,state,account) VALUES(?,?,?,'confirmed',?)",(self.name,self.car,slot,self.account)).lastrowid
                else:
                    token=old["token"]
                    change=db.execute("""UPDATE visits SET slot=?,state=?,version=version+1
                       WHERE token=? AND version=? AND owner=? AND car=? AND account=? AND state='confirmed'""",
                       (slot,'cancelled' if action=='cancel' else 'confirmed',token,old['version'],self.name,self.car,self.account))
                    if not change.rowcount:return stale
                db.execute("INSERT INTO events(token,action,before_slot,slot,happened) VALUES(?,?,?,?,?)",
                           (token,action,old["slot"] if old else None,slot,now.isoformat(timespec="seconds")))
        except sqlite3.IntegrityError:return stale
        self.focus=token
        if action=="book":
            return self.t(f"Your {self.car} service is confirmed for {when}. Your booking token ID is {token}.",
                          f"आपकी सर्विस {when} के लिए पक्की हो गई है। आपका टोकन नंबर {token} है।")
        if action=="cancel":
            return self.t(f"Your appointment for {when} has been cancelled. Your booking token ID was {token}.",
                          f"{when} की बुकिंग रद्द हो गई। आपका टोकन नंबर {token} था।")
        return self.t(f"Your service has been rescheduled to {when}. Your booking token ID is still {token}.",
                      f"आपकी सर्विस का नया समय {when} है। आपका टोकन नंबर {token} ही है।")

    def preview(self,action,row,slot):
        self.draft=None
        token=row['token'] if row else None
        phrase="confirm "+action+(f" {token}" if token else "")
        self.pending=(phrase,action,row,slot)
        when=self.show(slot)
        if action=='book':
            return self.t(f"{self.name}, shall I book your {self.car} service for {when}?", f"{self.name}, क्या {when} के लिए आपकी {self.car} की सर्विस बुक कर दूँ?")
        if action=='cancel':
            return self.t(f"Cancel the appointment for {when}, token ID {token}?",f"क्या {when} वाली बुकिंग, टोकन नंबर {token}, रद्द कर दूँ?")
        return self.t(f"Reschedule token ID {token} from {self.show(row['slot'])} to {when}?",
                      f"टोकन नंबर {token} का समय {self.show(row['slot'])} से बदलकर {when} कर दूँ?")

    def status(self,token,day,tm,history=False,action_day=False):
        if history:
            items=[e for e in self.history() if (not token or e['token']==token)
                   and (not day or (e['happened'] if action_day else e['slot']).startswith(day))
                   and (not tm or e['slot'].endswith(tm))]
            lines=[]
            for e in items[:3]:
                label={'book':'booked','move':'rescheduled','cancel':'cancelled'}[e['action']]
                value=self.show(e['slot'])
                if e['action']=='move': value=self.show(e['before_slot'])+self.t(" to "," से ")+value
                lines.append(self.t(f"Token ID {e['token']}, {label}, {value}.",
                    f"टोकन नंबर {e['token']}, "+dict(book="बुकिंग",move="समय बदला",cancel="रद्द")[e['action']]+", "+value+"।"))
        else:
            items=[r for r in (self.rows() if token or day else self.active())
                   if (not token or token==r['token']) and (not day or r['slot'].startswith(day)) and (not tm or r['slot'].endswith(tm))]
            lines=[self.describe(r) for r in items[:3]]
        if not items:
            return self.t("I couldn't find a matching booking in your local records.","आपके रिकॉर्ड में ऐसी कोई बुकिंग नहीं मिली।")
        if len(items)==1: self.focus=items[0]['token']
        return (self.t("Here are three matches. ","तीन रिकॉर्ड। ") if len(items)>3 else "")+" ".join(lines)

    def slots(self,day):
        return [f"{day} {h:02d}:00" for h in range(9,18)
                if datetime.fromisoformat(f"{day} {h:02d}:00")>self.now() and self.is_free(f"{day} {h:02d}:00")]

    def booking(self,action,day,tm,old=None):
        self.draft=dict(action=action,day=day,tm=tm,old=old)
        if not day:return self.t("Which date would you prefer?","आपको किस तारीख की बुकिंग चाहिए?")
        if day<self.now().date().isoformat():
            self.draft["day"]=None
            return self.t("That date has passed. Please choose today or a future date.","वह तारीख निकल चुकी है। आज या आगे की तारीख बताइए।")
        if not tm:
            if action=="free":
                options=self.slots(day)
                if not options:return self.t("No whole-hour options remain. Try a different date or a specific time.","कोई पूरा घंटा उपलब्ध नहीं है। दूसरा समय बताइए।")
                return self.t("Some available starts are ","कुछ उपलब्ध समय हैं ")+", ".join(self.show(s) for s in options[:3])+"."
            return self.t("What time would suit you? Please include AM or PM.","कितने बजे? सुबह या शाम भी बताइए।")
        slot=day+" "+tm
        self.draft["tm"]=None
        if not "09:00"<=tm<"18:00":
            return self.t("We open at 9 AM and close at 6 PM. Please choose a start before closing.","हम सुबह नौ से शाम छह बजे तक खुले हैं। दूसरा समय बताइए।")
        if datetime.fromisoformat(slot)<=self.now():return self.t("That time has passed. Please choose a later time.","वह समय निकल चुका है। दूसरा समय बताइए।")
        if old and old['slot']==slot:return self.t("That's already your appointment time.","यही आपकी मौजूदा बुकिंग का समय है।")
        if not self.is_free(slot):
            options=sorted(self.slots(day),key=lambda s:abs((datetime.fromisoformat(s)-datetime.fromisoformat(slot)).total_seconds()))
            return self.t("That slot is taken. ","वह समय बुक है। ")+(self.t("How about ","क्या यह समय ठीक है, ")+self.show(options[0])+"?" if options else self.t("Please try another day.","दूसरी तारीख बताइए।"))
        if action=="free":
            self.draft=dict(action="offer",day=day,tm=tm,old=None)
            return self.t(f"{self.show(slot)} is available. Say book it for a preview.",f"{self.show(slot)} उपलब्ध है। बुक करने के लिए बुक करो कहिए।")
        return self.preview(action,old,slot)

    def handle(self,raw,chat=None):
        if self.pending: return self.t("Review or discard the current change first.","पहले बदलाव की पुष्टि करें या उसे छोड़ें।"),False
        try: reply=self.respond(clean(raw),chat)
        except ValueError as err:
            self.pending=None
            reply=self.t(str(err),"कृपया एक सही तारीख और समय फिर से बताइए।")
        if reply is None:return self.t("Thank you for calling Sahayak. Goodbye!","धन्यवाद। आपका दिन शुभ हो।"),True
        self.last=reply
        return reply,False

    def respond(self,s,chat):
        has=lambda pattern: bool(re.search(r"\b(?:"+pattern+r")\b",s))
        social=social_turn(s)
        if social=="bye":return None
        if social=="decline":
            self.draft=None
            return self.t("You're welcome. I'm here if you need anything else.","आपका स्वागत है। कोई और मदद चाहिए तो बताइए।")
        if re.fullmatch(r"(?:(?:hello|hi|hey|namaste|namaskar|sahayak|ji|good morning|good evening|good afternoon) ?)+",s) or has("who are you|your name|what can you do|kaun ho"):return self.greeting()
        if re.fullmatch(r"(?:ok |ji )?(?:thanks|thank you|dhanyavaad|shukriya)(?: so much| ji)?",s): return self.t("You're welcome. Anything else about your car service?","आपका स्वागत है। और कोई मदद चाहिए?")
        if s in ("repeat","say that again","repeat that","phir se bolo"):return self.last or self.greeting()
        if s in ("reset","start over","never mind","nevermind","rehne do","leave it","forget it","no","stop"):
            self.draft=self.focus=None
            return self.t("I've cleared the request. Your saved bookings are unchanged.","अनुरोध हटा दिया। बुकिंग में बदलाव नहीं हुआ।")
        if has("what is|what.s|who is|who.s|where is|tell me about|show me|how is|how.s|can you tell me|give me") and not has("car|auto|gaadi|gadi|service|servicing|charge|charges|price|appointment|booking|bookings|appointments|open|close|slot|slots|availability|available|model|vehicle|my name|your name|token|history|records|date|day|today|tomorrow|yesterday|hours|timings|time|estimate|cost|book|booked|workshop|garage"):
            return self.scope()
        if has("weather|mausam|cricket|joke|movie|president|politics|recipe|football|capital of|news|temperature outside|stock market|song|poem|prime minister"):return self.scope()
        if has("what day|which day|what date|what is the date|what is today|today.s date|what was yesterday|what is tomorrow") and not has("booking|appointment|service|slot|available|free|book"):
            day,_=parse(s,self.now().date())
            d=date.fromisoformat(day) if day else self.now().date()
            return self.t(f"{d:%A}, {d.day} {d:%B %Y}.",self.show(d.isoformat()+" 09:00").split(",")[0])
        if has("my name|my car model|which car do i|mera naam|meri gaadi ka model"):
            return self.t(f"This profile is for {self.name} and a {self.car}.",f"प्रोफ़ाइल में नाम {self.name} और गाड़ी {self.car} है।")
        if has("price|costs?|charges?|fees?|quote|estimate|kharcha|kharch|daam|keemat|paise|how much|kitna lagega"):
            if has("weather|laptop|phone|pizza|flight|hotel|food"):return self.scope()
            return self.t("I don't have the service centre's price list. The estimate depends on the work and parts needed. Nothing changed.","मेरे पास कीमत की सूची नहीं है। खर्च काम और पार्ट्स पर निर्भर करेगा। कोई बदलाव नहीं हुआ।")
        if has("opening hours|working hours|business hours|service hours|your hours|opening time|closing time|when do you open|when do you close|what time do you|kab khul|kab band|timings|open today|are you open|what time does .*open|what time does .*close"):
            return self.t("Service hours are 9 AM to 6 PM. Appointments must start before 6 PM.","हम सुबह नौ से शाम छह बजे तक खुले हैं।")
        if has("where are you|location|address|phone number|pickup|pick up|drop off|warranty|how long|duration"):
            return self.t("I don't have that service centre information. I can check appointment times for you.","वह जानकारी मेरे पास नहीं है। मैं सर्विस का समय देख सकती हूँ।")
        if has("what does .*service include|what is included|what do you check|service mein kya"):
            return self.t("Typical checks include engine oil, filters, brakes and tyres. I don't have the centre's exact package details.","आम तौर पर तेल, फ़िल्टर, ब्रेक और टायर जाँचे जाते हैं। यहाँ के पैकेज की जानकारी नहीं है।")
        if has("don't|dont|do not|never|mat|nahin|nahi|not|without|no need|can't|cannot|no changes|avoid|cancel mein karna"):
            self.draft=None
            return self.t("Nothing changed. Tell me if you need another service request.","कोई बदलाव नहीं हुआ। आप और क्या जानना चाहते हैं?")
        if has("confirm|approved|yes|haan") and not has("status|confirmed|check"):
            return self.t("Only the on-screen confirmation can save a change. Please state your request.","बदलाव की पुष्टि स्क्रीन पर करनी होगी। अनुरोध बताइए।")
        token,rest=pick_id(s)
        if has("my latest booking|my last appointment|my last booking|my previous booking|last token|my last service") and not has("cancel|reschedule|move"):
            recent=self.history()
            return self.status(recent[0]["token"] if recent else None,None,None)
        if has("my next appointment|next booking|next service") and not has("move|book|cancel|reschedule"):
            active=self.active()
            return self.status(active[0]["token"] if active else None,None,None)
        if has("what is my token|what.s my token|my token id|my booking id|my booking number|repeat my token") and not token and not has("move|cancel|change|reschedule"):
            recent=self.history()
            return self.status(self.focus or (recent[0]["token"] if recent else None),None,None)
        ref=self.draft or {}
        cancel=has("cancel|remove|delete|radd|hata do|take .* off (?:the |my )?calendar")
        move=has("move|change|shift|reschedule|postpone|prepone|bring forward|push back|badal|badlo|badalna|aage kar|later time")
        free=has("available|availability|opening|openings|free|vacant|khaali|khali|any slots|slot milega|slot milegi|slots")
        book=has("book|schedule|arrange|reserve|new booking|new appointment|fresh appointment|make an appointment|fit me in|fit my car in|bring my car in|need .*service|want .*service|need .*appointment|want .*appointment|servic(?:e|ing) (?:kar|cha|chah|k[ae]r).*|appointment chahiye|booking (?:kar|cha).*|serviced")
        if move or cancel:
            book=has("book|schedule|reserve|arrange|new booking")
        history=has("history|last time|did i book|did i cancel|did i move|have i booked|previous|last booking|last appointment|last service|past|record|earlier booking|pichli|purani bookings|what happened|what did i|yesterday|day before yesterday|last week|ago|cancelled|canceled|rescheduled|moved|when did i|booked yesterday")
        status=has("status|confirmed|bookings|appointments|when is|what time is|what is my|do i have|show|list|token|details|which booking|upcoming|meri booking kab|kab hai|did i book|have i booked|check my|my next|what did i book")
        if has("booked|scheduled") and not (cancel or move or free or book):status=True
        if has("did i|have i|when did|when was|already|was my|why did|was it") and has("cancel|move|book|cancelled|reschedule|change|booking|appointment"):
            return self.status(token,*parse(rest,self.now().date(),True),True,has("did i|when did"))
        if has("how (?:do|can) i|can i cancel|can i reschedule|cancellation policy|can i change") and (move or cancel or has("cancellation")):
            return self.t("Tell me your booking token and the change you want. You can review it before confirming.","टोकन नंबर और बदलाव बताइए। पुष्टि से पहले जानकारी देख सकते हैं।")
        if has("flight|train ticket|hotel|taxi|pizza|restaurant|movie|ticket|table for|dentist|doctor|haircut|bike|bus ticket|meeting|lunch|dinner|cab|concert|room"): return self.scope()
        if has("how about|what about") and (ref or self.last) and not (cancel or move or book):
            if not ref:free=True
        if (cancel or move) and not (token or has("service|servicing|appointment|booking|visit|slot|it|time|date|reschedule|car|gaadi|gadi|calendar")):
            return self.t("Which service booking do you mean? Please include its token ID.","कृपया बुकिंग नंबर बताइए।") if s in ("cancel","move") else self.scope()
        if cancel and (move or book or free) or (move and free):
            return self.t("Please give one request at a time. Nothing changed.","एक बार में एक अनुरोध बताइए। कोई बदलाव नहीं हुआ।")
        if has("what|when|show|which|did i|have i|do i") and history and not cancel and not move and not has("can i book|can you book"):
            book=False
        if has("booked|scheduled") and not (cancel or move or free or book or history or has("when|what|do i|am i|was|status|already|have i")):
            if ref.get("action")=="book":
                return self.t("Did you want a new booking? Please say just the time.","नई बुकिंग के लिए समय बताइए।")
            return self.t("Do you want a new service appointment or a check of your existing bookings?","नई बुकिंग चाहिए या मौजूदा बुकिंग देखनी है?")
        if ref and not (book or free or cancel or move) and not token and not status and s in ("yesterday","day before yesterday","kal","parso"):
            history=False
        if not ref and s in ("yesterday","what about yesterday","what about my last booking","my history"):
            history=status=True
        if has("service history|booking history|appointment history|my previous appointments") and not (move or cancel):
            history=True
            book=False
        if (history or status or token) and not (move or cancel or book or free) and not (ref.get("choices") and token and not has("status|show|history")):
            if has("previous|past|pichli|history|last|yesterday|ago") and not has("booking|service|appointment|token|servicing|booked|book|cancelled|history|moved|rescheduled") and not ref and not status: return self.scope()
            day,tm=parse(rest,self.now().date(),history)
            return self.status(token,day,tm,history,has("did i book|did i cancel|did i move|made yesterday|booked yesterday|created|made on"))
        if ref.get('action')=='offer'  and has("book it|book that|book karo|book this|take a slot for this time|take that slot|reserve it|take it") and not (cancel or move):
            day,tm=parse(rest,self.now().date())
            return self.booking("book",day or ref["day"],tm or ref["tm"])
        if ref.get("action")=="book" and not ref.get("tm") and has("make it|change it|instead"):move=False
        action="cancel" if cancel else "move" if move else "free" if free else "book" if book else None
        if not ref and has("what|who|why|where|which|tell me|how is|how's|kaise") and not has("car|servic.*|appointment|booking|slot|token|gaadi|gadi|free|available|tomorrow|today|kal|aaj") and not action:return self.scope()
        if not action and not ref and not token and has("what about|how about") and self.last:
            action="free"
        if not action and not ref and not token:
            if not has("car|service|servicing|appointment|booking|visit|garage|slot|gaadi|gadi|repair|oil|tyres?|brakes?|vehicle|maintenance|gaadi|workshop"):
                return self.scope()
            label=infer(s,chat)
            if label=="price":return self.respond("service cost",None)
            if label=="status":return self.status(None,None,None)
            if label=="other":return self.scope()
            if label in ("book","free") and not has("cancelled|booked|already|moved|rescheduled|past|yesterday|cancellation|cancelation|existing|old"):
                action=label
            else:
                return self.t("Would you like to book a service, check availability, move a booking or cancel one?","नई बुकिंग, समय की जानकारी, बदलाव या रद्द करने में से क्या चाहिए?")
        if move and re.search(r"\bfrom .+ to ",rest):
            first,rest=rest.rsplit(" to ",1)
            srcday,srctime=parse(first,self.now().date())
        else: srcday=srctime=None
        if action=="free" and not (move or cancel):
            pattern=r"(?<![\d:])\b\d{1,2}(?:(?::| )\d{2})? [ap]m\b"
            clocks=re.findall(pattern,rest)
            if len(clocks)==2:
                date_text=re.sub(pattern," ",rest)
                day,extra=parse(date_text,self.now().date())
                if day and not extra:
                    times=[parse(clock,self.now().date())[1] for clock in clocks]
                    self.draft=dict(action="free",day=day,tm=None,old=None)
                    result=[]
                    for value in dict.fromkeys(times):
                        slot=day+" "+value
                        if datetime.fromisoformat(slot)<=self.now() or not "09:00"<=value<"18:00":
                            status=self.t("outside available hours","उपलब्ध नहीं")
                        elif self.is_free(slot):status=self.t("available","खाली")
                        else:status=self.t("taken","बुक है")
                        result.append(self.show(slot)+" "+status)
                    return ". ".join(result)+self.t(". Which time should I check next?", "। अब कौन सा समय देखना है?")
        day,tm=parse(rest,self.now().date())
        if not action and ref:
            if not (day or tm or token): return self.scope()
            if ref.get("choices"):
                rows=[r for r in ref["choices"] if (not token or r["token"]==token) and
                      (not day or r["slot"].startswith(day)) and (not tm or r["slot"].endswith(tm))]
                action=ref['action']
                day,tm=ref["day"],ref["tm"]
                return self.choose(action,rows,day,tm)
            if token:return self.status(token,None,None)
            return self.booking("free" if ref['action']=="offer" else ref['action'],day or ref['day'],tm or ref['tm'],ref['old'])
        if action in ("move","cancel") and re.search(r"\b(?:token|id|number)\b",s) and not token:
            return self.t("Please repeat the numeric token ID.","टोकन नंबर फिर से बताइए।")
        if action in ("move","cancel"):
            if has("cancel it|move it|change it|reschedule it|that booking") and not token and self.focus and len(self.active())==1:
                token=self.focus
            rows=[r for r in self.active() if not token or token==r["token"]]
            if action=="cancel":
                srcday,srctime=day,tm
                day=tm=None
            rows=[r for r in rows if (not srcday or r["slot"].startswith(srcday)) and (not srctime or r["slot"].endswith(srctime))]
            return self.choose(action,rows,day,tm)
        if action in ("book","free"):
            if ref.get("action")==action and not ref.get("choices") and (day or tm):
                day,tm=day or ref["day"],tm or ref["tm"]
            return self.booking(action,day,tm)
        return self.scope()

    def choose(self,action,rows,day,tm):
        self.draft=None
        if not rows:return self.t("I found no matching upcoming appointment. Please check your booking token ID.","ऐसी कोई आगामी बुकिंग नहीं मिली। टोकन नंबर जाँचें।")
        if len(rows)>1:
            self.draft=dict(action=action,day=day,tm=tm,choices=rows)
            return self.t("Which appointment? Say the token ID. ","कौन सी बुकिंग? टोकन नंबर बताइए। ")+" ".join(self.describe(r) for r in rows[:3])
        row=rows[0]
        if action=="cancel":return self.preview(action,row,row['slot'])
        if tm and not day:day=row["slot"][:10]
        return self.booking(action,day,tm,row)


def infer(text,chat):
    """Optional semantic fallback. Model output cannot write, select IDs or supply dates."""
    if chat:
        try:
            answer=chat(model="qwen2.5:3b",messages=[
             {"role":"system","content":"Classify a car service request. Return just one word: book (explicit new service only), free (check availability), status (show upcoming appointments), price, other (unrelated), unclear (includes possible changes, cancellation or uncertain)."},
             {"role":"user","content":text}],options={"temperature":0,"num_predict":8})
            label=answer.message.content.strip().lower()
            if label in ("book","free","status","price","other"):return label
        except Exception as exc: print("Optional model unavailable:",type(exc).__name__)
    return "unclear"
