"""Whose face is it? InsightFace buffalo_l (SCRFD finds the face, ArcFace describes it) with onnxruntime on the processor, without the insightface package.
Same models, threshold and gallery as frigate-better-face-recognition: 30 of 36 labelled pictures right, 0 wrong, 6 without a name.
How good a picture is: eDifFIQA (large), 0 to 100, the same score as in that add-on. Only for the pictures handed to Home Assistant.
Gallery: DIR/gallery.npz ("names", "emb", and "junk" = things that are no faces). Private: never in the repo. Loaded only while somebody is there."""
import base64, ctypes, gc, os, time
import cv2, numpy as np

DIR, LAST = os.environ.get("FACES", "/faces"), os.environ.get("DATA", "/out") + "/gallery.npz"
FACE_AT, SAME, JUNK = 0.5, 0.45, 0.5  # SAME: pictures of other people were at most 0.36 like the known ones, no known one was missed
SHAPE = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655], [70.7299, 92.2041]], np.float32)


def there():
    """The face models are not part of this program (their makers allow research only): without them nobody is looked for."""
    return all(os.path.exists(f"{DIR}/{n}.onnx") for n in ("det_10g", "w600k_r50"))


def align(img, pts):
    """112 x 112 face, eyes, nose and mouth where ArcFace expects them (Umeyama's similarity transform)."""
    a, b = np.asarray(pts, np.float64), SHAPE.astype(np.float64)
    ma, mb = a.mean(0), b.mean(0)
    A, B = a - ma, b - mb
    U, S, Vt = np.linalg.svd(B.T @ A / 5)
    d = np.array([1.0, np.sign(np.linalg.det(U) * np.linalg.det(Vt))])
    R = U @ np.diag(d) @ Vt
    s = (S * d).sum() / A.var(0).sum()
    return cv2.warpAffine(img, np.hstack([s * R, (mb - s * R @ ma)[:, None]]), (112, 112), borderValue=0)


