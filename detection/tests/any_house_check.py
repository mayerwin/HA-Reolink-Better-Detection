"""Offline test for houses that are not ours: settings written by setup.py from cameras that only exist here, then everything that has to work without what is special to
our house (person heights, clock, learned cat check, faces, NPU counter). Needs cv2, numpy, PIL, paho:  python any_house_check.py"""
import json, os, subprocess, sys, tempfile, types

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
os.environ.update(HOUSE=f"{D}/house", CAT_DIR=f"{D}/none", FACES=f"{D}/none", DATA=f"{D}/data", LOGS=f"{D}/data", SNAPS=f"{D}/data/snaps", REOLINK_USER="u", REOLINK_PASSWORD="p@ss/word", DEVICE="CPU")
os.makedirs(f"{D}/data/snaps")
sys.path.insert(0, APP)
bad = []


def check(name, ok, more=""):
    print("ok  " if ok else "FAIL", name, "" if ok else more)
    ok or bad.append(name)


asked = []
grid = "1" * 40 * 10 + "0" * 40 * 14


class Fake:
    """A recorder with three cameras (one off line, one too old to tell its area) and a camera by itself."""
    def __init__(self, ip): self.ip = ip
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def call(self, cmd, p):
        asked.append(cmd)
        ch = p.get("channel")
        if cmd == "GetDevInfo": return {"DevInfo": {"channelNum": 8 if self.ip == "rec" else 1}}
        if cmd == "GetChannelstatus": return {"status": [{"channel": 0, "name": "Front Door", "online": 1}, {"channel": 1, "name": "Old", "online": 0}, {"channel": 4, "name": "Barn", "online": 1}]}
        if cmd == "GetDevName": return {"DevName": {"name": "Barn"}}
        if cmd == "GetEnc": return {"Enc": {"mainStream": {"size": "2560*1920"} if ch == 0 else {"width": 3840, "height": 2160}, "subStream": {"size": "640*480"} if ch == 0 else {"width": 640, "height": 360}}}
        if cmd == "GetMdAlarm":
            if ch == 4: raise RuntimeError("not supported")
            return {"MdAlarm": {"scope": {"cols": 40, "rows": 24, "table": grid}}}
        raise AssertionError(cmd)


import setup
h, areas = setup.house(["rec", "alone"], vehicles=["barnb"], session=Fake)
C = h["cameras"]
check("cameras found, off line ones left out, no name twice", list(C) == ["frontdoor", "barn", "barnb"], C)
check("channel and sizes", C["barn"] == {"host": "rec", "channel": 4, "small": [640, 360], "big": [3840, 2160]} and C["frontdoor"]["small"] == [640, 480], C)
check("vehicles where wanted", C["barnb"].get("vehicles") is True and "vehicles" not in C["barn"])
check("the camera's own area", areas["frontdoor"]["grid"][0] == "1" * 40 and areas["frontdoor"]["grid"][-1] == "0" * 40 and "barn" not in areas)
check("only commands that read", set(asked) <= set(setup.COMMANDS), asked)
try:
    setup.house(["alone"], faces=["attic"], session=Fake); check("a name that does not exist is refused", False)
except SystemExit as x:
    check("a name that does not exist is refused", "attic" in str(x))
setup.write(os.environ["HOUSE"], h, areas)
r = subprocess.run([sys.executable, f"{APP}/house.py"], capture_output=True, text=True, env=os.environ)
check("house.py finds the settings good", r.returncode == 0, r.stdout + r.stderr)

by_hand = json.loads(json.dumps(h)); by_hand["recorder"] = "rec"; by_hand["cameras"]["frontdoor"]["clock"] = [0, 0, .3, .1]
by_hand["cameras"]["mine"] = by_hand["cameras"].pop("barn")  # renamed by hand
m = setup.merge(by_hand, setup.house(["rec"], session=Fake)[0])
check("other addresses: what was added by hand stays, cameras that went are gone", list(m["cameras"]) == ["frontdoor", "mine"] and m["cameras"]["frontdoor"]["clock"] and m["recorder"] == "rec", m)
os.makedirs(f"{D}/choose"); setup.write(f"{D}/choose", by_hand, {})
wrong = setup.choose(f"{D}/choose", ["mine", "attic"], None); got = json.load(open(f"{D}/choose/house.json"))
check("vehicles chosen later; a wrong name is only reported", wrong == ["attic"] and got["cameras"]["mine"]["vehicles"] is True and "vehicles" not in got["cameras"]["barnb"] and got["recorder"] == "rec", got)

