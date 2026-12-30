"""Is this "person" box really a cat? Two small frozen models (DINOv2 small 22 M + MobileNetV3 small 2.5 M parameters)
and one trained linear step ("cat or person"), run only on boxes that are about to count as a person fire.
Trained on ~1 800 cats and ~37 000 person seconds from the owner's own cameras. Score > 0 leans cat; >= CUT = cat.
Off-the-shelf classifiers fail here: ImageNet has never seen a cat from a ceiling camera ("nematode", "skunk", "fox terrier").
Without the trained step (another house: head.npz is missing) no model runs, the score is always 0 = undecided: then only the rules below that look at the picture
itself decide (same top half as before, seen as a cat a moment ago), and nobody is held back for looking strange.
Files in DIR: dinov2s.onnx, mobilenet_v3_small.onnx, head.npz (w, b, mu, sd), bank.npy, mean.npy. The crop must stay as it was in the training."""
import os
import cv2, numpy as np

DIR = os.environ.get("CAT_DIR", "/models/cat")
CUT = float(os.environ.get("CAT_CUT", "1.0"))
MEAN, STD = np.array([.485, .456, .406], "float32"), np.array([.229, .224, .225], "float32")


def crop(g, b):
    """Square of 1.3 x the longer box side around the box (grey where it leaves the picture), 224 px, normalised NCHW."""
    H, W = g.shape[:2]
    s = max(8, int(max((b[2] - b[0]) * W, (b[3] - b[1]) * H)))
    x, y = int((b[0] + b[2]) / 2 * W), int((b[1] + b[3]) / 2 * H)
    p = cv2.copyMakeBorder(g[max(0, y - s):y + s, max(0, x - s):x + s], max(0, s - y), max(0, y + s - H), max(0, s - x), max(0, x + s - W),
                           cv2.BORDER_CONSTANT, value=(114,) * 3)
    if 2 * s > 512:
        p = cv2.resize(p, (512, 512), interpolation=cv2.INTER_AREA)
    n = p.shape[0]
    a = int(n * .175)
    p = p[a:n - a, a:n - a, ::-1]
    p = cv2.resize(p, (224, 224), interpolation=cv2.INTER_AREA if p.shape[0] > 224 else cv2.INTER_CUBIC)
    return ((p / 255 - MEAN) / STD).transpose(2, 0, 1)[None].astype("float32")


# A cat in front of a garden object makes YOLO draw a person box around both. A person hides what is behind their head and
# chest; behind a cat the top half of the box stays what it was. So: same top half as an earlier picture AND a score that is not clearly a person = cat.
# Dark or plain places have no texture to compare and never count as "same". Checked on every person second it could touch.
SAME, SAME_CUT, SAME_TEXTURE, REF_H, REF_MIN, REF_MAX = 0.93, -1.5, 8, 288, 3, 120


def small(img):
    return cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (round(img.shape[1] * REF_H / img.shape[0]), REF_H), interpolation=cv2.INTER_AREA)


def near(a, b, m=.3):
    w, h = (a[2] - a[0]) * m, (a[3] - a[1]) * m
    return a[0] - w < b[2] and a[2] + w > b[0] and a[1] - h < b[3] and a[3] + h > b[1]


def before(past, k, b):
    """The newest small picture at least REF_MIN s old that had no person near box b, or None."""
    return next((g for t, g, ps in reversed(past) if REF_MIN <= k - t <= REF_MAX and not any(near(b, p) for p in ps)), None)


# only for people that the half-size look adds: an inflatable toy looked like a person when an insect flew over it. The box is cut in
# 4 x 4 parts; the toy 13 and 15 parts unchanged, 316 real people at most 12.
UNCHANGED = 13


def unchanged(past, k, img, b):
    r = before(past, k, b)
    if r is None:
        return False
    n, (H, W), same = small(img), r.shape, 0
    s = np.s_[int(b[1] * H):max(int(b[3] * H), int(b[1] * H) + 8), int(b[0] * W):max(int(b[2] * W), int(b[0] * W) + 8)]
    u, v = (cv2.GaussianBlur(z, (3, 3), 0)[s].astype("float32") for z in (r, n))
    for x, y in ((p, q) for a, c in zip(np.array_split(u, 4), np.array_split(v, 4)) for p, q in zip(np.array_split(a, 4, 1), np.array_split(c, 4, 1))):
        if not x.size:
            continue
        if x.std() < 3 and y.std() < 3:  # nothing to compare in there: only the brightness
            same += abs(x.mean() - y.mean()) < 12
        else:
            same += ((x - x.mean()) * (y - y.mean())).mean() / (x.std() * y.std() + 1e-3) > 0.9
    return same >= UNCHANGED


