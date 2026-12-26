"""Run locally as the desk operator, with Sahayak closed."""
from pathlib import Path
from contextlib import closing
from reception import Reception
import secrets

def migrate(path):
    bot=Reception(path)
    with closing(bot.db()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        groups=db.execute("SELECT DISTINCT owner,car FROM visits WHERE account IS NULL").fetchall()
        for name,car in groups:
            account=secrets.token_hex(10)
            db.execute("INSERT INTO profiles VALUES(?,?,?)",(account,name,car))
            db.execute("UPDATE visits SET account=? WHERE owner=? AND car=? AND account IS NULL",(account,name,car))
        return [tuple(row) for row in db.execute("SELECT name,car,account FROM profiles")]
if __name__=="__main__":
    print("Private local operator report. Do not share the screen or copy into chat.")
    for name,car,code in migrate(Path(__file__).with_name('sahayak.sqlite3')):
        print(name,car,code,sep=" | ")
