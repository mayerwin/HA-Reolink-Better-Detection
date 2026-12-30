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

# link: when does a camera count as watched?
l = L.Link(["a", "b"], [], lambda *x: None)
check("never judged a picture: not watched", not l.watching("a"))
l.looked("a"); check("just judged: watched", l.watching("a")); CLOCK[0] += L.STALE_S + 1; check(f"no picture for {L.STALE_S} s: not watched", not l.watching("a"))
l.looked("a"); l.error("a"); check("error: not watched at once", not l.watching("a")); l.looked("a"); check("a good picture right after an error is not enough", not l.watching("a"))
CLOCK[0] += L.ERROR_S + 1; l.looked("a"); check("watched again after the error time", l.watching("a"))
print("ALL OK" if not bad else f"{len(bad)} FAILED"); sys.exit(bool(bad))
