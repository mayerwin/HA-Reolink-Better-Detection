"""The detection: tells Home Assistant about people and driving vehicles, for an alarm, a light or whatever else.
Reads the cameras itself (feed.py: small stream, big one when the small one has no picture). It writes a log and, with MQTT_HOST set, switches
sensors in Home Assistant and announces every visit to pictures.py and to the phone messages (link.py).

DATA: fires.jsonl (every firing second, "alarm": true on the first after 30 s of quiet), stats.jsonl (per camera and minute), cats.jsonl
(every cat check), parked.jsonl (vehicle seconds that did not count: "why" says which check), snaps/ (pictures of alarms and of every 10th firing second, kept KEEP_DAYS)."""
import collections, json, os, queue, threading, time, traceback
import cv2
import areas, big, core, catcheck, feed, house, link, view

DATA, MODELS = os.environ.get("DATA", "/data"), os.environ.get("MODELS", "/models")
DEVICE = os.environ.get("DEVICE", "NPU")
NOTE_QUIET = 60  # seconds without a person (or vehicle) on a camera before the next one is announced to the phone
FPS, WAKE_H, HOLD, PREV_MAX, KEEP_DAYS = 5, 160, 5.0, 5, 3
# People far away barely move in the picture and wake it late. While it sleeps, YOLO looks at the squares of "peek" in turn (about 480 px
# of a 1536 x 576 picture), one a second (same scale as the whole picture, a quarter of its cost). A square
# only decides whether to look at the whole picture, so its limit is lower: at 0.4 it kept 93 of 93 far sightings, at 0.6 only 91.
PEEK = {c: tuple(map(tuple, v)) for c, v in house.of("peek").items()} if os.environ.get("PEEK", "1") == "1" else {}
PEEK_AT = 0.4
# Option, off: ignore the road beyond road_line.
QUIET_FOR = 600  # the "unchanged top" cat rule is off this long after any firing second and after a start: someone crouching unnoticed would be in the earlier picture too
PARKED_AGE = 3  # a vehicle is compared with where vehicles stood 3 to 8 s ago
ROAD_SKIP, ROAD_FILE = os.environ.get("ROAD_SKIP", "0") == "1", os.environ.get("ROAD_FILE", "/data/road-state")
ROAD_LINE = {c: tuple(map(tuple, v)) for c, v in house.of("road_line").items()}


def on_road(cam, b):
    if not ROAD_SKIP or cam not in ROAD_LINE:
        return False
    (x0, y0), (x1, y1) = ROAD_LINE[cam]
    x = (b[0] + b[2]) / 2
    if not x0 <= x <= x1 or b[3] >= y0 + (y1 - y0) * (x - x0) / (x1 - x0):
        return False
    try:
        return time.time() - os.path.getmtime(ROAD_FILE) < 600 and open(ROAD_FILE).read().strip() == "open"
    except OSError:
        return False


def log(*a):
    print(time.strftime("%F %T"), *a, flush=True)


def write(name, rec):
    with open(f"{DATA}/{name}", "a") as f:
        f.write(json.dumps(rec) + "\n")


def stamp(k):
    return time.strftime("%F %T", time.localtime(k))


DROPPED = collections.Counter()
TEST_EVERY, STUCK_S = 20, 20
LATE, GAP = 1.0, 4  # more to judge than the chip can do (heavy rain or fog in the infrared light of all cameras): leave out pictures older than LATE s while the queue
# holds a newer one of that camera, but look at least every GAP s. Without this they waited 8 to 11 s in the queue, and the failsafe took over again and again.
QUIET_DRIVE = 30  # seconds: one line per drive in drives.jsonl


def save(path, img):
    """All or nothing: the same second can be saved twice, and pictures.py may be reading the first one (it happened once: a visit without its picture)."""
    with open(path + ".new", "wb") as f:
        f.write(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 92])[1])
    os.replace(path + ".new", path)


