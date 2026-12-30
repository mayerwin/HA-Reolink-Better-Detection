"""Pictures and names for the phone messages. Own container, so nothing here can slow the detection down.
For every visit that trigger.py announces ("cctv-trigger/event"):
  1. draws the picture (cut around the person, rest darker, outlined) and gives it to Home Assistant as image.cctv_<camera>_visit, about 0.1 s later
  2. person on a camera with faces (house.json): looks for the face in the camera's 4K stream and publishes the name within LOOK_S, sensor.cctv_<camera>_who, and again when somebody else is recognised later
     (4K stream always on: from shared memory (big.py), starting BEFORE_S before the detection; else it opens the stream itself, first picture after about 2 s)
     A camera with "faces_from" that recognises nobody takes the name just seen on that other camera, marked: "Sam (seen at Driveway)" (Names)
     and hands every clearly different picture of the faces to Home Assistant (cctv-trigger/face), where the owner names them (panel "Camera detection", ha/custom_components/cctv_detection)
Home Assistant keeps the known faces and sends them back whenever they change (cctv-trigger/gallery, kept by the broker). It also answers the panel's questions (answers.py).
Nothing runs, and no face model is in memory, while nobody is there. Faces are kept KEEP_DAYS in DATA/faces, in case Home Assistant was away."""
import base64, io, json, os, queue, threading, time
import cv2, numpy as np
import paho.mqtt.client as mqtt
from PIL import Image, ImageDraw, ImageEnhance, ImageFont
import answers, areas, big, faces, feed, house
from faces import Faces

