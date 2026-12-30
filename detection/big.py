"""The last SLOTS 4K pictures of a camera in shared memory (about 2 s), written by the detection while its 4K stream is always on (switch in Home Assistant's
panel) and read by pictures.py: the face search starts at once and even a little before the person was detected, and nobody opens a second stream.
The writer never waits for a reader. A picture that was overwritten while being read is noticed by its time stamp and thrown away."""
import os, time
import av, numpy as np

DIR, SLOTS, FORMATS = os.environ.get("BIG", "/big"), 10, ("yuv420p", "yuvj420p")
HEAD = 2 + SLOTS  # float64: width * 10 + number of the format, height, then the time of every slot (0 = being written)


class Writer:
    def __init__(self):
        self.open = {}

    def __call__(self, cam, t, f):
        w, h = f.width, f.height
        m = self.open.get(cam)
        if m is None or m[2] != (w, h, f.format.name):
            self.drop(cam)
            p = f"{DIR}/{cam}.new"
            with open(p, "wb") as x:
                x.truncate(4096 + SLOTS * w * h * 3 // 2)
            head, data = np.memmap(p, np.float64, "r+", 0, HEAD), np.memmap(p, np.uint8, "r+", 4096, (SLOTS, h * 3 // 2, w))
            head[:2] = w * 10 + FORMATS.index(f.format.name), h
            os.replace(p, f"{DIR}/{cam}")
            m = self.open[cam] = [head, data, (w, h, f.format.name), 0]
        head, data, _, i = m
        head[2 + i] = 0
        data[i] = f.to_ndarray()
        head[2 + i] = t
        m[3] = (i + 1) % SLOTS

    def drop(self, cam):
        """The memory is free again as soon as the last reader is done."""
        if self.open.pop(cam, None) or os.path.exists(f"{DIR}/{cam}"):
            try:
                os.remove(f"{DIR}/{cam}")
            except OSError:
                pass


class Gone(Exception):
    pass


def fresh(cam, age=1.5):
    try:
        return time.time() - np.memmap(f"{DIR}/{cam}", np.float64, "r", 0, HEAD)[2:].max() < age
    except (OSError, ValueError):
        return False


def frames(cam, since, wait=2.0):
    """(time, function that gives the BGR picture or None) from `since` on, oldest first, then live. Raises Gone when nothing new came for `wait` s."""
    try:
        head = np.memmap(f"{DIR}/{cam}", np.float64, "r", 0, HEAD)
        w, k, h = int(head[0]) // 10, int(head[0]) % 10, int(head[1])
        data = np.memmap(f"{DIR}/{cam}", np.uint8, "r", 4096, (SLOTS, h * 3 // 2, w))
    except (OSError, ValueError):
        raise Gone("no shared pictures")
    last, seen = since, time.monotonic()
    while True:
        T = np.array(head[2:])
        new = [i for i in range(SLOTS) if T[i] > last]
        if not new:
            if time.monotonic() - seen > wait:
                raise Gone(f"no shared picture for {wait} s")
            time.sleep(0.02)
            continue
        i, seen = min(new, key=lambda i: T[i]), time.monotonic()
        last = float(T[i])

        def get(i=i, t=last):
            y = np.array(data[i])
            return av.VideoFrame.from_ndarray(y, format=FORMATS[k]).to_ndarray(format="bgr24") if head[2 + i] == t else None
        yield last, get
