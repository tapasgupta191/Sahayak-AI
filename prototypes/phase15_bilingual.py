"""English/Hindi playback for the local Phase 15 demo. Keep earlier files."""
import argparse
import re
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import phase15
from phase15_piper import load, play

SCALE = {"en": 1.0, "hi": 0.90}
MONTH = "जनवरी फरवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split()
HOUR = "बारह एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह".split()
RESPONSES = {
    "How can I help": "नमस्ते। गाड़ी की सर्विस के बारे में मैं आपकी क्या मदद कर सकती हूँ?",
    "At what time": "कितने बजे? सुबह या शाम भी बताइए।",
    "Which day": "किस दिन की बुकिंग चाहिए, आज या कल?",
    "Exact charges": "अभी सही कीमत उपलब्ध नहीं है। बुकिंग में कोई बदलाव नहीं हुआ है।",
    "Slot taken": "यह समय पहले से बुक है। कोई दूसरा समय बताइए।",
    "No changes": "कोई बदलाव नहीं हुआ। कृपया फिर से बताइए।",
    "No speech": "आवाज़ सुनाई नहीं दी। कृपया फिर से बोलिए।",
    "Was that": "आप पहले हुए बदलाव की बात कर रहे हैं या अभी कुछ बदलना चाहते हैं?",
    "Discarded": "कोई बदलाव नहीं किया गया।",
    "Please describe": "आप नई बुकिंग करना चाहते हैं, समय बदलना चाहते हैं या बुकिंग रद्द करना चाहते हैं?",
    "No preview": "अभी पुष्टि के लिए कोई प्रस्ताव नहीं है।",
    "Give just": "कृपया एक ही दिन और समय बताइए।",
    "Choose a start": "सुबह नौ बजे से शाम छह बजे से पहले का समय बताइए।",
    "Choose a future": "कृपया आने वाला समय बताइए।",
    "Booking #1 is no longer": "पहली बुकिंग अब सक्रिय नहीं है।",
    "Demo appointment": "पहली बुकिंग अब सक्रिय नहीं है।",
    "Slot just taken": "यह समय अभी बुक हो गया। नई बुकिंग नहीं हुई।",
    "Slot taken during": "यह समय अभी बुक हो गया। समय नहीं बदला।",
    "Booking changed since": "बुकिंग बदल चुकी है। कृपया फिर से जाँच लें।",
}


def hindi_slot(text):
    t = datetime.strptime(text, "%Y-%m-%d %H:%M")
    period = "सुबह" if t.hour < 12 else "दोपहर" if t.hour < 16 else "शाम"
    minutes = f" {t.minute} मिनट" if t.minute else ""
    return f"{t.day} {MONTH[t.month-1]} {t.year}, {period} {HOUR[t.hour%12]} बजे{minutes}"


def hindi(message):
    slots = [hindi_slot(x) for x in re.findall(r"\d{4}-\d\d-\d\d \d\d:\d\d", message)]
    review = " अभी बदलाव नहीं हुआ है। पुष्टि के लिए स्क्रीन पर लिखा निर्देश टाइप करें।"
    if message.startswith("Review move #1") and len(slots)==2:
        return f"क्या होंडा सिटी की पहली बुकिंग {slots[0]} से बदलकर {slots[1]} कर दूँ?" + review
    if slots:
        when = slots[0]
        if message.startswith("Review cancellation of #1"):
            return f"क्या होंडा सिटी की पहली बुकिंग, {when} वाली, रद्द कर दूँ?" + review
        if message.startswith("Review new booking"):
            return f"क्या होंडा सिटी की नई बुकिंग {when} के लिए कर दूँ?" + review
        if message.startswith("Moved #1"):
            return f"पहली बुकिंग का नया समय है {when}।"
        if message.startswith("Cancelled #1"):
            return f"पहली बुकिंग रद्द हो गई। {when} का समय खाली है।"
        if message.startswith("Booking #1 for"):
            return f"पहली बुकिंग होंडा सिटी के लिए {when} की है।"
        if "is free. No booking made" in message:
            return f"{when} का समय खाली है। अभी बुकिंग नहीं हुई है।"
    saved = re.fullmatch(r"Saved #(\d+)\.",message)
    if saved:
        return f"आपकी बुकिंग हो गई है। बुकिंग नंबर {saved[1]} है।"
    for key in sorted(RESPONSES,key=len,reverse=True):
        if message.startswith(key):
            return RESPONSES[key]
    return "कृपया स्क्रीन पर पूरा संदेश पढ़ें।"


def run(args):
    import database
    from phase13 import seed
    voice = load(args.lang)
    def say(message):
        line = hindi(message) if args.lang=="hi" else phase15.spoken(message)
        print("Speaking:", line)
        play(voice, line, SCALE[args.lang])
    with TemporaryDirectory() as folder, patch.object(database,"DB_PATH",Path(folder)/"demo.db"):
        seed()
        with patch.object(phase15, "speak", say):
            phase15.run(args)


def test():
    assert "शाम चार बजे" in hindi_slot("2026-12-25 16:00")
    assert "सुबह ग्यारह बजे" in hindi_slot("2026-12-25 11:00")
    assert "दोपहर बारह बजे 30 मिनट" in hindi_slot("2026-12-25 12:30")
    assert "पुष्टि" in hindi("Review cancellation of #1 Tapas | Honda City | 2026-12-25 16:00.")
    assert "रद्द हो गई" in hindi("Cancelled #1. Released 2026-12-25 16:00.")
    assert "नंबर 3" in hindi("Saved #3.")
    print("PASS - Hindi speech formatting only")


if __name__=="__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--lang",choices=["en","hi"],default="en")
    p.add_argument("--text",action="store_true",help="Type requests and hear replies")
    p.add_argument("--seconds",type=int,choices=range(3,31),default=8)
    p.add_argument("--test",action="store_true")
    args=p.parse_args()
    if args.test:
        test()
    else:
        run(args)
