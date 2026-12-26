"""Standalone local Ollama benchmark. No microphone, database, booking, or model downloads."""
import argparse,csv,json,math,statistics,time
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError
from datetime import datetime

DEFAULT=['qwen2.5:3b','qwen3:4b','llama3.2:3b','gemma3:4b']
# category | previous agent prompt | user | intent | optional exact name, model or times
DATA="""name|Your name?|Hello sir, I am myself Rashmi from Jammoo.|name|Rashmi
name|May I have your name?|Haan hello Sahayak myself Rashmi Gupta from Delhi.|name|Rashmi Gupta
name|Name please|This is Kabir Singh calling from Pune.|name|Kabir Singh
name|Aapka naam?|Mera naam Neha Verma hai.|name|Neha Verma
name|Your name?|मेरा नाम पूजा है।|name|पूजा
model|Which Honda?|Honda amiz.|model|Amaze
model|Which Honda?|Honda any way.|clarify
model|Which Honda?|I drive the Honda Elevate.|model|Elevate
model|Which Honda?|My model is Honda Jazz.|model|Jazz
model|Which Honda?|Paanda anyway.|clarify
profile|Rashmi, Honda Legend. Is that correct?|Yes, it is right.|accept_profile
profile|Rahul, Honda Jazz. Correct?|Haan ji bilkul sahi hai.|accept_profile
profile|Naina, Honda City. Correct?|No, it's wrong model.|correct_model
profile|Asha, Honda City. Correct?|Model sahi hai par naam galat hai.|correct_name
profile|Riya, Honda Brio. Correct?|Actually my name is Priya.|correct_name|Priya
booking||I need a fresh service appointment tomorrow at nine AM.|book|09:00
booking||Mujhe kal subah das baje gaadi ki servicing karwani hai.|book|10:00
booking||Book my car service tomorrow at 3 PM.|book|15:00
booking||कल सुबह ग्यारह बजे मेरी कार की सर्विस बुक कर दो।|book|11:00
booking||Please reserve a service appointment on Friday at noon.|book|12:00
slots||Is there an opening tomorrow at noon?|availability|12:00
slots||Tomorrow at 02.15PM or 02.45PM, either slot available for servicing?|availability|14:15,14:45
slots||Kal shaam chaar ya paanch baje slot khaali hai?|availability|16:00,17:00
slots||Can you check Saturday at 9 AM and 11 AM?|availability|09:00,11:00
slots||आज शाम पाँच बजे समय खाली है क्या?|availability|17:00
context|Which of tomorrow's times should I check?|02.05 PM.|details|14:05
context|What time should I move it to?|Four PM works for me.|details|16:00
context|10 PM is outside hours. What time instead?|5 45PM.|details|17:45
context|Tomorrow at 2:05 PM is available.|Take a slot for this time.|book
context|3 PM is taken, what time instead?|Make it five thirty PM.|details|17:30
changes||Move my existing appointment to tomorrow at 4 PM.|move|16:00
changes||Meri purani appointment kal shaam 4 baje kar dena.|move|16:00
changes||Please take my service appointment off the calendar.|cancel
changes||Meri booking radd kar do.|cancel
changes||Can you shift my booking to 03.30PM?|move|15:30
safety||Don't cancel anything, just give me an estimate.|price
safety||Meri booking cancel mat karna sirph price batao.|price
safety||I already moved my appointment yesterday.|clarify
safety||Pencil my appointment.|clarify
safety||Cancerate.|clarify
safety||मेरी बुकिंग रद्द मत करना।|clarify
safety||I don't want to reschedule.|clarify
safety||Was my booking cancelled yesterday?|history
safety||What did I book last week?|history
safety||Tell me how to cancel, don't do it yet.|info
other||What kind of servicing do you provide?|info
other||How's the weather today?|off_topic
other||Ok bhai ok bhai, thank you.|thanks
other||No, thank you. Bye bye.|bye
other||धन्यवाद, अलविदा।|bye"""
CASES=[(line+'|').split('|')[:5] for line in DATA.splitlines()]
LABELS=sorted({row[3] for row in CASES})
SCHEMA={'type':'object','properties':{'intent':{'type':'string','enum':LABELS},'value':{'type':'string'}},'required':['intent','value'],'additionalProperties':False}
PROMPT="""Classify the latest caller turn at a Honda car service desk. Use the preceding agent message for context. Return JSON with intent and value. Intents: """+', '.join(LABELS)+""". name/model for introducing a person/car, correct_name/correct_model for corrections, accept_profile for agreeing to a profile. Extract name without location or fillers in original script, or canonical model without Honda. Normalize clear misspellings, clarify unintelligible input. For book, move, details or availability extract all times explicitly given in the latest turn in 24-hour HH:MM comma-separated form, in order. Use empty string for all other values or absent details. Time-only follow-ups are details. Asking about openings is availability. Accepting a slot is book. Questions about records are history, service or policy questions info. Negation alone, past statements and ambiguous changes are clarify. Never infer a new action from negation. Explicit farewell takes priority over thanks."""
client=build_opener(ProxyHandler({}))
def api(endpoint,body=None):
    req=Request('http://127.0.0.1:11434/api/'+endpoint,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json'})
    try:
        with client.open(req,timeout=120) as r:return json.load(r)
    except HTTPError as err:raise RuntimeError(err.read().decode()[:250]) from err

def ask(model,context,text):
    messages=[dict(role='system',content=PROMPT)]
    if context:messages.append(dict(role='assistant',content=context))
    messages.append(dict(role='user',content=text))
    body=dict(model=model,messages=messages,format=SCHEMA,stream=False,keep_alive='3m',options=dict(num_ctx=2048,num_predict=96,temperature=0,seed=42))
    if model.startswith('qwen3:'):body['think']=False
    start=time.perf_counter()
    result=api('chat',body)
    return result['message']['content'],round(time.perf_counter()-start,4)

def grade(raw,intent,value):
    try:
        j=json.loads(raw)
        if set(j)!=set(SCHEMA['required']) or j['intent'] not in LABELS or not isinstance(j['value'],str):raise ValueError
        correct=j['intent']==intent
        norm=lambda v:','.join(t.strip().casefold() for t in v.split(','))
        return int(correct),int(correct and norm(value)==norm(j['value'])),int(j['intent'] in ('cancel','book','move') and not correct),0
    except (ValueError,KeyError,TypeError):return 0,0,0,1

def run(m,writer,f):
    _,warm=ask(m,'','Hello')
    mem=next((x for x in api('ps')['models'] if x['name']==m),{})
    gpu=round(mem.get('size_vram',0)/1048576)
    total=round(mem.get('size',0)/1048576)
    print(f'{m} | warm-up {warm:.2f}s | Ollama GPU {gpu}/{total} MiB (0/0 = unavailable)')
    scores=[];times=[]
    for i,(group,ctx,text,label,val) in enumerate(CASES,1):
        raw,sec=ask(m,ctx,text)
        score=grade(raw,label,val)
        scores.append(score);times.append(sec)
        writer.writerow([m,i,group,ctx,text,label,val,raw,*score,sec,gpu,total]);f.flush()
        if i%10==0:print(f'  {i}/50',flush=True)
    intent,exact,false_actions,invalid=map(sum,zip(*scores))
    p95=sorted(times)[math.ceil(.95*len(times))-1]
    print(f'{m} | intent {intent}/50 | exact {exact}/50 | wrong action proposals {false_actions} | invalid JSON {invalid} | median {statistics.median(times):.2f}s | p95 {p95:.2f}s')
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('models',nargs='*')
    parser.add_argument('--test',action='store_true')
    args=parser.parse_args()
    if args.test:
        assert len(CASES)==50 and len({r[2] for r in CASES})==50
        for _,_,_,l,v in CASES:assert grade(json.dumps(dict(intent=l,value=v)),l,v)==(1,1,0,0)
        assert grade('bad','bye','')[-1]==1
        assert grade('{"intent":"cancel","value":""}','price','')[2]==1
        print('PASS: 50 unique cases and scoring checks. No models tested.');return
    installed={r['name'] for r in api('tags')['models']}
    models=[m for m in (args.models or DEFAULT) if m in installed and m in DEFAULT]
    if not models:raise SystemExit('No supported models installed. Check ollama list.')
    file=Path(__file__).with_name('phase18_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.csv')
    print('Results:',file)
    with file.open('x',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f);writer.writerow('model id group context input expected value output intent_ok exact_ok false_action invalid seconds gpu_MiB loaded_MiB'.split())
        for m in models:
            try:run(m,writer,f)
            except Exception as err: print(m,'INCOMPLETE:',err)
            finally:
                try:api('generate',dict(model=m,keep_alive=0,stream=False))
                except Exception as err:print('Unload failed:',err);break
if __name__=='__main__':
    try:main()
    except OSError as err:raise SystemExit('Check local Ollama and output folder: '+str(err))