class Camera:
    def __init__(self, cam, app):
        self.cam, self.app, self.wake, self.awake_at, self.sec, self.last = cam, app, None, -1e9, None, None  # last = (second, picture)
        self.repaint = False  # the painted area changed (view.py): the wake-up starts afresh with it
        self.noted, self.gap = {}, {}  # for the phone messages: kind -> last second seen; kind -> shorter NOTE_QUIET, once (again())
        self.rules, self.m, self.n = core.Rules(cam, self.is_cat, on_road, self.drives), collections.Counter(), 0
        self.past, self.cars, self.seen = collections.deque(maxlen=60), collections.deque(maxlen=30), collections.deque(maxlen=6)
        self.half, self.normal = {}, {}  # second -> vehicles of the half-size and the normal look
        self.veh_at = self.drive_at = -1e9  # last second something may have been driving, and last second a vehicle counted
        self.faint = []  # people only the half-size look sees, and the normal one hardly
        self.verdicts, self.grey, self.strange = collections.deque(maxlen=12), collections.deque(maxlen=5), -1e9
        self.since = time.time()  # a start counts as an alarm for that rule: nobody knows who is already there

    def again(self, gap):
        """The mode changed: who is already there was perhaps never announced, or without the alarm. Announce them once more, after
        `gap` seconds without them. Without this, somebody who came while muted stayed unannounced for as long as they kept moving."""
        self.gap = {"person": gap, "vehicle": gap}

    def is_cat(self, img, b, s):
        try:
            t1 = time.perf_counter()
            v, known = self.app.cat.look(img, b)
            same = catcheck.same_top(self.past, self.sec, img, b) if catcheck.SAME_CUT < v < catcheck.CUT and self.sec - max(self.rules.last_fire, self.since) > QUIET_FOR else None
            seen = v > catcheck.SEEN_CUT and catcheck.seen_cat(self.seen, self.sec, b)
            was = v > catcheck.WAS_CUT and catcheck.was_cat(self.verdicts, self.sec, b)
            tiny = v > catcheck.SEEN_CUT and core.tiny_at_edge(self.cam, b)
            cat = v >= catcheck.CUT or (same is not None and same > catcheck.SAME) or seen or was or tiny
            like = catcheck.KNOWN_FAINT if any(core.iou(b, f) > .95 for f in self.faint) else catcheck.KNOWN
            waits = not cat and s < catcheck.WEAK and known < like and (self.sec == self.strange or self.sec - self.strange > catcheck.STRANGE_WAIT)
            write("cats.jsonl", {"cam": self.cam, "time": stamp(self.sec), "box": b, "score": round(s, 2), "cat": round(v, 2), "known": round(known, 3), "same_top": same, "seen_cat": seen, "was_cat": was, "tiny": tiny, "dropped": cat, "waits": waits, "ms": round((time.perf_counter() - t1) * 1000)})
            if waits:
                self.strange = self.sec
                self.snap(img, b, f"strange-{self.cam}-{self.sec}", "looks like nobody: waits for a second picture")
                return True
            if cat:
                self.verdicts.append((self.sec, b))
                self.snap(img, b, f"cat-{self.cam}-{self.sec}", "cat check")
            return cat
        except Exception as x:
            log(self.cam, "cat check failed, person kept:", type(x).__name__, str(x)[:100])
            return False

    def drives(self, k, b, riders):
        """Only a vehicle that really drives counts: its box is seen moving (core.confirmed), and it moved as a whole against every vehicle that stood there 3 to 8 s ago (or in the last look before that; nothing
        there = it is new), or its bodywork shifts as a whole."""
        old = [c for t, c in self.cars if k - 8 <= t <= k - PARKED_AGE] or [c for t, c in self.cars if t < k - 8][-1:]
        new_place = all(core.moved_whole(x, b) >= core.MOVED for c in old for x in c if core.iou(b, x) >= core.SAME_SPOT)
        if not core.confirmed(self.half, self.normal, k, b, stood=not new_place):
            write("parked.jsonl", {"cam": self.cam, "time": stamp(k), "box": b, "why": "not seen moving"})
            return False
        if new_place:
            return True
        t1, now = time.perf_counter(), self.grey[-1][1]
        yes = any(core.shifts_together(g, now, b, ps + riders) for t, g, ps in self.grey if 1 <= k - t <= 3)
        if not yes:
            write("parked.jsonl", {"cam": self.cam, "time": stamp(k), "box": b, "why": "stands still", "ms": round((time.perf_counter() - t1) * 1000)})
        return yes

    def vehicle(self, k, img):
        """The one answer to "does a vehicle drive?", for every use: something may be driving in the last 13 s (Rules) and it has travelled
        (core.travelled), or the half-size look is sure on its own (core.sure_drive). Returns (score, box) or None."""
        place = lambda b: not core.too_small(self.cam, b) and core.in_area(self.cam, (b[0] + b[2]) / 2, min(b[3], .999)) and not on_road(self.cam, b)
        hit = None
        if k - self.veh_at <= 13:
            hit = next(((s, b) for s, b in self.normal.get(k, []) if s >= core.VEH_AT and place(b) and core.confirmed(self.half, self.normal, k, b, stood=True)
                        and core.travelled(self.half, self.normal, k, b)), None)
        why = "normal look" if hit else "half-size look"
        hit = hit or core.sure_drive(self.half, self.normal, k, lambda b: place(b) and b[3] - b[1] >= core.VEH_HIGH and core.area_share(self.cam, b) >= core.VEH_AREA)
        if hit:
            if k - self.drive_at > QUIET_DRIVE:
                write("drives.jsonl", {"time": stamp(k), "t": k, "box": hit[1], "score": round(hit[0], 2), "why": why})
                self.snap(img, hit[1], f"drive-{k}", f"drive {stamp(k)}")
            self.drive_at = k
        return hit

    def snap(self, img, b, name, text):
        g, (H, W) = img.copy(), img.shape[:2]
        save(f"{DATA}/snaps/{name}.raw.jpg", img)
        cv2.rectangle(g, (int(b[0] * W), int(b[1] * H)), (int(b[2] * W), int(b[3] * H)), (0, 0, 255), 2)
        cv2.putText(g, text, (8, 24), 0, 0.7, (0, 0, 255), 2)
        cv2.imwrite(f"{DATA}/snaps/{name}.jpg", g, [cv2.IMWRITE_JPEG_QUALITY, 85])

    def peek(self, k, img):
        x1, y1, x2, y2 = PEEK[self.cam][k % len(PEEK[self.cam])]
        H, W = img.shape[:2]
        t1 = time.perf_counter()
        hit = any(l == "person" and s >= PEEK_AT and core.in_area(self.cam, x1 + (a + c) / 2 * (x2 - x1), y1 + d * (y2 - y1))
                  for l, s, a, b, c, d in self.app.tile(img[round(y1 * H):round(y2 * H), round(x1 * W):round(x2 * W)]))
        self.m["peek"] += 1
        self.m["npu_ms"] += round((time.perf_counter() - t1) * 1000)
        return hit

    def skip(self, t, newest, now):
        """Vehicle cameras never: their rules compare one second with the next."""
        return now - t > LATE and newest > int(t) and self.cam not in core.VEH_CAMS and self.sec is not None and int(t) - self.sec < GAP

    def frame(self, t, img, skip=False):
        self.m["frames"] += 1
        grey = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        g = cv2.resize(grey, (round(img.shape[1] * WAKE_H / img.shape[0]), WAKE_H), interpolation=cv2.INTER_AREA)
        if self.repaint:
            self.repaint, self.wake = False, None
        if self.wake is None:
            self.wake = core.Wake(self.cam, g.shape)
        if self.wake(g):
            self.awake_at = t
            self.m["awake"] += 1
        k = int(t)
        if k == self.sec:
            return []
        if skip:
            self.m["skipped"] += 1
            return []
        self.sec, out, looked = k, [], False
        if self.cam in core.VEH_CAMS:
            self.grey.append((k, grey, []))
        awake = t - self.awake_at <= HOLD
        peeked = not awake and self.cam in PEEK and self.last is not None and self.peek(k, img)
        if awake or peeked:
            pair = core.Pair(self.last[1], img) if self.last and k - self.last[0] <= PREV_MAX else None
            boxes, self.faint = [], []
            if pair is None or not pair.still():
                t1 = time.perf_counter()
                boxes = self.app.whole[self.cam in core.WIDE](img)
                self.m["det"] += 1
                unsure = core.unsure(self.cam, boxes)
                if unsure or self.cam in core.VEH_CAMS:  # on vehicle cameras always: the normal look may see nothing of a car that is big and close
                    half = self.app.half[self.cam in core.WIDE](img)
                    self.m["half"] += 1
                    keep = lambda d, v: {t: x for t, x in d.items() if t >= k - core.STOOD_S} | {k: core.vehicles(v)}
                    self.half, self.normal = keep(self.half, half), keep(self.normal, boxes)
                    if unsure:
                        new = [x for x in half if x[0] != "person" or x[1] < core.PERSON_AT or not catcheck.unchanged(self.past, k, img, x[2:])]
                        if max(x[1] for x in boxes if x[0] == "person" and core.in_area(self.cam, (x[2] + x[4]) / 2, min(x[5], .999))) < catcheck.FAINT:
                            self.faint = [x[2:] for x in new if x[0] == "person"]
                        boxes = core.add_close(boxes, new, img.shape[1] / img.shape[0])
                self.m["npu_ms"] += round((time.perf_counter() - t1) * 1000)
                looked = True
            out = self.rules.second(k, img, pair, boxes)
            if peeked and (out or self.rules.pending):
                self.awake_at = t
            if looked:
                self.seen.append((k, boxes))
                self.past.append((k, catcheck.small(img), [x[2:] for x in boxes if x[0] == "person" and x[1] >= 0.25]))
                if self.cam in core.VEH_CAMS:
                    self.grey[-1][2].extend(x[2:] for x in boxes if x[0] == "person" and x[1] >= 0.25)
                    self.cars.append((k, [x[2:] for x in boxes if x[0] in core.VEHICLES and x[1] >= 0.25]))
        self.last = (k, img)
        if self.cam in core.VEH_CAMS:
            if self.rules.veh_prev == k:
                self.app.soon(self.cam)  # something may be starting to drive
            if any(x[1] == "vehicle" for x in out):  # only a maybe: vehicle() decides
                self.veh_at = k
            out = [x for x in out if x[1] != "vehicle"]
            hit = self.vehicle(k, img) if looked else None
            if hit:
                out.append((k - self.rules.last_fire > core.QUIET, "vehicle", k, *hit, "", img))
                self.rules.last_fire = k
        for kind in {x[1] for x in out}:
            self.app.fire(self.cam, kind)
        for kind in {x[1] for x in out}:
            mine = [x for x in out if x[1] == kind]
            if self.cam in core.VEH_CAMS | core.WIDE:
                self.app.box(self.cam, kind, max(mine, key=lambda x: x[3])[4])  # pictures.py looks for the face there
            new, self.noted[kind] = k - self.noted.get(kind, -1e9) > self.gap.get(kind, NOTE_QUIET), k
            if new:
                self.gap.pop(kind, None)
                top = max(mine, key=lambda x: x[3])
                name = f"{self.cam}-{top[2]}-{kind}"
                self.snap(top[6], top[4], name, f"{kind} {top[3]:.2f} {stamp(top[2])}")
                self.app.event({"id": name, "cam": self.cam, "kind": kind, "t": round(t, 2), "score": round(top[3], 3), "boxes": [[round(v, 4) for v in x[4]] for x in mine if x[2] == top[2]], "sent": round(time.time(), 2)})
        for alarm, kind, kk, s, b, note, pic in out:
            self.n += 1
            rec = {"cam": self.cam, "t": kk, "time": stamp(kk), "kind": kind, "score": round(s, 3), "box": b, "alarm": alarm, "note": (note + (f" {self.cam} peek" if peeked else "")).strip(), "late_ms": round((time.time() - t) * 1000)}
            write("fires.jsonl", rec)
            if alarm or self.n % 10 == 0:
                self.snap(pic, b, f"{self.cam}-{kk}-{kind}", f"{kind} {s:.2f} {stamp(kk)}")
            if alarm:
                log("SEEN", self.cam, kind, f"{s:.2f}", f"{rec['late_ms']} ms after the picture")
        return out


