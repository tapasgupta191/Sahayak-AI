"""A fresh Honda reception conversation for each caller."""
import re
import secrets
from datetime import datetime
from contextlib import closing
from service import Agent, social_turn
from when import clean,parse

MODELS = "City|Amaze|Elevate|Jazz|Brio|Civic|Accord|Mobilio|WR-V|BR-V|CR-V|HR-V|ZR-V|CR-Z|CR-X|N-Box|City e:HEV|e:Ny1|NSX|S660|Beat|Life|Grace|N-One|N-WGN|Airwave|Shuttle|Vamos|Clarity|Crossroad|Acty|Avancier|Breeze|Inspire|Odyssey|Pilot|Passport|Fit|Freed|Insight|Integra|Vezel|Legend|Prelude|S2000|Stream|Stepwgn|Ridgeline|Prologue|Crosstour|Element|Ballade".split("|")
def key(s):return re.sub(r"[\s-]","",s.lower())
aliases={key(m):m for m in reversed(MODELS)}
aliases.update(amiz="Amaze",amez="Amaze",amaiz="Amaze",amays="Amaze",amaze="Amaze",amazei="Amaze",siti="City",sitty="City",emaze="Amaze")
aliases.update(elevet="Elevate",elevait="Elevate",eleveight="Elevate",elevate="Elevate",cityhybrid="City e:HEV",cityehev="City e:HEV")
def resolve(text):
    from difflib import SequenceMatcher
    word=key(text)
    if word in aliases:return aliases[word]
    if len(word)<5 or not word.isalpha():return None
    ranked=sorted(((SequenceMatcher(None,word,key(m)).ratio(),m) for m in MODELS if len(key(m))>=5 and word[:2]==key(m)[:2]),reverse=True)
    if ranked and ranked[0][0]>=.84 and (len(ranked)==1 or ranked[0][0]-ranked[1][0]>.12):
        return ranked[0][1]
    return None
other=r"\b(?:maruti|suzuki|toyota|hyundai|tata|ford|kia|audi|bmw|mahindra|nissan|renault|skoda|volkswagen|swift|creta|baleno|fortuner|i20|i10|wagon ?r|harrier|scorpio|mercedes|jeep|bike|scooter|activa|motorcycle)\b"
action=r"\b(?:book|reserve|schedule|reschedule|shift|change|move|cancel|check|availability|available|free|show|status|history|token|service|servicing|appointment|booking|slot|repair|maintenance)\b"
noise=r"\b(?:myself|from|calling|based|wrong|model|actually|looking|interested|trying|planning|speaking|live|living|weather|goodbye|bye|name|hello|hi|hey|namaste|thank|thanks|yes|no|ok|okay|want|need|tomorrow|today|yesterday|kal|aaj|parso|morning|please|price|cost|what|which|who|how|when|where|why|can|could|is|my|me|i|the|a|gaadi|gadi|car|honda|mera|meri|mujhe|hai|kya|kaise|sahayak|help|test|call|tell|don't|not|mat|nahi)\b"
intro=r"\b(?:my name(?: is|'s)|i am|i'm|myself|this is|call me|mera na+m(?: hai)?|naam hai|main|name is|name)\s+"
def valid_name(s):
    return (1<=len(s)<=55 and len(s.split())<=5 and not re.search(noise+'|'+action,s)
            and all(c.isalpha() or c in " .'-" or '\u0900'<=c<='\u097f' for c in s)
            and any(c.isalpha() for c in s))
def name_from(s, allow_plain):
    m=re.search(intro,s)
    if not m and not allow_plain:return ''
    text=s[m.end():] if m else re.sub(r'^(?:(?:hi|hey|hello|namaste|ji|sir|sahayak) )+','',s)
    # Strip stacked introductions, then isolate the name before other details.
    text=re.sub(r"^(?:"+intro+r")+", "", text)
    text=re.split(r"\b(?:from|calling|based|living|currently|resident|belong|in|staying|se bol|se baat|and|aur|i|my|for|meri|mera|mujhe|hai|hoon|hu|speaking|here|with|honda|driving|drive|own|please|book)\b",text)[0].strip(" .-")
    if valid_name(text) and key(text) not in aliases:return text.title()
    return ''
def model_from(s,allow_plain):
    spelling=re.sub(r"^honda ","",s.strip())
    if key(spelling) in aliases:return "Honda "+aliases[key(spelling)]
    if re.search(r"\b(?:or|ya|versus)\b",s):return ""
    if len(re.findall(r"\bhonda\b",s))>1:return ""
    m=re.search(r"\b(?:honda|model(?: is)?|my car is|i drive|i own|meri (?:gaadi|gadi|car)(?: hai)?)\s+(?:a |an )?",s)
    text=s[m.end():] if m else s
    text=re.sub(r"^(?:it's |its |a |an |the |my |meri |it is |i have a |i have an |honda )+","",text)
    text=re.split(r"\b(?:and|aur|at|on|for|tomorrow|today|kal|parso|ki|ka|ko|hai|please|car|i|my|gaadi|gadi|next|this|in|to|ki|from|service|servicing|appointment|booking|book|needs|with|day)\b",text)[0].strip(' .')
    if not text or len(text)>38 or len(text.split())>5 or not re.fullmatch(r"[\w .:+-]+",text):return ''
    if key(text) in aliases and (m or allow_plain or text==s):return "Honda "+aliases[key(text)]
    if re.search(noise+"|"+action,text) or not any(c.isalpha() for c in text):return ''
    model=resolve(text)
    if model and (m or allow_plain or text==s or "my " in s or "i have" in s):return 'Honda '+model
    return ''

