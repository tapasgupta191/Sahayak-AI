"""Windows convenience launcher. Only shuts down processes started here."""
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from urllib.request import urlopen
from contextlib import ExitStack

HOME=Path(__file__).resolve().parent
URL="http://127.0.0.1:8000"
def running(port):
    try:
        with socket.create_connection(("127.0.0.1",port),timeout=.4):
            return True
    except OSError:
        return False

def close(p):
    if p.poll() is None:
        p.terminate()
        try:p.wait(timeout=5)
        except subprocess.TimeoutExpired:p.kill()

def main():
    if "--test" in sys.argv:
        return subprocess.call([sys.executable,"sahayak.py","--test"],cwd=HOME)
    if running(8000):
        sys.exit("Port 8000 is already in use. Stop the old FastAPI app with Ctrl+C and try again.")
    with ExitStack() as stack:
        if "--text" not in sys.argv and not running(7880):
            server=Path.home()/"livekit"/"livekit-server.exe"
            if not server.exists():
                sys.exit("Start your LiveKit server manually or use Start text.cmd.")
            live=subprocess.Popen([str(server),"--dev"],cwd=server.parent)
            stack.callback(close,live)
            for _ in range(100):
                if running(7880):break
                time.sleep(.1)
            else:sys.exit("LiveKit did not start on 127.0.0.1:7880.")
        child=subprocess.Popen([sys.executable,"-u","sahayak.py",*sys.argv[1:]],cwd=HOME)
        stack.callback(close,child)
        while child.poll() is None:
            try:
                with urlopen(URL,timeout=1) as r:
                    if b"Sahayak" in r.read(2000):break
            except OSError:pass
            time.sleep(.45)
        if child.poll() is None:
            print(URL,"  Keep this window open. Press Ctrl+C to stop.")
            webbrowser.open(URL)
        return child.wait()

if __name__=="__main__":
    try:sys.exit(main())
    except KeyboardInterrupt:pass