class App:
    def __init__(self):
        cache = f"{DATA}/npu-cache" if DEVICE in ("NPU", "AUTO") else None
        if cache:
            os.makedirs(cache, exist_ok=True)
        shapes = sorted({c in core.WIDE for c in core.CAMS}, reverse=True)  # only the models this house needs
        self.whole = {w: core.Yolo(f"{MODELS}/yolo26m_768x{2048 if w else 1376}.onnx", DEVICE, cache) for w in shapes}
        self.half = {w: core.Yolo(f"{MODELS}/yolo26m_384x{1024 if w else 672}.onnx", DEVICE, cache) for w in shapes}
        self.tile = core.Yolo(f"{MODELS}/yolo26m_640x640.onnx", DEVICE, cache) if PEEK else None
        self.cat = catcheck.CatCheck()
        self.fire = self.event = self.box = self.soon = lambda *a: None  # main() connects them to Home Assistant


class SelfTest:
    """A saved picture with a clearly visible person per picture shape, judged every TEST_EVERY s. While the detector does not find that person, the cameras of
    that shape count as not watched. Without it, a detector that broke in a quiet night would only show when somebody comes."""
    def __init__(self, app):
        self.app, self.next, self.turn, self.ok = app, 0.0, 0, {w: True for w in app.whole}
        self.pics = {w: cv2.imread(f"{MODELS}/selftest-{'wide' if w else 'normal'}.jpg") for w in app.whole}

    def __call__(self):
        """The cameras that must not be trusted now."""
        if time.monotonic() >= self.next:
            wide = sorted(self.ok)[self.turn % len(self.ok)]
            self.turn += 1
            try:
                ok = any(x[0] == "person" and x[1] >= core.PERSON_AT for x in self.app.whole[wide](self.pics[wide]))
            except Exception as x:
                log("self-test error:", type(x).__name__, str(x)[:100])
                ok = False
            if ok != self.ok[wide]:
                log("self-test", "wide" if wide else "normal", "passed again" if ok else "FAILED")
            self.ok[wide] = ok
            self.next = time.monotonic() + (TEST_EVERY / 2 if all(self.ok.values()) else 2)
        return [c for c in core.CAMS if not self.ok[c in core.WIDE]]


