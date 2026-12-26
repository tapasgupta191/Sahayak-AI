"""Local operator correction for a misheard vehicle. Run with the app closed."""
from pathlib import Path
from contextlib import closing
from getpass import getpass
from reception import Reception, MODELS, key

def correct(bot,token,model,approve):
    if not bot.ready or model not in MODELS:raise ValueError("Select a listed model and open your profile.")
    car="Honda "+model
    with closing(bot.db()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        rows=db.execute("SELECT token,car FROM visits WHERE account=?",(bot.account,)).fetchall()
        if not any(r["token"]==token for r in rows):raise ValueError("Token does not belong to this profile.")
        if not all(r["car"]==bot.car for r in rows):raise ValueError("Profile has inconsistent vehicles.")
        if not approve(f"{bot.name} | {bot.car} -> {car} | ALL tokens in this vehicle profile: "+", ".join(str(r["token"]) for r in rows)):return False
        db.execute("UPDATE profiles SET car=? WHERE account=?",(car,bot.account))
        db.execute("UPDATE visits SET car=?,version=version+1 WHERE account=?",(car,bot.account))
    bot.car=car
    return True

if __name__=="__main__":
    bot=Reception(Path(__file__).with_name("sahayak.sqlite3"))
    if not bot.restore(getpass("Private return code (hidden): ")):raise SystemExit("Code not found.")
    try:
        token=int(input("Booking token number: "))
        print(", ".join(MODELS))
        name=input("Correct model, for example Amaze or Elevate: ").strip().lower().removeprefix("honda ")
        chosen=next((m for m in MODELS if key(m)==key(name)),None)
        ok=correct(bot,token,chosen,lambda msg:input(msg+"\nType CORRECT to approve, or press Enter to discard: ")=="CORRECT")
        print("Model corrected. Times and booking numbers are unchanged." if ok else "No change.")
    except ValueError as exc: print(exc)
