"""The parts of the CCTV trigger that decide: detector, wake-up, rules. The numbers behind the rules were measured on recordings of a year."""
import math, os
import cv2, numpy as np
import house
from frigate_motion import ImprovedMotionDetector, MotionConfig
from house import CAMS, WIDE

# Intel's graphics driver has a shortcut that it uses only for OpenVINO, and with it the chip sometimes looks at the picture from before instead of the new one
# (its driver uses an old registration of the memory again). Off. The driver reads this when OpenVINO starts; the NPU and the processor don't know these words.
os.environ.update(NEOReadDebugKeys="1", EnableDirectSubmission="0")

VEH_CAMS = set(house.having("vehicles"))
NATIVE = {c: (h, w) for c, (w, h) in house.of("big").items()}  # the size rules count main-stream pixels
COCO = {0: "person", 1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck", 14: "bird", 15: "cat", 16: "dog", 17: "horse", 18: "sheep", 19: "cow"}
ANIMALS, VEHICLES = {"cat", "dog", "bird", "horse", "sheep", "cow"}, {"car", "truck", "bus", "motorcycle"}
PERSON_AT, VEH_AT, MIN_SCORE, MIN_PERSON_PX, SIZE_FLOOR = 0.6, 0.4, 0.15, 40, 0.25
MOVE_PX, MOVE_SHARE, STILL_PX = 18, 0.04, 2
GUARD_SPREAD, GUARD_PX, GUARD_CELL, GUARD_IOU = 0.75, 20, 0.3, 0.3
FLOW_SHARE, VEH_AREA, VEH_HIGH = 0.3, 0.5, 0.04
# Somebody behind a fence shows head and shoulders above it: the box ends on the top plank, just inside the painted area. So a
# person's box also needs this share of its surface inside. In thousands of visits: below it only 10.
PERSON_AREA = 0.25
TRACK_GAP, QUIET = 2, 30.0
# clock drawn on the picture (x1, y1, x2, y2), ignored by the wake-up
CLOCK = {c: tuple(v) for c, v in house.of("clock").items()}
# expected standing height (main-stream px) = a + c * feet_y, feet_y not below lo - 0.05; fitted on the labelled people
FIT = {c: tuple(v) for c, v in house.of("person_height").items()}
AREA = {c: house.area(c) for c in CAMS}


def iou(a, b):
    i = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i + 1e-9)


def inside(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1])) / ((a[2] - a[0]) * (a[3] - a[1]) + 1e-9)


def in_area(cam, x, y):
    a = AREA[cam]
    return a["grid"][min(a["rows"] - 1, max(0, int(y * a["rows"])))][min(a["cols"] - 1, max(0, int(x * a["cols"])))] == "1"


def area_share(cam, b):
    a = AREA[cam]
    R, C = a["rows"], a["cols"]
    r0, c0 = int(b[1] * R), int(b[0] * C)
    r1, c1 = max(r0 + 1, math.ceil(b[3] * R)), max(c0 + 1, math.ceil(b[2] * C))
    cells = [a["grid"][r][c] for r in range(r0, min(r1, R)) for c in range(c0, min(c1, C))]
    return sum(x == "1" for x in cells) / max(1, len(cells))


# ---------------------------------------------------------------- detector
def best_device(core):
    have = core.available_devices
    return next(d for d in ("NPU", "GPU", "CPU") if any(x.split(".")[0] == d for x in have))


