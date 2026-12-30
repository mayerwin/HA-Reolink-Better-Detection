"""Reads one camera, forever, straight from the camera.

Small stream normally. When it gives no picture for STALL s, the connection is closed and opened again; when that brings no picture either, the camera's big stream
is used, shrunk to the same size, until the small one works again (looked at every PROBE_S, beside it). It happens: a camera sent sound but no
picture on its small stream for 6 minutes, new connections included, while its big stream kept working. A read timeout alone never notices that: sound packets
keep it alive, so the clock here counts pictures only.
prefer(True) turns the two streams round (switch "4K all the time"): the big stream normally, the small one while the big one gives no picture.
Never slower than one try every 5 s, except after a refused login (LOGIN_S): cameras lock out whoever keeps trying a wrong password."""
import os, threading, time, urllib.parse
import av, cv2
from house import CHANNEL, HOSTS, SMALL


STALL, OPEN_S, PROBE_S, LOGIN_S = 4, 6, 30, 120
NAME, OTHER = {"sub": "small", "main": "BIG"}, {"sub": "main", "main": "sub"}
TEST = os.environ.get("FEED_URL")  # tests, or a relay: "rtsp://127.0.0.1:8554/{cam}_{stream}"


def url(cam, stream):
    if TEST:
        return TEST.format(cam=cam, stream=stream)
    q = lambda k: urllib.parse.quote(os.environ[k], safe="")
    return f"rtsp://{q('REOLINK_USER')}:{q('REOLINK_PASSWORD')}@{HOSTS[cam]}:554/Preview_{CHANNEL[cam] + 1:02d}_{stream}"


class NoPicture(Exception):
    pass


def frames(cam, stream, open_s=OPEN_S, stall=STALL):
    """Decoded frames of one connection. Raises NoPicture when none came for `stall` s (the first may take `open_s`)."""
    limit = time.monotonic() + open_s
    with av.open(url(cam, stream), options={"rtsp_transport": "tcp", "analyzeduration": "2000000", "probesize": "2000000"}, timeout=(open_s, stall)) as c:
        if not c.streams.video:
            raise NoPicture("no video in the stream")
        v = c.streams.video[0]
        v.thread_type = "SLICE"
        if stream == "main":
            v.codec_context.thread_count = 1  # ffmpeg's own choice (one per processor core) keeps so many 4K pictures that it needs five times the memory
        for p in c.demux():  # sound too: only then the clock below runs while the camera sends nothing else
            if p.stream.type == "video":
                for f in p.decode():
                    limit = time.monotonic() + stall
                    yield f
            if time.monotonic() > limit:
                raise NoPicture(f"no picture for {stall} s")


class Feed(threading.Thread):
    """Calls got(cam, time, picture) at most `fps` times a second, always in the small size, and full(cam, time, frame) with the same picture in 4K while the big
    stream is the wanted one. .stream = what it reads now, .first = what it should read."""
    def __init__(self, cam, got, log, fps=5, full=None):
        super().__init__(daemon=True, name=f"feed-{cam}")
        self.cam, self.got, self.log, self.fps, self.full = cam, got, log, fps, full
        self.stream = self.first = "sub"
        self.back, self.turn = threading.Event(), threading.Event()  # the wanted stream works again; another one is wanted
        self.start()

    def prefer(self, big):
        first = "main" if big else "sub"
        if first != self.first:
            self.first = first
            self.turn.set()

    def probe(self, stop):
        while not stop.wait(PROBE_S):
            try:
                it, n = frames(self.cam, self.first), 0
                for _ in it:
                    n += 1
                    if n == 20:  # a stream that lives, not one last picture
                        self.back.set()
                        break
                it.close()
            except Exception as x:
                self.log(self.cam, NAME[self.first], "stream still not back:", type(x).__name__, str(x)[:60] if isinstance(x, NoPicture) else "")

    def once(self):
        """One connection. True if it gave a picture."""
        n, nxt, stop, size = 0, 0.0, threading.Event(), SMALL[self.cam]
        big, other = self.stream == "main", self.stream != self.first
        self.back.clear()
        if other:
            threading.Thread(target=self.probe, args=(stop,), daemon=True).start()
        try:
            for f in frames(self.cam, self.stream):
                t = time.time()
                n += 1
                if n == 1:
                    self.log(self.cam, "pictures from the", NAME[self.stream], f"stream, the {NAME[self.first]} one gives none" if other else "stream")
                if self.turn.is_set() or other and self.back.is_set():
                    return True
                if t < nxt:
                    continue
                nxt = max(nxt + 1 / self.fps, t - 1 / self.fps)
                img = f.to_ndarray(format="bgr24")
                self.got(self.cam, t, cv2.resize(img, size, interpolation=cv2.INTER_AREA) if big else img)
                if big and not other and self.full:
                    try:
                        self.full(self.cam, t, f)
                    except Exception as x:  # only the face search needs it: the detection goes on
                        self.log(self.cam, "4K picture not shared:", type(x).__name__, str(x)[:80])
                        self.full = None
            return n > 0
        finally:
            stop.set()

    def run(self):
        failed = tries = 0
        while True:
            wait, dead = 1 if failed < 6 else 5, False
            if self.turn.is_set():
                self.turn.clear()
                self.stream, tries = self.first, 0
            try:
                ok = self.once()
            except Exception as x:
                ok, dead = False, isinstance(x, NoPicture)  # the camera answers and even sends sound: the same stream again would not help
                self.log(self.cam, self.stream, "stream lost:", type(x).__name__, str(x)[:60] if isinstance(x, NoPicture) else "")
                if type(x).__name__ in ("HTTPUnauthorizedError", "HTTPForbiddenError"):
                    wait = LOGIN_S
            if self.stream != self.first or self.back.is_set():
                self.stream, tries = self.first, 0
            else:  # the wanted stream is lost: once more, then the other one; at once when only its picture is missing
                tries = 2 if dead else 1 if ok else tries + 1
                self.stream = OTHER[self.first] if tries >= 2 else self.first
            failed = 0 if ok else failed + 1
            time.sleep(0.2 if self.back.is_set() or self.turn.is_set() else wait)
