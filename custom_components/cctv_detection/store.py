"""The faces, kept in one SQLite file: /config/cctv_faces/faces.db (inside Home Assistant's own backup). Pictures of the faces are in it; the whole camera picture
is /media/cctv_faces/<visit>.jpg, one per visit, only for looking.

A face is new, known (it has a name) or junk (not a face). New ones are shown under "To review", or under "Filtered out" when the quality is below the owner's
limit, it looks like something they called "not a face", or nothing in it is a face. That is worked out when somebody looks, so a changed setting counts at once.
The same as frigate-better-face-recognition did."""
from __future__ import annotations

import os
import sqlite3
import threading
import time

import numpy as np

DEFAULTS = {"match": 0.45, "junk": 0.5, "quality": 40, "auto_junk": 1, "auto_name": 0, "keep_filtered": 90, "keep_review": 365}
LIMITS = {"match": (0.2, 0.9), "junk": (0.2, 0.9), "quality": (0, 100), "auto_junk": (0, 1), "auto_name": (0, 1), "keep_filtered": (0, 3650), "keep_review": (0, 3650)}
PER_PERSON = 200  # so many of a person's pictures, the best ones, go to the detection
SAME_FACE = 0.5  # pictures of one visit that are this alike are one card
# Groups of the same person over all visits: a picture joins the group whose middle it is SAME_FACE like; groups whose middles are ONE_PERSON alike are one person
# seen in two ways (less alike ones may be, but that is for the one who looks).
ONE_PERSON, LEAST = 0.75, 3


def _unit(rows):
    x = np.frombuffer(b"".join(rows), np.float16).astype(np.float32).reshape(-1, 512)
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-6)


