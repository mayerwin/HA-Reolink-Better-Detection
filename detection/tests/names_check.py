"""Offline test of the name fallback (pictures.py, Names and look): Porch takes the name just seen at Driveway only when it recognises nobody itself. Simulated clock,
pictures and faces, nothing real. Needs cv2, numpy, PIL and paho (they are in the image):  python names_check.py"""
import json, os, sys, tempfile, threading, types
import numpy as np
os.environ.update(DATA=tempfile.mkdtemp(), HOUSE=os.environ.get("HOUSE") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "example"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pictures as P
os.makedirs(f"{P.DATA}/faces", exist_ok=True)

NOW, bad = [1_800_000_000.0], []
P.time = types.SimpleNamespace(time=lambda: NOW[0], strftime=lambda *a: "", monotonic=lambda: NOW[0], sleep=lambda s: None)
P.log = lambda *a: None
E1 = {"sam": np.eye(512)[0], "stranger": np.eye(512)[1], "blurred sam": np.eye(512)[0] * .38 + np.eye(512)[2] * .925, "nobody": None}


class Faces:
    names = np.array(["Sam"])
    def find(self, img, size): return [] if self.sees == "nobody" else [(0.9, np.array([10., 10., 60., 70.]), np.zeros((5, 2)))]
    def describe(self, img, pts): return E1[self.sees]
    def like(self, e, name): return float(E1["sam"] @ e)
    def who(self, e): s = self.like(e, "Sam"); return ("Sam" if s >= .45 else None), s
    def quality(self, *a): return 50.0


def make():
    p = object.__new__(P.Pictures)
    p.names, p.latest, p.boxes, p.busy, p.said, p.faces = P.Names(), {}, {}, set(), [], Faces()
    p.c = types.SimpleNamespace(publish=lambda t, m, *a: p.said.append((t.split("/")[1], json.loads(m)["who"])) if t.endswith("/who") else None)
    p.visit = lambda e, who=None: None
    return p


def visit(p, cam, sees, at=0.0, start=True):
    """One visit of 25 s: the clock runs with the pictures, one every 0.5 s."""
    NOW[0] += at
    e = {"id": f"{cam}-{int(NOW[0])}-person", "cam": cam, "kind": "person", "t": NOW[0], "boxes": [[.4, .4, .5, .8]]}
    p.latest[cam] = e["id"]
    def pictures(c, since):
        for i in range(50):
            NOW[0] += .5
            p.faces.sees = sees(i) if callable(sees) else sees
            yield NOW[0], lambda: np.zeros((1000, 2000, 3), np.uint8), True
    p.pictures = pictures
    p.look(e)
    return e


def check(name, got, want):
    print("ok  " if got == want else "FAIL", name, "" if got == want else f"\n     got  {got}\n     want {want}")
    got == want or bad.append(name)


S = "Sam (seen at Driveway)"
p = make(); visit(p, "driveway", "sam"); visit(p, "porch", "nobody"); check("Driveway first, Porch sees no face", p.said, [("driveway", "Sam"), ("porch", S)])
p = make(); visit(p, "porch", "nobody"); visit(p, "driveway", "sam"); check("Porch first: the name comes later", p.said, [("porch", "no face seen"), ("driveway", "Sam"), ("porch", S)])
p = make(); visit(p, "driveway", "sam"); visit(p, "porch", "stranger"); check("somebody else's face at Porch: stays unknown", p.said[1:], [("porch", "unknown")])
p = make(); visit(p, "porch", "stranger"); visit(p, "driveway", "sam"); check("the same, Porch first", p.said, [("porch", "unknown"), ("driveway", "Sam")])
p = make(); visit(p, "driveway", "sam"); visit(p, "porch", "blurred sam"); check("a poor picture of the same person", p.said[1:], [("porch", S)])
p = make(); visit(p, "driveway", "sam"); visit(p, "porch", "sam"); check("Porch recognises by itself: its own name", p.said[1:], [("porch", "Sam")])
p = make(); visit(p, "driveway", "sam"); visit(p, "porch", lambda i: "sam" if i > 21 else "nobody"); check("first the fallback, then recognised by itself", p.said[1:], [("porch", S), ("porch", "Sam")])
p = make(); visit(p, "driveway", "sam"); visit(p, "porch", "nobody", at=120); check("too long ago: no name", p.said[1:], [("porch", "no face seen")])
p = make(); visit(p, "porch", "nobody"); visit(p, "driveway", "sam", at=120); check("much later at Driveway: no name", p.said, [("porch", "no face seen"), ("driveway", "Sam")])
p = make(); visit(p, "driveway", "stranger"); visit(p, "porch", "nobody"); check("Driveway knows nobody either", p.said, [("driveway", "unknown"), ("porch", "no face seen")])
p = make(); visit(p, "porch", "sam"); visit(p, "driveway", "nobody"); check("never the other way round", p.said, [("porch", "Sam"), ("driveway", "no face seen")])
p = make(); visit(p, "porch", "nobody"); p.latest["porch"] = "porch-new-person"; visit(p, "driveway", "sam"); check("a newer visit at Porch: the old one is not said again", p.said[2:], [])
print("ALL OK" if not bad else f"{len(bad)} FAILED")
raise SystemExit(bool(bad))
