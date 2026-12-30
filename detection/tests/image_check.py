"""The finished image as another house starts it: start.py with a broker and a camera that only exists here; the person who walks through its picture has to arrive as a sensor,
a visit and a picture. Runs inside the image, nothing real is touched (RUN = docker or podman):
  RUN run --rm --network none -v REPO:/repo:ro IMAGE python3 /repo/detection/tests/image_check.py [SECONDS]"""
import asyncio, collections, json, multiprocessing, os, subprocess, sys, time
import av, cv2, numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, next(p for p in (f"{HERE}/../../ha-tests/probe", f"{HERE}/probe") if os.path.isdir(p)))
from broker import Broker

SECONDS = float(sys.argv[1]) if len(sys.argv) > 1 else 90
DATA, got, bad = "/tmp/data", collections.defaultdict(list), []


def camera():
    """A 4:3 camera with 10 pictures a second: somebody (from the picture of the self-test) walks through every 25 s."""
    pic = cv2.imread("/models/selftest-normal.jpg")[283:642, 434:574]
    pic = cv2.resize(pic, None, fx=.7, fy=.7, interpolation=cv2.INTER_AREA)
    h, w = pic.shape[:2]
    rng = np.random.default_rng(3)
    back = cv2.resize(rng.integers(90, 150, (12, 16, 3), np.uint8), (640, 480), interpolation=cv2.INTER_CUBIC)
    out = av.open("udp://127.0.0.1:5000?pkt_size=1316", "w", format="mpegts")
    v = out.add_stream("libx264", rate=10, options={"preset": "ultrafast", "tune": "zerolatency", "g": "10"})
    v.width, v.height, v.pix_fmt = 640, 480, "yuv420p"
    t0 = time.monotonic()
    for i in range(10 ** 9):
        g, x = back.copy(), 20 + (i % 250 - 150) * 6
        if 0 <= x <= 640 - w:
            g[200:200 + h, x:x + w] = pic
        for q in v.encode(av.VideoFrame.from_ndarray(g, format="bgr24")):
            out.mux(q)
        time.sleep(max(0, i / 10 - time.monotonic() + t0))


def check(name, ok, more=""):
    print("ok  " if ok else "FAIL", name, more, flush=True)
    ok or bad.append(name)


async def main():
    os.makedirs(f"{DATA}/house")
    json.dump({"cameras": {"door": {"host": "127.0.0.1", "small": [640, 480], "big": [2560, 1920]}}}, open(f"{DATA}/house/house.json", "w"))
    b, t0 = Broker(), time.time()
    b.heard.append(lambda topic, x: got[topic].append((round(time.time() - t0, 1), x)))
    await b.start()
    multiprocessing.get_context("spawn").Process(target=camera, daemon=True).start()
    p = subprocess.Popen([sys.executable, "-u", "/app/start.py"], env={**os.environ, "DATA": DATA, "MQTT_HOST": "127.0.0.1", "REOLINK_USER": "u", "REOLINK_PASSWORD": "p", "FEED_URL": "udp://127.0.0.1:5000"})
    on = lambda: [t for t, x in got["cctv-trigger/door/person"] if x == b"ON"]
    while time.time() - t0 < SECONDS and p.poll() is None and not (on() and got["cctv-trigger/door/visit"]):
        await asyncio.sleep(.5)
    check("still running", p.poll() is None)
    check("the detection says it is there", any(x == b"online" for _, x in got["cctv-trigger/status"]), [x for _, x in got["cctv-trigger/status"]][:3])
    check("the camera is watched", bool(got["cctv-trigger/door/watching"]), f"{len(got['cctv-trigger/door/watching'])} signs of life")
    check("person seen", bool(on()), on()[:3])
    check("visit announced", any(json.loads(x).get("kind") == "person" for _, x in got["cctv-trigger/event"]), got["cctv-trigger/event"][:1])
    check("picture of the visit", any(x[:2] == b"\xff\xd8" for _, x in got["cctv-trigger/door/visit"]), [len(x) for _, x in got["cctv-trigger/door/visit"]][:3])
    t = time.time()
    p.terminate()
    code = await asyncio.to_thread(p.wait, 30)
    check("stops well", code == 0 and time.time() - t < 15, f"{time.time() - t:.1f} s, code {code}")
    print("topics:", {k: len(v) for k, v in got.items()}, flush=True)
    import catcheck
    s = catcheck.CatCheck().look(np.full((360, 640, 3), 90, np.uint8), [.3, .2, .6, .9])
    check("cat check works, and knows no persons of any house", s[0] != 0 and s[1] == 1.0, s)
    print("ALL OK" if not bad else f"{len(bad)} FAILED")
    sys.exit(bool(bad))


if __name__ == "__main__":
    sys.path.insert(0, "/app")
    os.environ.setdefault("CAT_DIR", "/models/cat")
    asyncio.run(main())