class Reception(Agent):
    def __init__(self,path,lang="en",now=datetime.now):
        super().__init__(path,"","",lang,now,account=secrets.token_hex(10))
        self.ready=False
        self.request=""

    def restore(self,code):
        with closing(self.db()) as db:
            row=db.execute("SELECT * FROM profiles WHERE account=?",(code.strip().lower(),)).fetchone()
        if not row:return False
        self.name,self.car,self.account=row["name"],row["car"],row["account"]
        self.ready=True
        self.draft=self.focus=self.pending=None
        self.request=self.last=""
        return True
    def greeting(self):
        if self.ready:return self.t(f"Welcome, {self.name}. How can I help with your {self.car}?",f"नमस्ते {self.name}। आपकी {self.car} के लिए क्या मदद चाहिए?")
        return self.t("Hello, I'm Sahayak at the Honda service desk. May I have your name?", "नमस्ते, मैं होंडा सर्विस से सहायक हूँ। आपका नाम क्या है?")
    def question(self):
        if not self.name:return self.t("May I have your name?","आपका नाम क्या है?")
        if not self.car:return self.t(f"Thanks, {self.name}. Which model do you drive? Say the model name or choose it on screen.", f"धन्यवाद {self.name}। आपकी होंडा कार का मॉडल क्या है?")
        return self.t(f"I have {self.name} and a {self.car}. Is that right? Say yes, or say wrong name or wrong model.",f"नाम {self.name} और गाड़ी {self.car}। क्या यह सही है? हाँ कहें या सही नाम या मॉडल बताएं।")
    @staticmethod
    def typed_name(value):
        if not isinstance(value,str):return ""
        value=" ".join(value.split())
        if (len(value)>55 or len(value.split())>6 or not any(c.isalpha() for c in value)
            or not all(c.isalpha() or c in " .'-’" or '\u0900'<=c<='\u097f' for c in value)):return ""
        return value
    def pick_name(self,value):
        name=self.typed_name(value)
        if self.ready or self.pending or not name:raise ValueError("Enter just your name before confirming.")
        self.name=name
        self.last=self.question()
        return self.last,False
    def pick_model(self,model):
        if self.ready or not self.name or self.pending or model not in MODELS:
            raise ValueError("Choose a listed Honda model during introduction.")
        self.car="Honda "+model
        self.last=self.question()
        return self.last,False
    def strip_model(self,s):
        if not self.car:return s
        return re.sub(r"\bhonda\s+"+re.escape(self.car[6:].lower())+r"\b","car",s)
    def confirm(self,typed):
        book=self.pending and self.pending[1]=="book"
        reply=super().confirm(typed)
        if book and ("booking token ID is" in reply or "पक्की हो गई" in reply):
            reply+=self.t(" Save the private return code on your screen for future visits."," अगली बार के लिए स्क्रीन पर दिख रहा निजी कोड रख लें।")
        return reply
    def respond(self,s,chat):
        polite=" ".join(re.findall(r"[\w']+",s))
        polite=" ".join(re.sub(r"\b(?:bhai|bro|yaar|buddy|sir|mam|ma'am|friend)\b"," ",polite).split())
        if social_turn(s)=="bye" or social_turn(polite)=="bye":return None
        if re.fullmatch(r"(?:(?:ok|okay|ji|alright|fine|great|cool|accha|theek hai) )*(?:(?:thank you|thanks|thankyou|dhanyava+d|shukriya)(?: very much| so much| a lot| ji)? ?)+",polite):
            return self.t("You're welcome! Anything else I can help with?","आपका स्वागत है। क्या कोई और मदद चाहिए?")
        if not self.ready and re.search(r"\b(?:wrong name|name is wrong|incorrect name|name is incorrect|change my name|galat naam)\b",s):
            self.name=""
            return self.question()
        if s in ("repeat","say that again","repeat that","phir se bolo"):return self.last or self.greeting()
        if s in ("start over","new customer","new caller","reset profile"):
            self.__init__(self.path,"hi" if self.hi else "en",self.now)
            return self.greeting()
        if re.search(r"\b(?:weather|mausam|cricket|movie|pizza|joke|news|politics|song|hotel|flight|football)\b",s):return self.scope()
        if re.search(other,s):
            self.request=""
            self.draft=None
            return self.t("This desk services Honda cars only. Which Honda model do you need help with?","यहाँ केवल होंडा कार की सर्विस होती है। आपकी होंडा का मॉडल क्या है?")
        if re.search(r"\b(?:what|which|kya|kaun)\b",s) and re.search(r"\b(?:service|services|servicing|maintenance)\b",s) and re.search(r"\b(?:type|types|kind|kinds|include|included|offer|provide|available services|karte|milti|cover|do you do)\b",s):
            return self.t("Typical service includes oil and filter checks, brakes, tyres and fluid levels. I can schedule a visit, but the workshop must confirm the exact work and cost.","सामान्य सर्विस में तेल, फ़िल्टर, ब्रेक, टायर और तरल पदार्थों की जाँच होती है। सही काम और खर्च वर्कशॉप बताएगी।")
        if self.ready:
            s=re.sub(r"\bi am (?=looking|trying|planning|interested|hoping)","i ",s)
            if re.search(r"\bhonda ",s):
                car=model_from(s,False)
                if (not car and not re.search(r"\bhonda (?:car|service|servicing)\b",s)) or (car and key(car)!=key(self.car)):
                    return self.t("That is a different model. Select New customer to start a separate profile.","दूसरी गाड़ी के लिए नई प्रोफ़ाइल शुरू करें।")
            if re.search(r"\b(?:my name is|mera naam|change my name|change my car|wrong model|different car)\b",s) and not s.startswith("what"):
                return self.t("Choose New customer for a different name or car. Saved bookings stay unchanged.","दूसरे नाम या गाड़ी के लिए नई प्रोफ़ाइल शुरू करें।")
            return super().respond(self.strip_model(s),chat)
        if re.search(r"\b(?:price|cost|charges|estimate|kharcha|hours|timings|when do you open|what is included|service include|warranty|address|pickup)\b",s):
            return super().respond(s,chat)+" "+self.question()
        match=re.fullmatch(r"(?:yes|haan|yeah|correct)(?: please)? (?:and )?((?:book|check|reserve|schedule|i want|i need|mujhe) .+)",s)
        if match and self.car and self.name:
            self.ready=True
            self.request=""
            return self.respond(match[1],chat)
        if s in ("yes it is right","yes that is right","yes it is correct","yes that is correct","yes that's right","yes this is correct","yes","yes please","yes correct","correct","right","that's right","that's correct","yeah","yep","haan","han","ha","haan ji","ji haan","ji","sahi hai","bilkul","ok","okay","yes that's correct","yes it is","confirm"):
            if not self.name or not self.car:return self.question()
            self.ready=True
            request,self.request=self.request,""
            if request:return super().respond(request,chat)
            return self.t(f"Thanks, {self.name}. How can I help with your {self.car} service?",f"धन्यवाद {self.name}। आपकी {self.car} की सर्विस के लिए क्या मदद चाहिए?")
        if self.name and (s=="model" or re.search(r"\b(?:wrong|incorrect|change|correct|bad|galat|not right|not correct|isn't right|isn't correct|nahi|no)\b",s) and re.search(r"\b(?:model|car|gaadi|gadi)\b",s) or re.fullmatch(r"\w+ model",s)):
            self.car=""
            replacement=re.search(r"\bhonda .+",s)
            if replacement and not re.search(r"\b(?:not|isn't|nahi)\b",s):
                self.car=model_from(replacement[0],True)
            return self.question()
        if s in ("no","nope","wrong","incorrect","nahi","nahin","no thanks","no thank you","start again"):
            self.name=self.car=self.request=""
            return self.question()
        if s in ("wrong name","change name","change my name","correct name"):
            self.name=""
            return self.question()
        if s in ("wrong model","change model","change car","change my car","correct model"):
            self.car=""
            return self.question()
        if s in ("hi","hey","hello","hello sahayak","namaste","who are you","what is your name"):return self.greeting() if not self.name else self.question()
        if re.search(r"\b(?:do not|don't|not|mat|never|nahi|forget it|never mind|stop)\b",s):
            self.request=""
            return self.question()
        if re.search(r"\b(?:history|my bookings|token|cancel|move|reschedule|status)\b",s):
            self.request=""
            return self.t("For an existing booking, end the call and enter your private return code on this page.","पुरानी बुकिंग के लिए कॉल बंद करके पेज पर अपना निजी कोड डालें।")
        explicit=bool(re.search(intro,s))
        name=name_from(s,not self.name) if explicit or not self.name else ''
        car=model_from(s,bool(self.name and not self.car and not explicit and not re.search(action,s)))
        if not car and re.search(r"\bhonda\s+(?!(?:service|servicing|car)\b)",s):
            self.car=""
        if name and not (car and key(s)==key(car[6:])):self.name=name
        if car:self.car=car
        if self.name and not self.car and not name and not car and not re.search(action,s):
            return self.t("I couldn't match that model. Say just the model name, spell it, or select it on screen.","कृपया होंडा के साथ पूरा मॉडल बताएं, जैसे होंडा अमेज़।")
        if re.search(action,s):
            req=self.strip_model(s)
            if name:
                req=re.sub(intro+re.escape(name.lower())+r"\b"," ",req)
            req=re.sub(r"\bi am\b","i",req)
            if re.search(r"\b(?:book|reserve|schedule|need|want|serviced|service kar|servicing kar|appointment chahiye|free|available|availability)\w*",req):
                self.request=" ".join(req.split())
        return self.question()
