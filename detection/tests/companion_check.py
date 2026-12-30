"""companion.py against made-up settings folders: python tests/companion_check.py"""
import http.server, json, os, shutil, sys, tempfile, threading
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, f"{HERE}/..")
import companion
from companion import bring, files

T = tempfile.mkdtemp()
src, conf = f"{T}/src", f"{T}/conf"
at = f"{conf}/custom_components/cctv_detection"


def put(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").write(s)


bad = 0
def check(name, ok):
    global bad
    print("ok  " if ok else "FAIL", name)
    bad += not ok


put(f"{src}/__init__.py", "one"); put(f"{src}/static/panel.js", "page"); put(f"{src}/__pycache__/x.pyc", "junk")
check("no Home Assistant there: nothing is written", bring(conf, src) is None and not os.path.exists(conf))
put(f"{conf}/configuration.yaml", "")
put(f"{conf}/custom_components/other/__init__.py", "somebody else's")
check("first time", bring(conf, src) == "new" and files(at) == files(src) and not os.path.exists(f"{at}/__pycache__"))
put(f"{at}/__pycache__/y.pyc", "made by Home Assistant")
check("the same again: untouched", bring(conf, src) is None and os.path.exists(f"{at}/__pycache__/y.pyc"))
put(f"{src}/__init__.py", "two"); put(f"{at}/gone.py", "of the old version")
check("a new version replaces all of it", bring(conf, src) == "changed" and files(at) == files(src))
os.rename(at, f"{conf}/custom_components/.cctv_detection.old")
check("ended half way last time", bring(conf, src) is None and files(at) == files(src))
check("others are left alone, nothing left over", sorted(os.listdir(f"{conf}/custom_components")) == ["cctv_detection", "other"])
put(f"{at}/.git/HEAD", "x"); put(f"{at}/__init__.py", "my own work")
check("somebody develops there: untouched", bring(conf, src) is None and open(f"{at}/__init__.py").read() == "my own work")

got = []
class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        got.append((self.path, self.headers["Authorization"], json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        self.send_response(200); self.end_headers(); self.wfile.write(b"[]")
    def log_message(self, *a): pass
s = http.server.HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=s.serve_forever, daemon=True).start()
real = companion.urllib.request.Request
companion.urllib.request.Request = lambda url, *a: real(url.replace("http://supervisor", f"http://127.0.0.1:{s.server_port}"), *a)
shutil.rmtree(at); companion.bring.__defaults__ = (src,)
said = []
companion.main({"HA_CONFIG": conf, "SUPERVISOR_TOKEN": "abc"}, lambda *a: said.append(a))
check("asks for the restart", len(got) == 1 and got[0][0].endswith("persistent_notification/create") and got[0][1] == "Bearer abc" and "Restart" in got[0][2]["message"] and len(said) == 1)
companion.main({"HA_CONFIG": conf, "SUPERVISOR_TOKEN": "abc"}, lambda *a: said.append(a))
check("asks only once", len(got) == 1)
s.shutdown(); shutil.rmtree(at)
companion.main({"HA_CONFIG": conf, "SUPERVISOR_TOKEN": "abc"}, lambda *a: said.append(a))
check("no answer from Home Assistant: the detection starts all the same, the files are there", files(at) == files(src))
shutil.rmtree(T)
print("ALL OK" if not bad else f"{bad} FAILED")
sys.exit(bool(bad))