BASE, DATA, SNAPS = "cctv-trigger", os.environ.get("DATA", "/out"), os.environ.get("SNAPS", "/snaps")
LOOK_S, FACE_CAMS, KEEP_DAYS, WIDTH = 10, house.having("faces") if faces.there() else (), 14, 1200
STAY_S, GONE_S, KEEP, ALIKE, SCENE_W = 60, 12, 8, 0.85, 1280
BEFORE_S = 1.5
NEAR_S, NOT_THEM = 60, 0.30  # a name from the other camera: seen there at most so many s before or after; a face seen here must be at least this much like them
COLOR = {"person": (255, 179, 0), "vehicle": (64, 169, 255)}
FONT = os.environ.get("FONT", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")


def log(*a):
    print(time.strftime("%F %T"), *a, flush=True)


def card(img, boxes, kind, label):
    """2:1, as Android shows it. img = RGB PIL picture, boxes = shares of it."""
    W, H = img.size
    if not boxes:  # the test message: the picture as it is
        o = io.BytesIO()
        img.resize((WIDTH, round(H * WIDTH / W)), Image.BICUBIC).save(o, "JPEG", quality=82)
        return o.getvalue()
    P = [[b[0] * W, b[1] * H, b[2] * W, b[3] * H] for b in boxes]
    x0, y0, x1, y1 = min(b[0] for b in P), min(b[1] for b in P), max(b[2] for b in P), max(b[3] for b in P)
    h = min(H, max((y1 - y0) * 1.7, (x1 - x0) * 0.75, H * 0.5))
    w = min(W, 2 * h)
    h = w / 2
    ox, oy = min(max(0, (x0 + x1 - w) / 2), W - w), min(max(0, (y0 + y1 - h) / 2), H - h)
    s = WIDTH / w
    g = img.crop((int(ox), int(oy), int(ox + w), int(oy + h))).resize((WIDTH, WIDTH // 2), Image.BICUBIC)
    Q = [[max(5, (b[0] - ox) * s), max(5, (b[1] - oy) * s), min(WIDTH - 5, (b[2] - ox) * s), min(WIDTH // 2 - 5, (b[3] - oy) * s)] for b in P]
    m = Image.new("L", g.size, 0)
    for b in Q:
        ImageDraw.Draw(m).rounded_rectangle(b, 20, fill=255)
    g = Image.composite(g, ImageEnhance.Brightness(g).enhance(0.75), m)
    d, f, c = ImageDraw.Draw(g), ImageFont.truetype(FONT, 32), COLOR[kind]
    for b in Q:
        d.rounded_rectangle(b, 20, outline=c, width=5)
    b, tw = Q[0], d.textlength(label, font=f)
    above = b[1] > 62
    lx, ly = min(b[0] + (0 if above else 12), WIDTH - 5 - tw - 32), b[1] - 56 if above else b[1] + 12
    d.rounded_rectangle((lx, ly, lx + tw + 32, ly + 46), 13, fill=c)
    d.text((lx + 16, ly + 4), label, font=f, fill=(20, 20, 20))
    o = io.BytesIO()
    g.save(o, "JPEG", quality=82)
    return o.getvalue()


class Names:
    """The fallback of a camera with "faces_from": it sees people from behind or far away, the other camera sees their face. Both orders happen: usually the other
    camera comes first, but it may also give its name when this one has already said "unknown" (then late() finds it). Never when this camera saw a face that is
    clearly somebody else's: 99 % of the pictures of other people are less than NOT_THEM like the known ones, every picture of a known one is more."""
    def __init__(self):
        self.seen, self.open, self.lock = {}, {}, threading.Lock()  # camera -> (time, names); camera -> (time, what to do with the names)

    def found(self, cam, t, names):
        """This camera recognised them itself. Gives them to a camera that waits for a name."""
        with self.lock:
            self.seen[cam] = (t, tuple(names))
            late = [(c, *self.open.pop(c)) for c in list(self.open) if house.CAMERAS[c].get("faces_from") == cam and abs(self.open[c][0] - t) <= NEAR_S]
        for _, _, tell in late:
            tell(names, cam)

    def borrow(self, cam, t, tell):
        """(names, camera) or None. Without a name yet, tell(names, camera) is called when one comes in time."""
        src = house.CAMERAS[cam].get("faces_from")
        if not src:
            return None
        with self.lock:
            when, names = self.seen.get(src, (-1e9, ()))
            if abs(t - when) <= NEAR_S:
                return names, src
            self.open[cam] = (t, tell)
        return None

    def own(self, cam):
        """This camera has a name of its own now."""
        with self.lock:
            self.open.pop(cam, None)


class Pictures:
    def __init__(self):
        self.names, self.latest = Names(), {}
        self.q, self.boxes, self.busy, self.faces = queue.Queue(), {}, set(), Faces()
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="cctv-pictures")
        self.c.will_set(f"{BASE}/pictures", "offline", 1, True)
        self.c.on_connect, self.c.on_message = self.connected, self.message
        house.broker(self.c, 30)
        self.c.loop_start()

    def connected(self, c, u, flags, code, props):
        log("Home Assistant link:", code)
        dev = {"identifiers": ["cctv_trigger"], "name": "CCTV trigger", "manufacturer": "HA-Reolink-Better-Detection"}
        for cam in feed.HOSTS:
            c.publish(f"homeassistant/image/cctv_trigger/{cam}_visit/config", json.dumps({"name": f"{cam.capitalize()} visit", "unique_id": f"cctv_trigger_{cam}_visit",
                "default_entity_id": f"image.cctv_{cam}_visit", "image_topic": f"{BASE}/{cam}/visit", "content_type": "image/jpeg", "device": dev}), 1, True)
        for cam in FACE_CAMS:
            c.publish(f"homeassistant/sensor/cctv_trigger/{cam}_who/config", json.dumps({"name": f"{cam.capitalize()} who", "unique_id": f"cctv_trigger_{cam}_who", "icon": "mdi:face-recognition",
                "default_entity_id": f"sensor.cctv_{cam}_who", "state_topic": f"{BASE}/{cam}/who", "value_template": "{{ value_json.who }}", "json_attributes_topic": f"{BASE}/{cam}/who", "device": dev}), 1, True)
        c.publish(f"{BASE}/pictures", "online", 1, True)
        c.subscribe([(f"{BASE}/event", 0), (f"{BASE}/+/box", 0), (f"{BASE}/gallery", 1), (f"{BASE}/ask", 0)])

    def message(self, c, u, m):
        try:
            x = json.loads(m.payload)
            if m.topic.endswith("/gallery"):
                log("known faces from Home Assistant:", self.faces.take(x, f"{DATA}/gallery.npz"))
            elif m.topic.endswith("/ask"):
                if not m.retain:
                    threading.Thread(target=self.answer, args=(x,), daemon=True).start()
            elif m.topic.endswith("/box"):
                if x["kind"] == "person":
                    self.boxes[m.topic.split("/")[1]] = (time.time(), x["box"])
            else:
                self.q.put((time.time(), x))
        except Exception as e:
            log("bad message:", type(e).__name__)

    def answer(self, x):
        """One question of the panel: cctv-trigger/ask {"id", "what", ...} -> cctv-trigger/answer/<id>."""
        try:
            if x["what"] == "visits":
                r = json.dumps(answers.visits(DATA))
            elif x["what"] == "day":
                r = json.dumps(answers.day())
            elif x["what"] == "picture":
                e = next(e for e in answers.visits(DATA, 10**6) if e["id"] == x["visit"])
                known = e["who"] and e["who"] not in ("unknown", "no face seen")
                r = card(Image.open(f"{SNAPS}/{e['id']}.raw.jpg").convert("RGB"), e["boxes"], e["kind"], e["who"] if known else e["kind"].capitalize())
            elif x["what"] == "seen":
                r = json.dumps(answers.seen(x["cam"], DATA))
            elif x["what"] == "camera-area":  # the area in the Reolink camera itself: compare, or with "write" put it there
                r = json.dumps({"differs": areas.camera(x["cam"], x["area"], bool(x.get("write")))})
                if x.get("write"):
                    log(x["cam"], "painted area sent to the Reolink camera:", r)
            elif x["what"] == "embed":  # a picture the owner adds in the panel
                p = self.faces.picture(base64.b64decode(x["jpg"]))
                r = json.dumps({"error": "no face"} if p is None else {"det": round(p[0], 2), "emb": base64.b64encode(p[1].astype(np.float16).tobytes()).decode(), "q": p[2], "jpg": base64.b64encode(p[3]).decode()})
            elif x["what"] == "faces":
                n = 0
                for f in sorted(os.listdir(f"{DATA}/faces")):
                    if f.endswith(".json"):
                        d = json.load(open(f"{DATA}/faces/{f}"))
                        if d["t"] > x.get("after", 0):
                            self.c.publish(f"{BASE}/face", json.dumps(d), 1)
                            n += 1
                r = json.dumps(n)
            else:
                r = json.dumps({"error": "unknown question"})
        except Exception as e:
            log("question failed:", x.get("what"), type(e).__name__, str(e)[:100])
            r = json.dumps({"error": type(e).__name__})
        self.c.publish(f"{BASE}/answer/{x.get('id')}", r, 0)

    def visit(self, e, who=None):
        img = Image.open(f"{SNAPS}/{e['id']}.raw.jpg").convert("RGB")
        n = len(e["boxes"])
        label = who or (e["kind"].capitalize() if n == 1 else f"{n} {'people' if e['kind'] == 'person' else e['kind'] + 's'}")
        self.c.publish(f"{BASE}/{e['cam']}/visit", card(img, e["boxes"], e["kind"], label), 0)

    def pictures(self, cam, since):
        """(time, function that gives the 4K picture, True = from shared memory)"""
        if big.fresh(cam):
            try:
                for t, get in big.frames(cam, since):
                    yield t, get, True
            except big.Gone as x:
                log(cam, x, "- opening the stream")
        for f in feed.frames(cam, "main"):
            yield time.time(), lambda: f.to_ndarray(format="bgr24"), False

    def look(self, e):
        """Looks for faces near the person in the 4K picture. The name goes out as soon as one is sure, at the latest after LOOK_S. Then it goes on collecting, once a
        second, while the person is still there (at most STAY_S): every clearly different picture of a face goes to the panel in Home Assistant, not only one."""
        cam, t0, votes, alike, n, keep, told, first = e["cam"], time.time(), {}, 0.0, 0, [], set(), None
        b64 = lambda x: base64.b64encode(x).decode()

        def borrowed(names, src):
            """Says the names of the other camera, unless a face seen here is clearly somebody else's. True = said."""
            them = [x for x in names if all(self.faces.like(k["emb"], x) >= NOT_THEM for k in list(keep))]
            if them and not votes and self.latest.get(cam) == e["id"]:  # not when recognised here meanwhile, nor for an old visit
                say(f"{', '.join(them)} (seen at {src.capitalize()})", src)
                return True

        def tell():
            mine = sorted(votes, key=votes.get, reverse=True)
            if mine:
                self.names.own(cam)
                say(", ".join(mine))
                self.names.found(cam, time.time(), mine)
            else:
                got = self.names.borrow(cam, e["t"], borrowed)
                if not (got and borrowed(*got)):
                    say("")
            return set(mine) or {None}

        def say(who, src=None):
            rec = {"who": who or ("unknown" if keep else "no face seen"), "id": e["id"], "like": round(max(votes.values()), 2) if votes else round(alike, 2) if keep else None, "pictures": n, "took_s": round(time.time() - t0, 1), "first_s": first, **({"from": src} if src else {})}
            log("who", json.dumps(rec))
            with open(f"{DATA}/who.jsonl", "a") as f:
                f.write(json.dumps(rec) + "\n")
            if who:
                self.visit(e, who)
            self.c.publish(f"{BASE}/{cam}/who", json.dumps(rec), 0)

        try:
            nxt = 0
            for t, get, shared in self.pictures(cam, e["t"] - BEFORE_S):
                now = time.time()
                seen, b = self.boxes.get(cam, (0, e["boxes"][0]))
                if not told and (now - t0 > LOOK_S or votes and (max(votes.values()) >= 0.6 or now - t0 > 6)):
                    told = tell()
                elif told and set(votes) - told:  # somebody else, or the first name after "unknown"
                    told = tell()
                if told and (now - max(seen, e["t"]) > GONE_S or now - t0 > STAY_S):
                    break
                if t < nxt:
                    continue
                img, n = get(), n + 1
                if img is None:  # overwritten meanwhile
                    continue
                first = round(t - e["t"], 1) if first is None else first
                H, W = img.shape[:2]
                h = (b[3] - b[1]) * H
                cx, r = (b[0] + b[2]) / 2 * W, max(320, h * 0.8, (b[2] - b[0]) * W)
                a = [int(max(0, cx - r)), int(max(0, b[1] * H - h * 0.35)), int(min(W, cx + r)), int(min(H, b[1] * H + h * 0.75))]
                part = img[a[1]:a[3], a[0]:a[2]]
                scene = None
                for s, fb, pts in self.faces.find(part, 960 if max(part.shape[:2]) > 900 else 640):
                    if fb[2] - fb[0] < 28:
                        continue
                    emb = self.faces.describe(part, pts)
                    who, like = self.faces.who(emb)
                    alike = max(alike, like)
                    if who:
                        votes[who] = max(votes.get(who, 0), like)
                    # one of the same look: the clearer one stays. Something new: kept, and with KEEP already the least clear one goes
                    clear = s * (fb[2] - fb[0])
                    i = next((i for i, k in enumerate(keep) if float(k["emb"] @ emb) >= ALIKE), None)
                    if i is None and len(keep) >= KEEP:
                        i = min(range(len(keep)), key=lambda i: keep[i]["clear"])
                    if i is not None and keep[i]["clear"] >= clear:
                        continue
                    if scene is None:
                        scene = cv2.imencode(".jpg", cv2.resize(img, (SCENE_W, round(H * SCENE_W / W)), interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 75])[1].tobytes()
                    p0, p1 = np.maximum(0, fb[:2] - 60).astype(int), (fb[2:] + 60).astype(int)
                    new = {"clear": clear, "det": round(s, 2), "emb": emb, "guess": who, "like": round(like, 2), "t": round(t, 1), "jpg": faces.cut(part, fb), "scene": scene, "pts": pts - p0,
                           "near": part[p0[1]:p1[1], p0[0]:p1[0]].copy(), "box": [round(float(v), 4) for v in ((a[0] + fb[0]) / W, (a[1] + fb[1]) / H, (a[0] + fb[2]) / W, (a[1] + fb[3]) / H)]}
                    if i is None:
                        keep.append(new)
                    else:
                        keep[i] = new
                nxt = (t if shared else time.time()) + (1.0 if told else 0.4)
        except Exception as x:
            log(cam, "face search:", type(x).__name__, str(x)[:80])
        if not told:
            tell()
        for i, k in enumerate(sorted(keep, key=lambda k: -k["clear"])):  # the clearest one brings the whole picture of the moment, one per visit
            try:
                face = {"id": f"{e['id']}-{i}", "visit": e["id"], "cam": cam, "q": self.faces.quality(k["near"], k["pts"]), "emb": b64(k["emb"].astype(np.float16).tobytes()), "jpg": b64(k["jpg"]),
                        **({"scene": b64(k["scene"]), "box": k["box"]} if i == 0 else {}), **{x: k[x] for x in ("det", "guess", "like", "t")}}
                with open(f"{DATA}/faces/{face['id']}.json", "w") as f:
                    json.dump(face, f)
                self.c.publish(f"{BASE}/face", json.dumps(face), 1)
            except Exception as x:
                log(cam, "face not handed over:", type(x).__name__, str(x)[:80])
        log("faces kept", e["id"], len(keep), f"{time.time() - t0:.0f} s, {n} pictures")
        self.busy.discard(cam)

    def run(self):
        os.makedirs(f"{DATA}/faces", exist_ok=True)
        log("started, faces known:", len(set(self.faces.names.tolist())))
        while True:
            try:
                t, e = self.q.get(timeout=60)
            except queue.Empty:
                if any(big.fresh(c) for c in FACE_CAMS):
                    self.faces.ready()  # 4K always on: no second lost with loading
                elif not self.busy:
                    self.faces.rest()
                for n in os.listdir(f"{DATA}/faces"):
                    if os.path.getmtime(f"{DATA}/faces/{n}") < time.time() - KEEP_DAYS * 86400:
                        os.remove(f"{DATA}/faces/{n}")
                continue
            try:
                self.latest[e["cam"]] = e["id"]
                self.visit(e)
                with open(f"{DATA}/events.jsonl", "a") as f:
                    f.write(json.dumps(e) + "\n")
                log("picture", e["id"], f"{(time.time() - t) * 1000:.0f} ms, {time.time() - e['t']:.2f} s after the camera picture")
                if e["kind"] == "person" and not e.get("test") and e["cam"] in FACE_CAMS and e["cam"] not in self.busy:
                    self.busy.add(e["cam"])
                    threading.Thread(target=self.look, args=(e,), daemon=True).start()
            except Exception as x:
                log(e.get("id"), "failed:", type(x).__name__, str(x)[:120])


if __name__ == "__main__":
    Pictures().run()