import cv2, numpy as np
import house, core, catcheck, feed, faces, answers, areas as A
check("addresses of the streams", feed.url("barn", "sub").endswith("@rec:554/Preview_05_sub") and feed.url("barnb", "main").endswith("@alone:554/Preview_01_main") and "p%40ss%2Fword" in feed.url("barn", "sub"))
check("no area file: everything counts", core.area_share("barn", [0, 0, 1, 1]) == 1 and core.in_area("barn", .99, .99) and not core.in_area("frontdoor", .5, .9))
check("no person heights: from 40 px up counts", core.size_ok("barn", [.1, .1, .2, .9]) and not core.size_ok("barn", [.1, .1, .2, .11]) and not core.tiny_at_edge("barn", [.4, .95, .5, 1]))

w, rng = core.Wake("barn", (160, 284)), np.random.default_rng(1)
base = cv2.GaussianBlur(rng.integers(60, 190, (160, 284), np.uint8), (9, 9), 0)
quiet = [w(np.clip(base + rng.normal(0, 1, base.shape), 0, 255).astype(np.uint8)) for _ in range(60)]
moving = []
for i in range(30):
    g = base.copy(); cv2.rectangle(g, (20 + i * 6, 60), (34 + i * 6, 110), 230, -1); moving.append(w(g))
check("wakes without a clock box, and only for what moves", not any(quiet[10:]) and any(moving), [sum(quiet), sum(moving)])

cat = catcheck.CatCheck()
check("cat check without the learned part is undecided", cat.look(np.zeros((360, 640, 3), np.uint8), [.2, .2, .4, .8]) == (0.0, 1.0))

y = object.__new__(core.Yolo); y.h, y.w, y.seen = 768, 1376, []
def look(img): y.seen.append(img.shape); return [["person", .9, .25, .5, .5, 1.0], ["person", .9, .9, .1, .95, .3]]
y.look = look
b = y(np.zeros((480, 640, 3), np.uint8)); w4 = round(480 * 1376 / 768)
check("4:3 picture: grey at the side, box back in the picture's own shares, nothing outside", y.seen[-1] == (480, w4, 3) and len(b) == 1 and abs(b[0][2] - .25 * w4 / 640) < 1e-3 and b[0][5] == 1.0, [y.seen, b])
b = y(np.zeros((640, 480, 3), np.uint8)); check("upright picture (door)", y.seen[-1] == (640, round(640 * 1376 / 768), 3), y.seen)
for s in ((512, 896), (360, 640)):
    y(np.zeros((*s, 3), np.uint8)); check(f"{s[1]} x {s[0]}: as it is", y.seen[-1] == (*s, 3))

check("no face models: nobody is looked for", not faces.there())
f = faces.Faces(); check("nobody named yet: nobody is recognised", f.who(np.ones(512, np.float32) / 512 ** .5) == (None, 0.0) and f.like(np.ones(512), "Sam") == 0.0)
with open(f"{D}/data/stats.jsonl", "w") as o:
    for i in range(40):
        t = 1_800_000_000 + i * 60
        o.write(json.dumps({"t": t, "cam": "barn", "frames": 300}) + "\n" + json.dumps({"t": t, "cam": "all", "cpu_s": i * 6.0, "mem_mb": 900}) + "\n")
d = answers.day(1); check("numbers for the panel without an NPU", any(x == 0.1 for x in d["cpu"]) and all(x is None for x in d["npu"]), d)