def cut(img, b):
    """JPEG of face box b with a margin, at most 320 px."""
    x0, y0, x1, y1 = (int(v) for v in (b[0] * 1.5 - b[2] * .5, b[1] * 1.5 - b[3] * .5, b[2] * 1.5 - b[0] * .5, b[3] * 1.5 - b[1] * .5))
    p = img[max(0, y0):y1, max(0, x0):x1]
    r = min(1, 320 / max(p.shape[:2]))
    return cv2.imencode(".jpg", cv2.resize(p, None, fx=r, fy=r, interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()


def options(ort):
    """Two threads, and no memory kept back between pictures: with it the three models needed 1.2 GB."""
    o = ort.SessionOptions()
    o.intra_op_num_threads, o.log_severity_level, o.enable_cpu_mem_arena, o.enable_mem_pattern = 2, 3, False, False
    return o


class Faces:
    def __init__(self):
        self.det = self.rec = self.fiqa = None
        self.used, self.same, self.junk_at = 0.0, SAME, JUNK
        self.load_gallery()

    def take(self, x, save):
        """Known faces from Home Assistant: {"names": [...], "emb": base64 of float16 n x 512, "junk": the same}. Kept in `save` for a start without Home Assistant."""
        get = lambda k: np.frombuffer(base64.b64decode(x[k]), np.float16).astype(np.float32).reshape(-1, 512)
        names, emb, junk = np.array(x["names"]), get("emb"), get("junk")
        if not len(names) or len(names) != len(emb):
            return "not usable, the old ones stay"
        emb, junk = (a / np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-6) for a in (emb, junk))
        self.emb, self.names, self.junk = emb, names, junk
        self.same, self.junk_at = (min(.9, max(.2, float(x.get(k, d)))) for k, d in (("same", SAME), ("junk_at", JUNK)))  # the owner's settings in the panel
        np.savez(save + ".tmp.npz", names=names, emb=emb, junk=junk)
        os.replace(save + ".tmp.npz", save)
        return f"{len(names)} pictures of {len(set(x['names']))} people"

    def load_gallery(self):
        p = LAST if os.path.exists(LAST) else f"{DIR}/gallery.npz"
        if not os.path.exists(p):  # nobody named yet
            self.names, self.emb, self.junk = np.array([], str), np.zeros((0, 512), np.float32), np.zeros((0, 512), np.float32)
            return
        z = np.load(p)
        self.names, self.emb, self.junk = z["names"], z["emb"].astype(np.float32), z["junk"].astype(np.float32)

    def ready(self):
        self.used = time.monotonic()
        if self.det is None:
            import onnxruntime as ort
            o = options(ort)
            self.det, self.rec = (ort.InferenceSession(f"{DIR}/{n}.onnx", o, providers=["CPUExecutionProvider"]) for n in ("det_10g", "w600k_r50"))

    def rest(self, after=120):
        if self.det is not None and time.monotonic() - self.used > after:
            self.det = self.rec = self.fiqa = None
            gc.collect()
            try:
                ctypes.CDLL("libc.so.6").malloc_trim(0)  # give the memory back to the system
            except OSError:
                pass

    def find(self, img, size=640):
        """[(score, box, five points)] in pixels of img."""
        self.ready()
        H, W = img.shape[:2]
        r = size / max(H, W)
        small = cv2.resize(img, (max(1, round(W * r)), max(1, round(H * r))), interpolation=cv2.INTER_AREA if r < 1 else cv2.INTER_LINEAR)
        pad = np.zeros((size, size, 3), np.uint8)
        pad[:small.shape[0], :small.shape[1]] = small
        out = self.det.run(None, {self.det.get_inputs()[0].name: cv2.dnn.blobFromImage(pad, 1 / 128, (size, size), (127.5,) * 3, swapRB=True)})
        S, B, K = [], [], []
        for i, st in enumerate((8, 16, 32)):
            sc, bb, kp = out[i].reshape(-1), out[i + 3].reshape(-1, 4) * st, out[i + 6].reshape(-1, 5, 2) * st
            n = size // st
            c = np.repeat(np.stack(np.mgrid[:n, :n][::-1], -1).reshape(-1, 2) * st, 2, 0).astype(np.float32)
            m = sc >= FACE_AT
            S.append(sc[m]); B.append(np.hstack([c[m] - bb[m][:, :2], c[m] + bb[m][:, 2:]])); K.append(c[m][:, None] + kp[m])
        S, B, K = np.concatenate(S), np.concatenate(B) / r, np.concatenate(K) / r
        if not len(S):
            return []
        keep = cv2.dnn.NMSBoxes([[float(b[0]), float(b[1]), float(b[2] - b[0]), float(b[3] - b[1])] for b in B], S.tolist(), FACE_AT, 0.4)
        return [(float(S[i]), B[i], K[i]) for i in np.array(keep).reshape(-1)]

    def describe(self, img, pts):
        self.ready()
        e = self.rec.run(None, {self.rec.get_inputs()[0].name: cv2.dnn.blobFromImage(align(img, pts), 1 / 127.5, (112, 112), (127.5,) * 3, swapRB=True)})[0][0]
        return e / np.linalg.norm(e)

    def quality(self, img, pts):
        """0 to 100, or None without the model."""
        self.used = time.monotonic()
        if self.fiqa is None:
            if not os.path.exists(f"{DIR}/ediffiqa_l.onnx"):
                return None
            import onnxruntime as ort
            o = options(ort)
            self.fiqa = ort.InferenceSession(f"{DIR}/ediffiqa_l.onnx", o, providers=["CPUExecutionProvider"])
        q = self.fiqa.run(None, {self.fiqa.get_inputs()[0].name: cv2.dnn.blobFromImage(align(img, pts), 1 / 127.5, (112, 112), (127.5,) * 3, swapRB=True)})[0]
        return round(min(100.0, max(0.0, float(np.squeeze(q)) * 100)), 1)

    def picture(self, data):
        """A picture added by hand, or an old tight crop: (score, embedding, quality, JPEG of the face) of its biggest face, or None."""
        img = cv2.imdecode(np.frombuffer(data, np.uint8), 1)
        if img is None:
            return None
        m = max(img.shape[:2]) // 2
        img = cv2.copyMakeBorder(img, m, m, m, m, cv2.BORDER_CONSTANT)  # a face that fills the picture is not found without a border
        r = self.find(img) or self.find(img, 1280)  # a small face in a big picture
        if not r:
            return None
        s, b, pts = max(r, key=lambda x: (x[1][2] - x[1][0]) * (x[1][3] - x[1][1]))
        return s, self.describe(img, pts), self.quality(img, pts), cut(img, b)

    def like(self, e, name):
        """How alike to this person, 0 without a picture of them."""
        names, emb = self.names, self.emb
        m = names == name
        return float((emb[m] @ e).max()) if m.any() else 0.0

    def who(self, e):
        """(name or None, how alike)"""
        if len(self.junk) and float((self.junk @ e).max()) >= self.junk_at:
            return None, 0.0
        names, emb = self.names, self.emb  # take() may swap them meanwhile
        if not len(names):
            return None, 0.0
        s = emb @ e
        i = int(s.argmax())
        return (str(names[i]) if s[i] >= self.same else None), float(s[i])
