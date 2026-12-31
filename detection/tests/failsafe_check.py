"""Offline test of the failsafe's logic: guardian.py and link.py with a simulated clock, cameras and MQTT. Touches nothing real.  py -I failsafe_check.py"""
import json, os, sys, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import guardian as G, link as L

CLOCK = [1000.0]; WALL = [1_800_000_000.0 // 3600 * 3600]
fake = types.SimpleNamespace(monotonic=lambda: CLOCK[0], time=lambda: WALL[0] + CLOCK[0] - 1000, sleep=lambda s: None, strftime=lambda *a: "", localtime=None)
G.time = L.time = fake; G.log = lambda *a: None
bad = []


def check(name, ok):
    print("ok  " if ok else "FAIL", name); ok or bad.append(name)


def msg(topic, payload, retain=False):
    return types.SimpleNamespace(topic=topic, payload=payload.encode(), retain=retain)


N = len(G.CAMS)

# guardian
cams = {c: G.ON for c in G.CAMS}; dead = set(); writes = [0]; hour = lambda: int((fake.time() // 3600) % 24)
def siren(c, muted):
    if c in dead: raise OSError("camera away")
    want = G.blank(hour(), int(fake.time() % 3600 // 60)) if muted else G.ON
    writes[0] += cams[c] != want; cams[c] = want; return want
G.siren = siren
g = object.__new__(G.Guardian); g.told, g.told_at, g.alive_at = set(), -1e9, {}; g.siren = {c: None for c in G.CAMS}; g.failed = {}; g.watched_at = None; g.doubt = False; g.round_at = CLOCK[0]; g.kick = types.SimpleNamespace(set=lambda: None)
visit = [0]; word, beats, outside = [list(G.CAMS)], [set(G.CAMS)], [False]
def run(s, ha=True):
    """s seconds: HA's word every 10 s, a sign of life every 3 s, the guardian's round every 3 s"""
    for i in range(int(s)):
        CLOCK[0] += 1
        if ha and i % 10 == 0: g.message(None, None, msg("cctv-trigger/ha/in-charge", json.dumps({"cameras": word[0]})))
        if outside[0] and CLOCK[0] >= visit[0]: outside[0] = g.visited(G.house.WATCHER) or ["none"]; visit[0] = CLOCK[0] + 300
        if i % 3 == 0:
            for c in beats[0]: g.message(None, None, msg(f"cctv-trigger/{c}/watching", "ON"))
            g.round_at = CLOCK[0]
            if g.doubt: g.doubt = False; g.siren = {c: None for c in G.CAMS}
            for c in G.CAMS: g.one(c)
quiet = lambda: {c for c in cams if cams[c] != G.ON}
def until(f, limit=100, **k):
    for n in range(limit):
        if f(): return n
        run(1, **k)
        for c in G.CAMS: g.one(c)
    return None

word[0] = []; run(30); check("nobody in charge: all sirens stay on", not quiet())
word[0] = list(G.CAMS); run(60); check("in charge, routine on the outside never seen: quiet all the same", len(quiet()) == N and not g.watched())
check("a visit from another address does not count", g.visited("192.0.2.77") is None and not g.watched())
outside[0] = True; run(12); check("in charge and watched: all quiet", len(quiet()) == N); run(8); check("the watcher is told all", len(outside[0]) == N)
cams["alley"] = G.ON; CLOCK[0] += 340; g.round_at = CLOCK[0]; visit[0] = 0; run(12); check("a late visit (the watcher may have acted): every camera is looked at again, all quiet", len(quiet()) == N)
CLOCK[0] += 61; check("guardian hangs for a minute: the watcher gets no answer and acts", g.visited(G.house.WATCHER) is None); g.round_at = CLOCK[0]; run(12)
outside[0] = True; visit[0] = 0; run(3); outside[0] = False; n = until(lambda: not g.watched(), 900); run(600); check(f"outside routine gone: noticed after {n} s, the sirens stay on our trigger", n is not None and 600 < n <= 670 and len(quiet()) == N)
outside[0] = True; visit[0] = 0; run(12); check("outside watcher back: quiet again", len(quiet()) == N)
w = writes[0]; run(600); check("no needless writes", writes[0] == w)
word[0] = ["alley"]; run(12); check("only Alley in charge: only Alley quiet", quiet() == {"alley"}); word[0] = list(G.CAMS); run(12)
n = until(lambda: not quiet(), ha=False); check(f"Home Assistant gone: all sirens back after {n} s", n is not None and n <= 30)
run(12); beats[0] = set(G.CAMS) - {"backyard"}; n = until(lambda: "backyard" not in quiet()); check(f"trigger dead on Backyard, HA has not noticed: siren back after {n} s, others quiet", n is not None and n <= 30 and len(quiet()) == N - 1); beats[0] = set(G.CAMS); run(12)
g.message(None, None, msg("cctv-trigger/ha/in-charge", '{"cameras": ["alley"]}', True)); check("an old stored word is ignored", len(g.told) == N)
g.message(None, None, msg("cctv-trigger/ha/in-charge", 'rubbish')); check("a broken word is ignored", len(g.told) == N)
dead.add("alley"); word[0] = []; run(12); check("camera away while giving back: reported as failed", "alley" in g.failed and quiet() == {"alley"}); dead.clear(); run(4); check("camera back: siren back too", not quiet() and not g.failed)
word[0] = list(G.CAMS); run(12); ok = True; gaps = []; run(7 * 60)
for m in range(3 * 60):  # 3 hours, minute by minute
    run(60); t = cams["alley"]; h = hour(); ok &= t[h] == "0"
    k = next(x for x in range(1, 5) if t[(h + x) % 24] == "1"); gaps.append(k * 60 - int(fake.time() % 3600 // 60))
check("the current hour is always quiet, also across the hour", ok)
check(f"server AND outside die at any minute: camera sirens back by themselves after {min(gaps)} to {max(gaps)} min", 9 <= min(gaps) and max(gaps) <= 71)
check("the blank hours are at most 2 a day", all(cams[c].count("0") in (7, 14) for c in cams))

# the cameras' own phone notifications (switch "Reolink notifies too"), with cameras that have their own hours
import tempfile
folder = tempfile.mkdtemp(); G.KEEP = os.path.join(folder, "push.json")
NIGHT = "".join("1" if h < 7 or h > 20 else "0" for h in range(24)) * 7
VEH = G.house.having("vehicles"); box, away, asked = {}, set(), [0]
for c in G.CAMS:
    for ip, ch, rec in G.places(c):
        box[ip, ch] = {"enable": 0 if rec else 1, "table": {"AI_PEOPLE": NIGHT if c == "alley" else G.ON, "AI_VEHICLE": G.ON if c in VEH else "0" * 168, "AI_DOG_CAT": G.ON, "MD": "0" * 168}}
class Camera:
    def __init__(self, ip): self.ip = ip
    def __enter__(self): asked[0] += 1; return self
    def __exit__(self, *a): pass
    def call(self, cmd, p):
        if self.ip in away: raise OSError("camera away")
        if cmd == "GetTime": return {"Time": {"hour": hour(), "min": int(fake.time() % 3600 // 60)}}
        if cmd == "GetPushV20": b = box[self.ip, p["channel"]]; return {"Push": {"enable": b["enable"], "schedule": {"channel": p["channel"], "table": dict(b["table"])}}}
        assert cmd == "SetPushV20" and set(p["Push"]) == {"schedule"}, "only the hours are ever sent"
        t = p["Push"]["schedule"]; assert set(t["table"]) <= {"AI_PEOPLE", "AI_VEHICLE"}; box[self.ip, t["channel"]]["table"].update(t["table"]); return {}
G.Reolink = Camera
first = json.dumps(sorted((str(k), v) for k, v in box.items())); same = lambda: json.dumps(sorted((str(k), v) for k, v in box.items())) == first
at = lambda c, kind="AI_PEOPLE": box[G.CAMS[c], G.house.CHANNEL[c]]["table"][kind]
def fresh():
    g.push, g.pushed, g.push_failed, g.push_again = G.Push(G.KEEP), {c: None for c in G.CAMS}, set(), {}
g.only_ours, g.called, g.c = False, None, types.SimpleNamespace(publish=lambda *a: None); fresh()
class Kick:
    def set(self): pass
g.kick = Kick(); one = g.one
def both(c): one(c); g.one_push(c)
g.one = both
word[0], beats[0] = list(G.CAMS), set(G.CAMS); run(60); check("both wanted: no camera is ever asked", asked[0] == 0 and same())
g.message(None, None, msg("cctv-trigger/reolink-messages/set", "OFF", True)); run(6)
check("only ours: this hour is empty for people on every camera", len(g.push_quiet()) == N and all(at(c)[hour()] == "0" for c in G.CAMS))
check("vehicles only where we report vehicles; animals and movement untouched", all((at(c, "AI_VEHICLE")[hour()] == "0") for c in VEH) and all(b["table"]["AI_DOG_CAT"] == G.ON and b["table"]["MD"] == "0" * 168 for b in box.values()))
check("a recorder that does not notify is left alone", all(b["table"]["AI_PEOPLE"] != "" and (b["enable"] or b["table"]["AI_PEOPLE"].count("0") in (0, NIGHT.count("0"))) for b in box.values()))
ok = True
for m in range(26 * 6): run(30); CLOCK[0] += 570; run(3); run(15); ok &= all(at(c)[hour()] == "0" for c in G.CAMS) and all(at(c).count("0") <= 14 for c in G.CAMS if c != "alley")
check("26 hours long: the current hour is empty, never more than two a day", ok)
check("own hours of the owner stay as they were", all(n == "0" for n, o in zip(at("alley"), NIGHT) if o == "0"))
n = next((i for i in range(60) if run(1, ha=False) or same()), None); check(f"Home Assistant gone: everything exactly as before after {n} s", n is not None and n <= 30 and not g.push.kept)
run(12); check("Home Assistant back: quiet again", len(g.push_quiet()) == N)
fresh(); g.only_ours = False; run(6); check("restarted while quiet, meanwhile switched to both: exactly as before", same())
g.only_ours = True; run(6); t = box[G.CAMS["backyard"], G.house.CHANNEL["backyard"]]["table"]; later = (hour() + 5) % 24; t["AI_PEOPLE"] = "".join("0" if i % 24 == later else x for i, x in enumerate(t["AI_PEOPLE"]))
g.only_ours = False; run(6); check("changed in Reolink's app meanwhile: the change stays, our empty hour comes back", at("backyard") == "".join("0" if i % 24 == later else "1" for i in range(168))); t["AI_PEOPLE"] = G.ON; check("  and nothing else changed", same())
g.only_ours = True; away.add(G.CAMS["alley"]); run(6); check("a camera away: reported, the others quiet", g.push_failed == {"alley"} and len(g.push_quiet()) == N - 1); away.clear(); CLOCK[0] += 61; run(6); check("it is back: quiet too", len(g.push_quiet()) == N and not g.push_failed)
away.add(G.CAMS["alley"]); g.only_ours = False; run(9); check("away while giving back: reported", g.push_failed == {"alley"}); away.clear(); run(6); check("back: exactly as before", same() and not g.push_failed)
# the power goes at the worst moment: written down, but the camera not yet or just changed
g.only_ours = True; run(6); CLOCK[0] += 3600 * 3; old = Camera.call
def cut(self, cmd, p):
    if cmd == "SetPushV20": raise OSError("power gone")
    return old(self, cmd, p)
Camera.call = cut; run(15); Camera.call = old; fresh(); g.only_ours = False; run(6); check("power gone between writing down and changing the camera: no hour is lost", same())
G.KEEP = os.path.join(folder, "missing", "push.json"); fresh(); g.only_ours = True; run(6); check("nowhere to write it down: the cameras stay as they are", same() and len(g.push_failed) == N)
w, G.SIRENS = [], False; g.c = types.SimpleNamespace(publish=lambda *a: w.append(a[1])); g.only_ours = False; g.call_out(); g.only_ours = True; g.call_out(); g.call_out(); check("without sirens it is only missed while it keeps something quiet", w == ["idle", "online"]); G.SIRENS = True

# link: when does a camera count as watched?
l = L.Link(["a", "b"], [], lambda *x: None)
check("never judged a picture: not watched", not l.watching("a"))
l.looked("a"); check("just judged: watched", l.watching("a")); CLOCK[0] += L.STALE_S + 1; check(f"no picture for {L.STALE_S} s: not watched", not l.watching("a"))
l.looked("a"); l.error("a"); check("error: not watched at once", not l.watching("a")); l.looked("a"); check("a good picture right after an error is not enough", not l.watching("a"))
CLOCK[0] += L.ERROR_S + 1; l.looked("a"); check("watched again after the error time", l.watching("a"))
print("ALL OK" if not bad else f"{len(bad)} FAILED"); sys.exit(bool(bad))