def restart_if_stuck(busy):
    """The detector call can hang without an error (driver). Then only a restart helps; Docker starts the container again."""
    while True:
        time.sleep(2)
        if busy[0] and time.monotonic() - busy[0] > STUCK_S:
            log(f"one picture took more than {STUCK_S} s: restarting")
            os._exit(1)


def prune():
    for n in os.listdir(f"{DATA}/snaps"):
        p = f"{DATA}/snaps/{n}"
        if os.path.getmtime(p) < time.time() - KEEP_DAYS * 86400:
            os.remove(p)


def usage():
    """Counters since start: NPU busy (all programs), this container's CPU and memory."""
    try:
        cpu = next(int(l.split()[1]) for l in open("/sys/fs/cgroup/cpu.stat") if l.startswith("usage_usec"))
        try:
            npu = {"npu_busy_s": round(int(open("/sys/class/accel/accel0/device/npu_busy_time_us").read()) / 1e6, 1)}
        except OSError:  # none, or none that counts
            npu = {}
        return {**npu, "cpu_s": round(cpu / 1e6, 1), "mem_mb": int(open("/sys/fs/cgroup/memory.current").read()) >> 20}
    except (OSError, StopIteration, ValueError):
        return {}


def main():
    os.makedirs(f"{DATA}/snaps", exist_ok=True)
    cv2.setNumThreads(1)  # the pictures are small: a second thread costs more CPU than it saves time
    areas.load(f"{DATA}/areas", log)
    app = App()
    cams, q = {c: Camera(c, app) for c in core.CAMS}, queue.Queue(maxsize=60)
    newest = dict.fromkeys(core.CAMS, 0)  # the second of the newest picture in the queue
    ha = link.Link(list(cams), core.VEH_CAMS, log)
    app.fire, app.event, app.box, app.soon = ha.fire, ha.event, ha.box, ha.soon
    show = view.View(cams, ha.event, f"{DATA}/snaps", f"{DATA}/areas", log)

    def got(cam, t, img):
        ha.pic_at[cam] = time.monotonic()
        try:
            q.put_nowait((cam, t, img))
            newest[cam] = int(t)
        except queue.Full:
            DROPPED[cam] += 1
        show.picture(cam, t, img)
    share = big.Writer()
    feeds = {c: feed.Feed(c, got, log, FPS, share) for c in cams}

    def always4k(cam, on):
        log(cam, "4K all the time:", "on" if on else "off")
        feeds[cam].prefer(on)
        if not on:
            threading.Timer(5, lambda: ha.big[cam] or share.drop(cam)).start()  # not while its reader may still be writing
    ha.start_big(always4k)
    log("started, detector on", DEVICE)
    minute, test, busy = int(time.time() // 60), SelfTest(app), [0.0]
    threading.Thread(target=restart_if_stuck, args=(busy,), daemon=True).start()
    while True:
        busy[0] = 0.0
        cam, t, img = q.get()
        busy[0] = time.monotonic()
        try:
            cams[cam].m["wait_ms"] = max(cams[cam].m["wait_ms"], round((time.time() - t) * 1000))
            cams[cam].frame(t, img, cams[cam].skip(t, newest[cam], time.time()))
            if time.time() - t < 5:  # an old picture from a jammed queue is no sign of life
                ha.looked(cam)
            for c in test():
                ha.error(c)
        except Exception:
            ha.error(cam)
            log(cam, "error:\n" + traceback.format_exc()[-700:])
        if int(time.time() // 60) != minute:
            for c, x in cams.items():
                write("stats.jsonl", {"t": minute * 60, "cam": c, **x.m, **({"big": 1} if feeds[c].stream != feeds[c].first else {}), "dropped": DROPPED.pop(c, 0)})
                x.m = collections.Counter()
            write("stats.jsonl", {"t": minute * 60, "cam": "all", **usage()})
            minute = int(time.time() // 60)
            if minute % 60 == 0:
                prune()


if __name__ == "__main__":
    main()
