"""Local, day-first dates. Do not let a model guess a missing date or meridiem."""
import re
from datetime import date, timedelta
import calendar

months = {n.lower():i for names in (calendar.month_name,calendar.month_abbr)
          for i,n in enumerate(names) if i}
months["sept"]=9
week = {n.lower():i for names in (calendar.day_name,calendar.day_abbr)
        for i,n in enumerate(names)}
week.update(somvar=0,mangalvar=1,budhvar=2,guruvar=3,shukravar=4,shanivar=5,ravivar=6)
nums = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()
numbers = {n:i for i,n in enumerate(nums)}
numbers.update(ek=1,do=2,teen=3,chaar=4,char=4,paanch=5,panch=5,chhe=6,saat=7,aath=8,nau=9,das=10,gyarah=11,barah=12)
ords = "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth".split()
ordinals = {v:str(i+1) for i,v in enumerate(ords)}
for i in range(21,32):
    name = "thirtieth" if i==30 else ("twenty " if i<30 else "thirty ")+ords[i%10-1]
    ordinals[name]=str(i)
MONTH = "(?:"+"|".join(months)+")"
DAY = "(?:"+"|".join(week)+")"
def clean(s):
    s = re.sub(r"^may (?:i|we|you) ","",s.strip().lower())
    s = s.casefold().replace("’","'").replace("–","-")
    s = re.sub(r"\b([ap])\s*\.\s*m\.?",r"\1m",s)
    s = re.sub(r"(\d)(am|pm)\b",r"\1 \2",s)
    s = re.sub(r"\bday[ -]*after[ -]*(?:tomorrow|tom|tmrw)\b","day after tomorrow",s)
    s = re.sub(r"\b(?:tomorow|tmrw|tomoro|tommorow)\b","tomorrow",s)
    s = re.sub(r"\b(?:yesterd[a-z]*|yday)\b","yesterday",s)
    s = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b",r"\1",s)
    s = re.sub(r"\b(\d{1,2})\.(\d{2}) (?=[ap]m\b)",r"\1:\2 ",s)
    s = re.sub(r"\b(\d{1,2}) (?:in the |in )?(morning|afternoon|evening)\b",r"\1 \2",s)
    s = re.sub(r"\b20 (\d\d)\b",r"20\1",s)
    s = re.sub(r"(twenty|thirty)-(\w+)",r"\1 \2",s)
    for k in sorted(ordinals,key=len,reverse=True):
        s = re.sub(r"\b"+k+r"\b(?= (?:of )?"+MONTH+r"\b)",ordinals[k],s)
        s = re.sub(r"\b("+MONTH+r") (?:the )?"+k+r"\b",lambda m:m[1]+" "+ordinals[k],s)
    def spoken_clock(m):
        hour=numbers.get(m[1],m[1])
        value=m[2].replace("-"," ").split()
        minutes={"twenty":20,"thirty":30,"forty":40,"fifty":50}.get(value[0],numbers.get(value[0],0))
        if len(value)>1:minutes+=numbers[value[1]]
        return f"{hour}:{minutes:02d}"
    s=re.sub(r"\b(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve) ((?:twenty|thirty|forty|fifty)(?:[ -](?:one|two|three|four|five|six|seven|eight|nine))?|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|oh (?:one|two|three|four|five|six|seven|eight|nine))\b(?= (?:am|pm|baje|bajey)\b|$)",spoken_clock,s)
    s = re.sub(r"\b(\w+) (?=(?:am|pm|baje|bajey|o'clock)\b)",lambda m:str(numbers.get(m[1],m[1]))+" ",s)
    s = re.sub(r"\b(at|around|by|before|after) (\w+)\b",lambda m:m[1]+" "+str(numbers.get(m[2],m[2])),s)
    return " ".join(re.sub(r"[,!?;]"," ",s).split()).strip(" .")