class Yolo:
    """One YOLO26m export at a fixed input size; the picture is resized to it (same shape as the camera's, so nothing is squashed)."""
    def __init__(self, path, device, cache=None):
        import openvino as ov
        core = ov.Core()
        if device == "AUTO":
            device = best_device(core)
        if cache:
            core.set_property({"CACHE_DIR": cache})
        cfg = {"PERFORMANCE_HINT": "LATENCY", **({"INFERENCE_PRECISION_HINT": "f32"} if device == "GPU" else {})}
        self.m = core.compile_model(core.read_model(path), device, cfg)
        self.h, self.w = (int(d) for d in self.m.inputs[0].get_shape()[2:])

    def __call__(self, img):
        """[[label, score, x1, y1, x2, y2], ...], coordinates 0-1."""
        H, W = img.shape[:2]
        r = W / H * self.h / self.w
        if not 0.9 < r < 1.11:  # another shape than this model's (4:3, a door camera standing upright): grey beside or below it, so that nothing is squashed
            h, w = max(H, round(W * self.h / self.w)), max(W, round(H * self.w / self.h))
            g = np.full((h, w, 3), 114, np.uint8)
            g[:H, :W] = img
            return [[l, s, *(min(1.0, round(v * k, 4)) for v, k in zip(b, (w / W, h / H) * 2))] for l, s, *b in self.look(g) if b[0] * w < W and b[1] * h < H]
        return self.look(img)

    def look(self, img):
        x = cv2.resize(img, (self.w, self.h), interpolation=cv2.INTER_AREA if self.w < img.shape[1] else cv2.INTER_LINEAR)
        o = self.m(x[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32) / 255.0)[0][0]
        if o.shape[0] < o.shape[1]:
            o = o.T
        cls = o[:, 4:].argmax(1)
        sc = o[np.arange(len(o)), 4 + cls]
        k = (sc >= MIN_SCORE) & np.isin(cls, list(COCO))
        o, cls, sc = o[k], cls[k], sc[k]
        if not len(o):
            return []
        b = np.stack([o[:, 0] - o[:, 2] / 2, o[:, 1] - o[:, 3] / 2, o[:, 2], o[:, 3]], 1)
        d = [(COCO[int(cls[i])], float(sc[i]), max(0., b[i][0] / self.w), max(0., b[i][1] / self.h), min(1., (b[i][0] + b[i][2]) / self.w), min(1., (b[i][1] + b[i][3]) / self.h))
             for i in np.array(cv2.dnn.NMSBoxesBatched(b.tolist(), sc.tolist(), cls.tolist(), MIN_SCORE, 0.6)).flatten()]
        out = []
        for x in sorted(d, key=lambda x: -x[1]):
            if all(x[0] != y[0] or iou(x[2:], y[2:]) < 0.5 for y in out):
                out.append(x)
        return [[l, round(s, 3), *(round(float(v), 4) for v in r)] for l, s, *r in out]