class Store:
    """Everything here blocks: call it in the executor."""

    def __init__(self, folder: str, scenes: str):
        self.folder, self.scenes, self.lock = folder, scenes, threading.RLock()
        self.db: sqlite3.Connection | None = None

    def open(self):
        os.makedirs(self.folder, exist_ok=True)
        os.makedirs(self.scenes, exist_ok=True)
        self.db = sqlite3.connect(f"{self.folder}/faces.db", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            pragma journal_mode=delete;
            create table if not exists faces(id text primary key, visit text, cam text, t real, state text not null default 'new', name text collate nocase, keep integer not null default 0,
                q real, det real, guess text, like real, emb blob, jpg blob, scene integer not null default 0, box text);
            create index if not exists by_state on faces(state, name);
            create index if not exists by_visit on faces(visit);
            create table if not exists meta(k text primary key, v);""")
        self.db.commit()

    def close(self):
        with self.lock:
            self.db.close()

    # --- settings and small things
    def meta(self, k, v=None):
        with self.lock:
            if v is not None:
                self.db.execute("insert or replace into meta values(?,?)", (k, v))
                self.db.commit()
            r = self.db.execute("select v from meta where k=?", (k,)).fetchone()
            return r[0] if r else None

    def settings(self):
        with self.lock:
            have = {r["k"][4:]: r["v"] for r in self.db.execute("select k,v from meta where k like 'set:%'")}
        return {**DEFAULTS, **have}

    def set(self, k, v):
        lo, hi = LIMITS[k]  # KeyError = unknown setting
        self.meta(f"set:{k}", type(DEFAULTS[k])(min(hi, max(lo, float(v)))))

    # --- faces
    def add(self, d: dict, emb: bytes, jpg: bytes, scene: bytes | None = None, name: str | None = None):
        """True when it is new. A face with a name is known at once."""
        if emb is not None and len(emb) != 1024:
            return False
        with self.lock:
            if self.db.execute("select 1 from faces where id=?", (d["id"],)).fetchone() or self.db.execute("select 1 from meta where k=?", (f"gone:{d['id']}",)).fetchone():
                return False
            visit = d.get("visit") or d["id"]
            if scene:
                with open(f"{self.scenes}/{visit}.jpg", "wb") as f:
                    f.write(scene)
            s = self.settings()
            if name is None and s["auto_name"] and emb is not None:
                names, E, J = self.known()
                e = _unit([emb])[0]
                if len(names) and not (len(J) and (J @ e).max() >= s["junk"]) and (d.get("q") is None or d["q"] >= s["quality"]) and (E @ e).max() >= s["match"]:
                    name = names[int((E @ e).argmax())]
            self.db.execute("insert into faces(id,visit,cam,t,state,name,q,det,guess,like,emb,jpg,scene,box) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (d["id"], visit, d.get("cam"), d.get("t"), "known" if name else "new", name, d.get("q"), d.get("det"), d.get("guess"), d.get("like"), emb, jpg, int(os.path.exists(f"{self.scenes}/{visit}.jpg")),
                 ",".join(map(str, d["box"])) if d.get("box") else None))
            self.db.commit()
            return True

    def known(self):
        """(names, their numbers, the numbers of what is no face)"""
        with self.lock:
            k = self.db.execute("select name,emb from faces where state='known' and emb is not null order by name").fetchall()
            j = self.db.execute("select emb from faces where state='junk' and emb is not null").fetchall()
        return [r["name"] for r in k], _unit([r["emb"] for r in k]), _unit([r["emb"] for r in j])

    def gallery(self):
        """What the detection needs to give names: the best PER_PERSON pictures of everybody."""
        with self.lock:
            k = self.db.execute("""select name,emb from (select name,emb,row_number() over(partition by name order by coalesce(q,50) desc) as n from faces
                where state='known' and emb is not null) where n<=? order by name""", (PER_PERSON,)).fetchall()
            j = self.db.execute("select emb from faces where state='junk' and emb is not null order by t desc limit 500").fetchall()
        return [r["name"] for r in k], b"".join(r["emb"] for r in k), b"".join(r["emb"] for r in j)

    def sort_new(self):
        """(to review, filtered out): lists of dicts, newest first, with who it looks like by today's known faces."""
        s = self.settings()
        with self.lock:
            rows = [dict(r) for r in self.db.execute("select id,visit,cam,t,keep,q,det,scene,box,emb from faces where state='new' order by t desc")]
        names, E, J = self.known()
        got = [r for r in rows if r["emb"] is not None]
        X = _unit([r["emb"] for r in got])
        near, junk = np.zeros(len(got), np.float32), np.zeros(len(got), np.float32)
        who = np.zeros(len(got), int)
        for a in range(0, len(got), 2000):  # in parts: Home Assistant has little memory
            p = X[a:a + 2000]
            if len(E):
                m = p @ E.T
                who[a:a + 2000], near[a:a + 2000] = m.argmax(1), m.max(1)
            if len(J):
                junk[a:a + 2000] = (p @ J.T).max(1)
        for i, r in enumerate(got):
            r["i"], r["like"] = i, round(float(near[i]), 2)
            r["who"] = names[who[i]] if len(names) and near[i] >= s["match"] else None
        review, out = [], []
        for r in rows:
            i = r.pop("i", None)
            r["why"] = None if r["keep"] else "no face" if i is None else "low quality" if r["q"] is not None and r["q"] < s["quality"] else "like junk" if s["auto_junk"] and junk[i] >= s["junk"] else None
            r["i"] = i
            (out if r["why"] else review).append(r)
        return review, out, X

    def review(self):
        """One card per visit and face: the best picture first, the others behind it."""
        rows, out, X = self.sort_new()
        cards, by = [], {}
        for r in sorted(rows, key=lambda r: -(r["q"] if r["q"] is not None else 50)):
            e = X[r["i"]] if r["i"] is not None else None
            c = next((c for c in by.get(r["visit"], []) if e is not None and c["e"] is not None and float(c["e"] @ e) >= SAME_FACE), None)
            if c is None:
                c = {"e": e, "faces": []}
                by.setdefault(r["visit"], []).append(c)
                cards.append(c)
            c["faces"].append(r)
        cards = [c["faces"] for c in cards]
        cards.sort(key=lambda f: -max(r["t"] or 0 for r in f))
        return cards, out

    def groups(self):
        """Who comes again and again, over all visits: [{"who", "like", "visits", "days", "first", "last", "faces"}], biggest first. "faces" starts with the ones least like
        the rest: a stranger who slipped in is there. Groups under LEAST pictures are left to the review by visit."""
        rows, _, X = self.sort_new()
        rows = sorted((r for r in rows if r["i"] is not None), key=lambda r: -(r["q"] if r["q"] is not None else 50))
        if not rows:
            return []
        E, S, unit, G = X[[r["i"] for r in rows]], np.zeros((64, 512), np.float32), np.zeros((64, 512), np.float32), []
        for n, e in enumerate(E):
            s = unit[:len(G)] @ e
            g = int(s.argmax()) if len(G) else -1
            if g < 0 or s[g] < SAME_FACE:
                g = len(G)
                G.append([])
                if g == len(S):
                    S, unit = (np.concatenate([a, np.zeros_like(a)]) for a in (S, unit))
            G[g].append(n)
            S[g] += e
            unit[g] = S[g] / np.linalg.norm(S[g])
        order, done = sorted(range(len(G)), key=lambda g: -len(G[g])), []
        for g in order:
            home = next((h for h in done if float(unit[h] @ unit[g]) >= ONE_PERSON), None)
            if home is None:
                done.append(g)
            else:
                G[home] += G[g]
                S[home] += S[g]
                unit[home] = S[home] / np.linalg.norm(S[home])
        names, K, _ = self.known()
        s, out = self.settings(), []
        for g in done:
            if len(G[g]) < LEAST:
                continue
            like = K @ unit[g] if len(K) else np.zeros(1)
            near = unit[g] @ E[G[g]].T
            faces = [{**rows[G[g][k]], "near": round(float(near[k]), 2)} for k in near.argsort()]
            T = [f["t"] for f in faces if f["t"]]
            out.append({"who": names[int(like.argmax())] if len(names) and like.max() >= s["match"] else None, "like": round(float(like.max()), 2), "visits": len({f["visit"] for f in faces}),
                        "days": len({time.strftime("%F", time.localtime(t)) for t in T}), "first": min(T, default=None), "last": max(T, default=None), "faces": faces})
        out.sort(key=lambda g: -len(g["faces"]))
        return out

    def people(self):
        with self.lock:
            return [dict(r) for r in self.db.execute("select max(name) as name,count(*) as n,(select id from faces b where b.state='known' and b.name=a.name order by coalesce(q,50) desc limit 1) as best from faces a where state='known' group by name order by name")]

    def person(self, name):
        with self.lock:
            return [dict(r) for r in self.db.execute("select id,visit,cam,t,q,det,scene,box from faces where state='known' and name=? order by t desc", (name,))]

    def junk(self):
        with self.lock:
            return [{**dict(r), "why": "not a face"} for r in self.db.execute("select id,visit,cam,t,q,det,scene,box from faces where state='junk' order by t desc")]

    def picture(self, i):
        with self.lock:
            r = self.db.execute("select jpg from faces where id=?", (i,)).fetchone()
        return bytes(r["jpg"]) if r and r["jpg"] else None

    def scene(self, i):
        with self.lock:
            r = self.db.execute("select visit from faces where id=?", (i,)).fetchone()
        try:
            with open(f"{self.scenes}/{r['visit']}.jpg", "rb") as f:
                return f.read()
        except (OSError, TypeError):
            return None

    def change(self, ids, do, name=None):
        """name | junk | back (to review) | delete. Returns how many."""
        n = 0
        with self.lock:
            if do == "name":
                r = self.db.execute("select name from faces where state='known' and name=? limit 1", (name,)).fetchone()
                name = r["name"] if r else name
            for i in ids:
                if do == "delete":
                    c = self._drop(i)
                    if c:
                        self.db.execute("insert or replace into meta values(?,?)", (f"gone:{i}", time.time()))  # never comes back from the detection's own copy
                elif do == "back":
                    c = self.db.execute("update faces set state='new',name=null,keep=1 where id=?", (i,)).rowcount
                else:
                    c = self.db.execute("update faces set state=?,name=? where id=?", ("known", name, i) if do == "name" else ("junk", None, i)).rowcount
                n += c
            self.db.commit()
        return n

    def rename(self, old, new):
        with self.lock:
            r = self.db.execute("select name from faces where state='known' and name=? and name<>? limit 1", (new, old)).fetchone()  # already somebody: they become one
            n = self.db.execute("update faces set name=? where state='known' and name=?", (r["name"] if r else new, old)).rowcount
            self.db.commit()
        return n

    def _drop(self, i):
        """Deletes a face, and the picture of its visit with the last one of them."""
        r = self.db.execute("select visit from faces where id=?", (i,)).fetchone()
        if r is None:
            return 0
        self.db.execute("delete from faces where id=?", (i,))
        if not self.db.execute("select 1 from faces where visit=? limit 1", (r["visit"],)).fetchone():
            try:
                os.remove(f"{self.scenes}/{r['visit']}.jpg")
            except OSError:
                pass
        return 1

    def tidy(self):
        """Old new ones go after the days the owner set (0 = never). Named faces and "not a face" stay for good."""
        s, now = self.settings(), time.time()
        if not (s["keep_filtered"] or s["keep_review"]):
            return 0
        review, out, _ = self.sort_new()
        old = [r["id"] for rows, d in ((review, s["keep_review"]), (out, s["keep_filtered"])) if d for r in rows if (r["t"] or now) < now - d * 86400]
        with self.lock:
            for i in old:
                self._drop(i)
            self.db.execute("delete from meta where k like 'gone:%' and v<?", (now - 30 * 86400,))
            self.db.commit()
        return len(old)