import start
opt = f"{D}/options.json"; json.dump({"cameras": ["192.0.2.5", "192.0.2.6"], "vehicles": ["barn"], "faces": [], "reolink_user": "admin", "reolink_password": "x", "mqtt_host": "192.0.2.1", "mqtt_port": 1884, "sirens": True}, open(opt, "w"))
e = start.settings({"OPTIONS": opt, "DATA": "/data"})
check("add-on options", (e["CAMERAS"], e["VEHICLES"], e["SIRENS"], e["MQTT_PORT"], e["DEVICE"], e["HOUSE"]) == ("192.0.2.5 192.0.2.6", "barn", "1", "1884", "AUTO", "/data/house") and "FACES" not in e, e)
check("three programs; the guardian leaves the sirens alone unless wanted", list(start.programs(e)) == ["trigger", "pictures", "guardian"] and [start.programs({**e, "SIRENS": x})["guardian"]["SIRENS"] for x in ("1", "0", "")] == ["1", "0", "0"])
if os.name == "posix":  # start.py with stand-ins for the programs: the pictures crash once, then everything is told to stop
    import shutil, signal, time
    A = f"{D}/app"; os.makedirs(A); [shutil.copy(f"{APP}/{n}.py", A) for n in ("start", "setup", "companion")]
    for n, code in {"house": "", "guardian": '''class Reolink:
    def __init__(s, ip): s.ip = ip
    def __enter__(s): return s
    def __exit__(s, *a): pass
    def call(s, cmd, p):
        if s.ip.endswith(".9"): raise OSError("no such camera")
        if cmd == "GetMdAlarm": raise RuntimeError
        return {"GetDevInfo": {"DevInfo": {}}, "GetDevName": {"DevName": {"name": "Barn " + "abcdefghi"[int(s.ip[-1])]}}, "GetEnc": {"Enc": {"mainStream": {"size": "2560*1920"}, "subStream": {"size": "640*480"}}}}[cmd]
''',
                    "trigger": "import signal,sys,time; signal.signal(15, lambda *a: (print('trigger ends well', flush=True), sys.exit())); print('trigger runs', flush=True); time.sleep(60)",
                    "pictures": "import os,sys,time; print('pictures run', flush=True); f = os.environ['DATA'] + '/once'; first = not os.path.exists(f); open(f, 'w'); first and sys.exit(3); time.sleep(60)"}.items():
        open(f"{A}/{n}.py", "w").write(code)
    e = {k: v for k, v in os.environ.items() if k not in ("HOUSE", "CAT_DIR", "FACES", "LOGS", "SNAPS")}
    e.update(DATA=f"{D}/one", BIG=f"{D}/big", MQTT_HOST="b", CAMERAS="192.0.2.5,192.0.2.6", VEHICLES="", OPTIONS="none")
    def run(s, **more):
        global t
        p = subprocess.Popen([sys.executable, f"{A}/start.py"], env={**e, **more}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True); time.sleep(s); p.send_signal(signal.SIGTERM); t = time.monotonic(); text = p.communicate(timeout=20)[0]
        return p, text, time.monotonic() - t, {n: (c["host"][-1], c.get("vehicles", False)) for n, c in json.load(open(f"{D}/one/house/house.json"))["cameras"].items()}
    p, text, took, cams = run(6)
    check("one container: the cameras were asked", cams == {"barnf": ("5", False), "barng": ("6", False)}, cams)
    check("only the program that crashed is started again", text.count("trigger runs") == 1 and text.count("pictures run") == 2, text)
    check("a stop reaches the programs, and quickly", "trigger ends well" in text and p.returncode == 0 and took < 5, text)
    good = open(f"{A}/trigger.py").read()
    open(f"{A}/trigger.py", "w").write("import os,signal; x = os.environ.get('ONEDNN_MAX_CPU_ISA'); print('trigger with', x, flush=True); x == 'SSE41' or os.kill(os.getpid(), signal.SIGILL); signal.pause()")
    text = run(16)[1]; open(f"{A}/trigger.py", "w").write(good)
    check("an instruction that the processor refuses: simpler ones", [f"trigger with {x}" in text for x in ("None", "AVX2", "SSE41")] == [True] * 3 and text.count("trigger with") == 3, text)
    _, text, _, cams = run(2, VEHICLES="Barn F,attic")
    check("vehicles filled in after the first start", cams == {"barnf": ("5", True), "barng": ("6", False)} and "attic" in text and "asking" not in text, (cams, text))
    _, text, _, cams = run(2, CAMERAS="192.0.2.6 192.0.2.7")
    check("other cameras later", cams == {"barng": ("6", False), "barnh": ("7", False)}, (cams, text))
    _, text, _, cams = run(2, CAMERAS="192.0.2.9")
    check("a wrong address later: the cameras of before go on", cams == {"barng": ("6", False), "barnh": ("7", False)} and "trigger runs" in text, (cams, text))
said = []
c = types.SimpleNamespace(username_pw_set=lambda *a: said.append(a), connect_async=lambda *a: said.append(a))
os.environ.update(MQTT_HOST="b", MQTT_USER="", MQTT_PORT=""); house.broker(c, 30); os.environ.update(MQTT_USER="me", MQTT_PASSWORD="pw", MQTT_PORT="1884"); house.broker(c, 15)
check("broker with and without a login", said == [("b", 1883, 30), ("me", "pw"), ("b", 1884, 15)], said)
print("ALL OK" if not bad else f"{len(bad)} FAILED"); sys.exit(bool(bad))