class Pair:
    """A second and the one before it: the changes the rules look at, computed once."""
    def __init__(self, prev, img):
        self.a, self.b = cv2.cvtColor(prev, cv2.COLOR_BGR2GRAY), cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        f = lambda g: cv2.GaussianBlur(cv2.resize(g, (960, round(g.shape[0] * 960 / g.shape[1])), interpolation=cv2.INTER_AREA), (5, 5), 0).astype(np.int16)
        self.d = f(self.b) - f(self.a)

    def still(self):
        return int((np.abs(self.d - np.median(self.d)) > MOVE_PX).sum()) < STILL_PX

    def moved(self, b):
        h, w = self.d.shape
        r = self.d[int(b[1] * h):max(int(b[1] * h) + 1, int(b[3] * h)), int(b[0] * w):max(int(b[0] * w) + 1, int(b[2] * w))]
        return bool(r.size) and (np.abs(r - np.median(r)) > MOVE_PX).mean() >= MOVE_SHARE  # minus the median: a light is not movement

    def whole_picture_changed(self):
        m = np.abs(self.d) > GUARD_PX
        H, W = m.shape
        return sum(m[r * H // 8:(r + 1) * H // 8, c * W // 8:(c + 1) * W // 8].mean() > GUARD_CELL for r in range(8) for c in range(8)) / 64 >= GUARD_SPREAD

    def flow_share(self, box, riders):
        """Share of a vehicle box whose optical flow is >= 1.5 % of its width; people in front of it are left out."""
        H, W = self.b.shape
        x1, y1, x2, y2 = box
        px, py = 0.1 * (x2 - x1), 0.1 * (y2 - y1)
        X1, Y1, X2, Y2 = int(max(0, x1 - px) * W), int(max(0, y1 - py) * H), int(min(1, x2 + px) * W), int(min(1, y2 + py) * H)
        if X2 - X1 < 8 or Y2 - Y1 < 8:
            return 0.0
        k = 256 / (Y2 - Y1)
        sz = (max(8, round((X2 - X1) * k)), 256)
        a, b = (cv2.resize(g[Y1:Y2, X1:X2], sz, interpolation=cv2.INTER_AREA) for g in (self.a, self.b))
        f = cv2.calcOpticalFlowFarneback(a, b, None, 0.5, 3, 15, 3, 5, 1.2, 0)
        mag = np.hypot(f[..., 0], f[..., 1])
        bx1, by1, bx2, by2 = round((x1 * W - X1) * k), round((y1 * H - Y1) * k), round((x2 * W - X1) * k), round((y2 * H - Y1) * k)
        m = np.zeros(mag.shape, bool)
        m[max(0, by1):by2, max(0, bx1):bx2] = True
        for r in riders:
            ix = max(0, min(r[2], x2) - max(r[0], x1)) * max(0, min(r[3], y2) - max(r[1], y1))
            if 0 < ix < 0.6 * (x2 - x1) * (y2 - y1):
                m[max(0, round((r[1] * H - Y1) * k)):round((r[3] * H - Y1) * k), max(0, round((r[0] * W - X1) * k)):round((r[2] * W - X1) * k)] = False
        return float((mag[m] >= 0.015 * (bx2 - bx1)).mean()) if m.any() else 0.0


# ---------------------------------------------------------------- wake-up
class Wake:
    """5 pictures a second, 160 px high: Frigate's motion maths in the painted area; a blob counts once it lived 5 frames and travelled
    half its own height (webs, rain and leaves do not), unless the texture under it stayed the same (a light or a shadow). Its height = the smaller of
    first and now: somebody who comes up to the camera grows faster than they travel (there for 3 s, woke it only once they were gone).
    When more than ALL of the painted area moves at once (night vision switches, a lamp goes on, somebody right in front of the camera) there are no
    separate blobs to follow, so the detector looks: a person once walked past during such a switch."""
    N, TRAVEL, GAP, SAME, LAG, ALL = 5, 0.5, 2, 0.9, 10, 0.5

    def __init__(self, cam, shape):
        a = AREA[cam]
        m = cv2.resize(np.array([[c == "1" for c in r] for r in a["grid"]], np.uint8) * 255, (shape[1], shape[0]), interpolation=cv2.INTER_NEAREST)
        x1, y1, x2, y2 = CLOCK.get(cam, (0, 0, 0, 0))
        if cam in CLOCK:
            m[int(y1 * shape[0]):int(y2 * shape[0]) + 1, int(x1 * shape[1]):int(x2 * shape[1]) + 1] = 0
        self.m, self.tracks, self.hist = ImprovedMotionDetector(shape, MotionConfig(mask=m), interpolation=cv2.INTER_AREA), [], []

    def __call__(self, gray):
        g = cv2.GaussianBlur(gray, (3, 3), 0)
        self.hist = (self.hist + [g])[-(self.LAG + 1):]
        bx, used, out = self.m.detect(gray), set(), []
        mid = lambda b: ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        far = lambda p, q: abs(p[0] - q[0]) + abs(p[1] - q[1])
        for tr in self.tracks:  # [first centre, last box, age, missed, first height]
            lb = tr[1]
            best = min(((far(mid(b), mid(lb)), i) for i, b in enumerate(bx) if i not in used), default=None)
            if best and best[0] <= max(lb[2] - lb[0], lb[3] - lb[1], 1):
                used.add(best[1])
                b = bx[best[1]]
                tr[1], tr[2], tr[3] = b, tr[2] + 1, 0
                if tr[2] >= self.N and far(mid(b), tr[0]) >= self.TRAVEL * max(min(b[3] - b[1], tr[4]), 1):
                    out.append(b)
            else:
                tr[3] += 1
        self.tracks = [t for t in self.tracks if t[3] <= self.GAP] + [[mid(b), b, 1, 0, b[3] - b[1]] for i, b in enumerate(bx) if i not in used]
        return self.m.share > self.ALL or (any(not self.light(g, b) for b in out) if len(self.hist) > self.LAG else bool(out))

    def light(self, g, b):
        w, h = b[2] - b[0], b[3] - b[1]
        if min(w, h) < 6:
            return False
        s = np.s_[max(0, int(b[1] - h / 2)):min(g.shape[0], int(b[3] + h / 2) + 1), max(0, int(b[0] - w / 2)):min(g.shape[1], int(b[2] + w / 2) + 1)]
        p, q = (z.astype(np.float32) - z.mean() for z in (g[s], self.hist[0][s]))
        d = float(np.sqrt((p * p).sum() * (q * q).sum()))
        return d < 1e-3 or float((p * q).sum()) / d >= self.SAME


# ---------------------------------------------------------------- rules
# Cut off by the bottom edge = right under the camera, where even a bent person is big. In hundreds of clips with people there, the larger
# side was never under 0.40 of a standing person; the two cats that looked most human were 0.26 and 0.27. Someone almost out of the picture
# can be that small, so this alone never rejects: is_cat() in trigger.py also wants a cat score. Not for cameras where people sit or
# are half hidden: they can be that small.
EDGE_FLOOR, EDGE_CAMS = 0.33, set(house.having("small_at_edge_is_doubtful")) & set(FIT)


def tiny_at_edge(cam, b):
    H, W = NATIVE[cam]
    return cam in EDGE_CAMS and b[3] >= 0.98 and b[1] > 0.01 and max((b[3] - b[1]) * H, (b[2] - b[0]) * W) / sum(FIT[cam][:2]) < EDGE_FLOOR


def size_ok(cam, b):
    H = NATIVE[cam][0]
    if (b[3] - b[1]) * H < MIN_PERSON_PX:
        return False
    if b[1] <= 0.01:
        return True  # cut at the top: height unknown
    if cam not in FIT:
        return True
    a, c, lo = FIT[cam]
    y = 1.0 if b[3] >= 0.99 else b[3]
    return (b[3] - b[1]) * H / max(1.0, a + c * min(max(y, lo - 0.05), 1.0)) >= SIZE_FLOOR


# Does the vehicle drive, or does only its boot lid, a door or a person beside it move? Two questions, on 2 292 vehicle visits of a year:
# 1. Did the whole box move? Opposite edges must shift the same way by MOVED of its size; a lid or a door moves one edge only.
# 2. If not: do points all over the bodywork shift together? Needed for cars that creep a few cm or shrink into the distance.
# Together: 0 of 175 parked cars and 0 boot lids counted as driving; the same for MOVED 0.15 to 0.2.
MOVED, SAME_SPOT = 0.15, 0.3


def moved_whole(a, b):
    """Box a earlier, box b now: the share of its size by which the whole box moved."""
    out = []
    for p, q in ((0, 2), (1, 3)):
        u, v = b[p] - a[p], b[q] - a[q]
        if a[p] < .005 and b[p] < .005:
            u = v  # cut off by the picture: that edge can not move
        if a[q] > .995 and b[q] > .995:
            v = u
        out.append(min(abs(u), abs(v)) / min(a[q] - a[p], b[q] - b[p]) if u * v > 0 else 0)
    return max(out)


TOGETHER, SPAN = 0.25, 0.4


def shifts_together(r, g, x, ppl):
    """r = earlier picture, g = now (grey, same size), x = vehicle box now, ppl = person boxes of both seconds (left out)."""
    H, W = g.shape
    m = np.zeros_like(r)
    x1, y1, x2, y2 = (int(v) for v in (x[0] * W, x[1] * H, x[2] * W, x[3] * H))
    m[max(0, y1):y2, max(0, x1):x2] = 255
    for p in ppl:
        m[max(0, int(p[1] * H) - 4):int(p[3] * H) + 4, max(0, int(p[0] * W) - 4):int(p[2] * W) + 4] = 0
    w, h = max(8, x2 - x1), max(8, y2 - y1)
    p0 = cv2.goodFeaturesToTrack(r, 250, .01, max(3, min(w, h) / 25), mask=m, blockSize=5)
    if p0 is None or len(p0) < 8:
        return False
    q = dict(winSize=(21, 21), maxLevel=3)
    p1, s1, _ = cv2.calcOpticalFlowPyrLK(r, g, p0, None, **q)
    p2, s2, _ = cv2.calcOpticalFlowPyrLK(g, r, p1, None, **q)  # and back: a point that does not return to its start was lost
    ok = (s1.ravel() > 0) & (s2.ravel() > 0) & (np.linalg.norm((p2 - p0).reshape(-1, 2), axis=1) < 1)
    u, v = p0.reshape(-1, 2)[ok], p1.reshape(-1, 2)[ok]
    mv = np.linalg.norm(v - u, axis=1) > max(1.5, .01 * w)
    if len(u) < 8 or mv.sum() < 6:
        return False
    A, inl = cv2.estimateAffinePartial2D(u[mv], v[mv], method=cv2.RANSAC, ransacReprojThreshold=max(1.5, .012 * w))
    if A is None or not .8 < np.hypot(A[0, 0], A[1, 0]) < 1.25:
        return False
    i = inl.ravel() > 0
    e = np.percentile(u[mv][i], [5, 95], axis=0)
    return bool(i.sum() / len(u) >= TOGETHER and (e[1] - e[0])[0] / w * .5 + (e[1] - e[0])[1] / h * .5 >= SPAN)


# A second opinion: the same model on the same picture at HALF the size. Not because things are too big (over 270 people half size is no
# better at any size), but because the score jumps with every small change of the picture, and the two looks seldom fail together. Somebody
# tilted by the lens and half behind a car door got 0.44 and 0.68. Used for two things only:
# 1. Nobody is sure (best person 0.15 to 0.6): a person it finds counts, but only when large (>= CLOSE of the picture height). Cats that fooled it in
#    16 000 unsure seconds were at most 0.21 high or wide; that person 0.28 to 0.44.
# 2. A vehicle counts only once its own box was SEEN moving: this look has one there that moved or grew by CONFIRM within 3 s, or the box of the
#    normal look did so by JUMP within 1 s (scooters are too small for the half-size look). Ends made-up cars (rain, cloth, open
#    doors): they appear and vanish but never move.
UNSURE, CLOSE, CONFIRM, CONFIRM_S, JUMP = 0.15, 0.26, 0.03, 3, 0.2
# Where a vehicle already stood, a box that only shrinks or grows is a parked car being covered or uncovered (by something inflatable): two opposite
# edges must also shift the same way by SHIFT.
SHIFT = 0.01


def unsure(cam, boxes):
    p = [s for l, s, *b in boxes if l == "person" and in_area(cam, (b[0] + b[2]) / 2, min(b[3], .999))]
    return bool(p) and UNSURE <= max(p) < PERSON_AT


def add_close(boxes, half, aspect):
    """The large people of the half-size look, in place of the weaker boxes of the normal look. aspect = picture width / height."""
    new = [x for x in half if x[0] == "person" and x[1] >= PERSON_AT and max((x[4] - x[2]) * aspect, x[5] - x[3]) >= CLOSE]
    return [x for x in boxes if x[0] != "person" or all(iou(x[2:], n[2:]) <= 0.5 for n in new)] + new


def step(a, b):
    """How much a box moved (both opposite edges the same way) or grew or shrank (in both directions), as a share of its size."""
    if iou(a, b) < 0.1:
        return 9.0
    g = 0.0
    if min(a[0], b[0], a[1], b[1]) >= .005 and max(a[2], b[2], a[3], b[3]) <= .995:
        r, s = (b[2] - b[0]) / (a[2] - a[0]) - 1, (b[3] - b[1]) / (a[3] - a[1]) - 1
        g = min(abs(r), abs(s)) if r * s > 0 else 0.0
    return max(moved_whole(a, b), g)


def pairs(A, B):
    """{box now: the same vehicle's box a second earlier}: each box is used once, best overlap first; what is left over and of similar size (up to 3.5 times) within
    2.5 lengths is a fast one."""
    L, used = {}, set()
    for i, x, y in sorted(((iou(a, b), x, y) for x, a in enumerate(A) for y, b in enumerate(B)), reverse=True):
        if i >= 0.1 and x not in used and y not in L:
            L[y] = x
            used.add(x)
    far = []
    for y, b in enumerate(B):
        for x, a in enumerate(A):
            if y in L or x in used or not 0.286 < (a[2] - a[0]) * (a[3] - a[1]) / ((b[2] - b[0]) * (b[3] - b[1])) < 3.5:
                continue
            d = max(abs(a[p] + a[q] - b[p] - b[q]) / 2 / max(a[q] - a[p], b[q] - b[p]) for p, q in ((0, 2), (1, 3)))
            if d < 2.5:
                far.append((d, x, y))
    for d, x, y in sorted(far):
        if x not in used and y not in L:
            L[y] = x
            used.add(x)
    return {tuple(B[y]): A[x] for y, x in L.items()}


def vehicles(boxes):
    """Vehicle boxes of a half-size look, one per vehicle (car and truck on the same spot = one): [[score, box], ...]"""
    out = []
    for l, s, *b in sorted((x for x in boxes if x[0] in VEHICLES and x[1] >= 0.2), key=lambda x: -x[1]):
        if all(iou(b, c) < .6 for _, c in out):
            out.append([s, b])
    return out


def confirmed(half, normal, k, b, stood=False):
    """half, normal = {second: vehicles(...)} of the two looks. Was the vehicle at b seen moving?
    stood = a vehicle stood there 3 to 8 s ago."""
    def moves(look, now, seconds, least):
        p = now
        for q in range(1, seconds + 1):
            p = pairs([c for _, c in look.get(k - q, [])], [c for _, c in look.get(k - q + 1, [])]).get(tuple(p))
            if p is None:
                return False
            if step(p, now) >= least and (not stood or iou(p, now) < 0.1 or moved_whole(p, now) >= SHIFT):
                return True
        return False
    if any(s >= VEH_AT and iou(now, b) >= 0.3 and moves(half, now, CONFIRM_S, CONFIRM) for s, now in half.get(k, [])):
        return True
    now = max((c for _, c in normal.get(k, [])), key=lambda c: iou(c, b), default=None)
    return now is not None and iou(now, b) >= 0.8 and moves(normal, now, 1, JUMP)


# One limit for every use: a vehicle must have TRAVELLED this share
# of its size within TRAVEL_S, to a spot where no vehicle stood before that in the last STOOD_S: when somebody walks past parked scooters, a box
# can seem to jump from one to the other, or to shift because half of it is hidden.
TRAVEL, TRAVEL_S, STOOD, STOOD_S = 0.15, 12, 0.05, 20
# A vehicle in the near part of the picture has a least length. Example: real ones from 217 px,
# plants that passed for a car with 0.8 up to 142.
NEAR = house.of("vehicle_at_least")


def too_small(cam, b):
    H, W = NATIVE[cam]
    return cam in NEAR and b[3] >= NEAR[cam]["below"] and max((b[2] - b[0]) * W, (b[3] - b[1]) * H) < NEAR[cam]["px"]


def travelled(half, normal, k, b):
    def best(look):
        m = max((c for _, c in look.get(k, [])), key=lambda c: iou(c, b), default=None)
        return m if m is not None and iou(m, b) >= 0.3 else None
    me = [m for m in (b, best(half), best(normal)) if m is not None]
    for look in (half, normal):
        now = p = best(look)
        if now is None:
            continue
        for q in range(1, TRAVEL_S + 1):
            p = pairs([c for _, c in look.get(k - q, [])], [c for _, c in look.get(k - q + 1, [])]).get(tuple(p))
            if p is None:
                break
            if (iou(p, now) < 0.1 or moved_whole(p, now) >= TRAVEL) and all(
                    moved_whole(x, m) >= STOOD for l in (half, normal) for t in range(k - STOOD_S, k - q + 1) for _, x in l.get(t, []) for m in me if iou(x, m) >= 0.3):
                return True
    return False


# Big and close at night the normal look is lost (0.26 to 0.36, or nothing) while the half-size look is sure (0.71 to 0.93). So a
# vehicle also counts when the half-size look alone has it at SURE in two seconds in a row, travelled in both, and still moving by STILL_MOVES in between.
# That last part ends boot lids and people in front of parked cars: their box jumps once and then stands. A car that reverses in a curve moves one
# side of its box only (4 s late): STILL_MOVES within two seconds is enough when an edge moved EDGE_MOVES in each of them.
SURE, STILL_MOVES, EDGE_MOVES = 0.6, 0.05, 0.03
BRIDGE = True


def edge_moved(a, b):
    """The most any edge of the box moved, as a share of its size."""
    return max(abs(b[i] - a[i]) / min(a[j] - a[i % 2], b[j] - b[i % 2]) for i, j in ((0, 2), (2, 2), (1, 3), (3, 3)))


def still_moves(p, b, older):
    """p = the box a second ago, older = two seconds ago or None."""
    whole = lambda x: iou(x, b) < 0.1 or moved_whole(x, b) >= STILL_MOVES
    return whole(p) or (older is not None and whole(older) and edge_moved(p, b) >= EDGE_MOVES and edge_moved(older, p) >= EDGE_MOVES)


def bridged(look, k):
    """look with one second without a box filled in, where the detector was SURE just before and after (two cars overlapping): the box half
    way between them. Weaker boxes are not joined: that made parked scooters and two street cars into one drive."""
    out = dict(look)
    for t in range(k - TRAVEL_S, k + 1):
        if t - 1 not in look:
            continue
        now, mid, old = look.get(t, []), look[t - 1], look.get(t - 2, [])
        have, used = pairs([c for _, c in mid], [c for _, c in now]), pairs([c for _, c in old], [c for _, c in mid])
        A, B = [(s, a) for s, a in old if s >= SURE and a not in used.values()], [(s, b) for s, b in now if s >= SURE and tuple(b) not in have]
        for b, a in pairs([a for _, a in A], [b for _, b in B]).items():
            if iou(a, b) >= 0.4:
                out[t - 1] = out[t - 1] + [(SURE, [(x + y) / 2 for x, y in zip(a, b)])]
    return out


def sure_drive(half, normal, k, ok):
    """Box of a vehicle that the half-size look is sure of, or None. ok(box) = is it a place and size that counts?"""
    if BRIDGE:
        half = bridged(half, k)
    now, before = half.get(k, []), half.get(k - 1, [])
    back = pairs([c for _, c in before], [c for _, c in now])
    older = pairs([c for _, c in half.get(k - 2, [])], [c for _, c in before])
    good = lambda t, s, b: s >= SURE and ok(b) and confirmed(half, normal, t, b, stood=True) and travelled(half, normal, t, b)
    for s, b in now:
        p = back.get(tuple(b))
        if p is None or not still_moves(p, b, older.get(tuple(p))) or not good(k, s, b):
            continue
        if good(k - 1, next(z for z, c in before if c == p), p):
            return s, b
    return None


def is_animal(tr):
    return tr["f"] > tr["p"]


class Rules:
    """One camera, fed once per second it is awake. second() returns the firing boxes: (kind, second, score, box, note, picture).
    A "vehicle" here only says that something may drive; what counts is trigger.py's vehicle()."""
    def __init__(self, cam, is_cat=lambda img, b, s: False, skip=lambda cam, b: False, drives=lambda k, b, riders: True):
        self.cam, self.is_cat, self.skip, self.drives, self.tracks, self.pending, self.last_fire, self.veh_prev = cam, is_cat, skip, drives, [], None, -1e9, None

    def second(self, k, img, pair, boxes):
        cam = self.cam
        boxes = [x for x in boxes if in_area(cam, (x[2] + x[4]) / 2, x[5])]
        objs = [{"b": b, "flag": False, "p": s >= PERSON_AT, "s": s} for l, s, *b in boxes if l == "person" and s >= 0.4]
        strong = [o["b"] for o in objs if o["s"] >= 0.5]
        for l, s, *b in boxes:
            if l not in ANIMALS or s < 0.4:
                continue
            twin = max((o for o in objs), key=lambda o: iou(b, o["b"]), default=None)
            if twin is not None and iou(b, twin["b"]) > 0.5:
                twin["flag"] |= s >= PERSON_AT
            elif not any(inside(b, q) >= 0.5 for q in strong):
                objs.append({"b": b, "flag": s >= PERSON_AT, "p": False, "s": 0})
        self.link(k, objs)
        fires = []
        # people
        an = [(s, b) for l, s, *b in boxes if l in ANIMALS]
        ps = [(s, b) for l, s, *b in boxes if l == "person" and s >= PERSON_AT and size_ok(cam, b) and in_area(cam, (b[0] + b[2]) / 2, min(b[3], .999)) and area_share(cam, b) >= PERSON_AREA
              and not any(t >= s and iou(b, c) > 0.5 for t, c in an) and not self.skip(cam, b)]
        fresh = k - self.last_fire > QUIET
        ok = [(s, b) for s, b in ps if pair and pair.moved(b) and not any(o["b"] == b and is_animal(o["tr"]) for o in objs)]
        ok = [(s, b) for s, b in ok if not (fresh and self.is_cat(img, b, s))]
        track = lambda b: next((o["tr"] for o in objs if o["b"] == b), {"f": 0, "p": 1})
        if self.pending and self.pending[0] == k - 1 and any(iou(b, c) >= GUARD_IOU for _, b, _t in self.pending[1] for _, c in ok):
            fires += [("person", k - 1, s, b, "confirmed by the next second", self.pending[2]) for s, b, t in self.pending[1] if not is_animal(t)]
        self.pending = None
        if ok and pair.whole_picture_changed():
            self.pending = (k, [(s, b, track(b)) for s, b in ok], img)  # a light went on or off: wait for the next second
        else:
            fires += [("person", k, s, b, "", img) for s, b in ok if not is_animal(track(b))]
        # vehicles
        if cam in VEH_CAMS and pair:
            riders = [b for l, s, *b in boxes if l == "person" and s >= 0.3]
            vs = [(s, b) for l, s, *b in boxes if l in VEHICLES and s >= VEH_AT and b[3] - b[1] >= VEH_HIGH and in_area(cam, (b[0] + b[2]) / 2, min(b[3], .999))
                  and not too_small(cam, b) and area_share(cam, b) >= VEH_AREA and not self.skip(cam, b) and pair.flow_share(b, riders) >= FLOW_SHARE]
            if vs:
                if self.veh_prev == k - 1:
                    fires += [("vehicle", k, s, b, "", img) for s, b in vs if self.drives(k, b, riders)]
                self.veh_prev = k
        out = []
        for f in fires:
            out.append((f[1] - self.last_fire > QUIET, *f))
            if f[0] == "person":  # a vehicle here is only a maybe: it must not make a person's alarm "not the first"
                self.last_fire = f[1]
        return out

    def link(self, k, objs):
        """Follow things from second to second, so an animal stays an animal in the seconds YOLO calls it a person."""
        live = [t for t in self.tracks if k - t["k"] <= TRACK_GAP]
        def cost(a, b):
            return math.hypot((a[0] + a[2] - b[0] - b[2]) / 2, (a[1] + a[3] - b[1] - b[3]) / 2) / max(a[3] - a[1], b[3] - b[1])
        uo, ut = set(), set()
        for c, n, m in sorted((cost(o["b"], t["b"]), n, m) for n, o in enumerate(objs) for m, t in enumerate(live)):
            if c < 1.0 and n not in uo and m not in ut:
                uo.add(n)
                ut.add(m)
                objs[n]["tr"] = live[m]
        for o in objs:
            if "tr" not in o:
                o["tr"] = {"f": 0, "p": 0}
                live.append(o["tr"])
            t = o["tr"]
            t["b"], t["k"], t["f"], t["p"] = o["b"], k, t["f"] + o["flag"], t["p"] + o["p"]
        self.tracks = live