def same_top(past, k, img, b):
    """past = [(second, small grey picture, person boxes >= 0.25)], oldest first. Correlation of the top half of box b with the newest picture that is
    at least REF_MIN s old and had no person near; None when there is none or nothing to compare."""
    r = before(past, k, b)
    if r is None:
        return None
    n, (H, W) = small(img), r.shape
    s = np.s_[int(b[1] * H):max(int(b[1] * H) + 4, int((b[1] + b[3]) / 2 * H)), int(b[0] * W):max(int(b[0] * W) + 4, int(b[2] * W))]
    u, v = (cv2.GaussianBlur(z, (3, 3), 0)[s].astype("float32").ravel() for z in (r, n))
    if u.std() < SAME_TEXTURE:
        return None
    return round(float(((u - u.mean()) * (v - v.mean())).mean() / (u.std() * v.std() + 1e-3)), 3)


# YOLO often calls a cat "cat" for a while and then "person" for one second, sometimes with a box so different (cat and object together) that the
# tracks in core.py do not connect them. So: a cat or dog seen in the middle of this box 1 to 5 s ago, more surely than any person there, and a
# cat score that does not clearly say person = cat. On 30 564 person seconds of the year this holds none.
SEEN_AT, SEEN_CUT, SEEN_S, WAS_CUT = 0.3, -0.5, 5, 0.0


def seen_cat(seen, k, b):
    """seen = [(second, boxes as YOLO gave them)]"""
    e = {"a": 0.0, "p": 0.0}
    for t, boxes in seen:
        if 1 <= k - t <= SEEN_S:
            for l, s, *c in boxes:
                if l in ("cat", "dog", "person") and b[0] - .01 <= (c[0] + c[2]) / 2 <= b[2] + .01 and b[1] - .01 <= (c[1] + c[3]) / 2 <= b[3] + .01:
                    w = "p" if l == "person" else "a"
                    e[w] = max(e[w], s)
    return e["a"] >= SEEN_AT and e["a"] > e["p"]


def was_cat(verdicts, k, b):
    """This check itself said cat here 1 to 5 s ago (verdicts = [(second, box)]): one unsure second does not turn it into a person. Same distance
    limit as the tracks in core.py. Only while the check still leans cat (score above WAS_CUT)."""
    lim = lambda c: max(b[3] - b[1], c[3] - c[1])
    return any(1 <= k - t <= SEEN_S and abs(b[0] + b[2] - c[0] - c[2]) / 2 < lim(c) and abs(b[1] + b[3] - c[1] - c[3]) / 2 < lim(c) for t, c in verdicts)


# A picture that looks like none of the ~37 500 known person pictures (mean similarity of the DINOv2 numbers to the 5 nearest) does not alarm by
# itself when YOLO is unsure too: it waits for a second firing second (a one-second white blur at the lens, 0.351, YOLO 0.60). Of about 11 900
# real starts 19 are this strange, but YOLO gave all of them 0.76 or more, so none waits. Nothing extra runs: the numbers come from the cat check.
KNOWN, WEAK, STRANGE_WAIT = 0.39, 0.7, 5
# The same for somebody only the half-size look sees while the normal look gives less than FAINT, with a wider limit (a spider web, 0.63 against 0.22, similarity
# 0.447). Among the 427 starts that only the half-size look sees this holds back one person (3 s) and a toy.
KNOWN_FAINT, FAINT = 0.5, 0.25


class CatCheck:
    def __init__(self, device="CPU", threads=2):
        self.trained = os.path.exists(f"{DIR}/head.npz")
        if not self.trained:
            return
        import openvino as ov
        core, self.m = ov.Core(), []  # no pinning: pinned copies all land on core 0 and starve each other (1.8 s instead of 0.05)
        cfg = {"PERFORMANCE_HINT": "LATENCY", **({"INFERENCE_NUM_THREADS": threads, "ENABLE_CPU_PINNING": False} if device == "CPU" else {})}
        for n in ("dinov2s", "mobilenet_v3_small"):
            self.m.append(core.compile_model(core.read_model(f"{DIR}/{n}.onnx"), device, cfg))
        self.h = dict(np.load(f"{DIR}/head.npz"))
        self.bank = None
        if os.path.exists(f"{DIR}/bank.npy"):  # only our house: numbers of people seen here. Elsewhere everybody would look strange
            self.bank, self.mean = np.load(f"{DIR}/bank.npy").astype("float32"), np.load(f"{DIR}/mean.npy")
        self.score(np.zeros((64, 64, 3), "uint8"), [.25, .25, .75, .75])

    def look(self, img, box):
        """-> (cat score, how much it looks like people already seen)"""
        if not self.trained:
            return 0.0, 1.0
        x = crop(img, box)
        p = [(r := m(x)[0][0]) / np.linalg.norm(r) * 8 for m in self.m]
        cat = float((np.concatenate(p) - self.h["mu"]) / self.h["sd"] @ self.h["w"] + self.h["b"])
        if self.bank is None:
            return cat, 1.0
        d = p[0] - self.mean
        near5 = np.partition(self.bank @ (d / np.linalg.norm(d)).astype("float32"), -5)[-5:]
        return cat, float(near5.mean())

    def score(self, img, box):
        return self.look(img, box)[0]