def parse(s,today,past=False):
    days=[]; times=[]; weekdays=[]
    def add(day):
        days.append(day)
        return " "
    def absolute(y,m,d):
        implicit = not y
        y=int(y) if y else today.year
        if y<100: y+=2000
        try:
            result=date(y,int(m),int(d))
            if implicit and not past and result<today:
                raise ValueError("Please include the year.")
            if implicit and past and result>today:
                result=result.replace(year=y-1)
            return result
        except ValueError: raise ValueError("Please check the date and include the full year.")
    s = re.sub(r"\b(\d{4})[-/](\d{1,2})[-/](\d{1,2})\b",lambda m:add(absolute(*m.groups())),s)
    s = re.sub(r"\b(\d{1,2})[./-](\d{1,2})(?:[./-](\d{4}|\d{2}))?\b",lambda m:add(absolute(m[3],m[2],m[1])),s)
    s = re.sub(r"\b(\d{1,2}) (?:of )?("+MONTH+r")(?: (\d{4}))?\b",lambda m:add(absolute(m[3],months[m[2]],m[1])),s)
    s = re.sub(r"\b("+MONTH+r") (?:the )?(\d{1,2})(?: (\d{4}))?\b",lambda m:add(absolute(m[3],months[m[1]],m[2])),s)
    rel={"today":0,"aaj":0,"tomorrow":1,"kal":-1 if past else 1,"yesterday":-1,
         "day after tomorrow":2,"day before yesterday":-2,"parso":-2 if past else 2,"parson":-2 if past else 2,
         "next week":7,"last week":-7}
    def weekday(m):
        n=week[m[2]]
        delta=(n-today.weekday())%7
        if m[1]=="last" or (past and not m[1]): delta=delta-7 if delta else -7
        if m[1]=="next" and delta==0: delta=7
        weekdays.append((n,today+timedelta(days=delta)))
        return " "
    s=re.sub(r"\b(?:(next|this|last) )?("+DAY+r")\b",weekday,s)
    s=re.sub(r"\b("+"|".join(sorted(rel,key=len,reverse=True))+r")\b",lambda m:add(today+timedelta(days=rel[m[1]])),s)
    def offset(m):
        n=numbers.get(m[1],m[1])
        if not str(n).isdigit() or int(n)>36500: raise ValueError("Please give a calendar date.")
        return add(today+timedelta(days=int(n)*(-1 if m[2] else 1)))
    s=re.sub(r"\b(?:in |after )?(\w+) days?( ago| from now| later)?\b",offset,s)
    for n,d in weekdays:
        if not days or days[0].weekday()!=n: days.append(d)
    if len(set(days))>1: raise ValueError("Those dates disagree. Please give one date.")
    if re.search(r"\b"+MONTH+r"\b|\d[/-]\d|\b\d{4}\b",s): raise ValueError("Please repeat the full date, including the year.")
    # Parse dates and token IDs first so their digits cannot become minutes.
    def spaced_time(m):
        hour=numbers.get(m[1],m[1])
        if not str(hour).isdigit() or not 1<=int(hour)<=12:return m[0]
        return str(hour)+":"+m[2]+" "+m[3]
    s=re.sub(r"(?<![\w:])(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+(\d{2})\s*([ap]m)\b",spaced_time,s)
    s=re.sub(r"\b(?:noon|midday)\b","12 pm",s)
    s=re.sub(r"\bmidnight\b","12 am",s)
    if re.search(r"\b[ap]m\s*[ap]m\b",s): raise ValueError("I heard two time markers. Please repeat the time.")
    morning=bool(re.search(r"\b(morning|subah|savera)\b",s))
    evening=bool(re.search(r"\b(afternoon|evening|night|shaam|sham|dopahar|raat)\b",s))
    if re.search(r"\b(?:half past|quarter|saadhe|sadhe|paune|sawa)\b",s):
        raise ValueError("Please say the exact time, for example 10:30 AM.")
    def clock(m):
        h,mins,ampm=m.groups()
        h=int(h); mins=int(mins or 0)
        if mins>59 or h>23 or (ampm and not 1<=h<=12):
            raise ValueError("That time is invalid. Please say a time like 10 AM.")
        if not ampm and h<=12 and h>0 and (morning or evening or ":" not in m[0]):
            if morning: ampm="am"
            elif evening: ampm="pm"
            else: raise ValueError("Please include AM or PM, for example 4 PM.")
        if ampm: h=h%12+(12 if ampm=="pm" else 0)
        if morning and h>=12 or evening and h<12:
            raise ValueError("The time and part of day conflict. Please repeat one time.")
        times.append(f"{h:02d}:{mins:02d}")
        return " "
    s=re.sub(r"(?<![\d:])\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b",clock,s)
    if len(set(times))>1:raise ValueError("I heard more than one time. Which one should I use?")
    if re.search(r"\d|\b(?:am|pm)\b",s):
        raise ValueError("Please give one time with AM or PM.")
    return (days[0].isoformat() if days else None,times[0] if times else None)
