"""What the panel in Home Assistant (ha/custom_components/cctv_detection) may ask the detection program, over a connection of its own so that nothing here can
hold up an alarm message:
  cctv-trigger/view  {"cams": [...], "s": 8, "fps": 5}   show these cameras for s seconds. Answer: cctv-trigger/<camera>/live = 4 bytes length, JSON, JPEG
  cctv-trigger/again 0                                   the mode changed: announce who is already there once more (Camera.again)
  cctv-trigger/<camera>/area {...}                       a new painted area (areas.py); used from the next picture on, answered with .../area/in-use
  cctv-trigger/test  {}                                  a test visit on the first camera with the picture as it is now: only the phone message, never an alarm
The pictures are the ones the detector has anyway; without a viewer this costs nothing. A slow link drops pictures, it never queues them."""
import json, os, struct, threading, time
import cv2
import areas, house

BASE = "cctv-trigger"


class View:
    def __init__(self, cams, event, snaps, painted, log):
        self.cams, self.event, self.snaps, self.painted, self.log = cams, event, snaps, painted, log
        self.want, self.slot, self.sent, self.go = {}, {}, {}, threading.Event()
        if not os.environ.get("MQTT_HOST"):
            return
        import paho.mqtt.client as mqtt
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{BASE}-view")
        self.c.on_connect = self.connected
        self.c.on_message = self.message
        house.broker(self.c, 30)
        self.c.loop_start()
        threading.Thread(target=self.run, daemon=True, name="view").start()

    def connected(self, c, *a):
        for cam in self.cams:
            self.in_use(cam)
        c.subscribe([(f"{BASE}/view", 0), (f"{BASE}/test", 0), (f"{BASE}/again", 0), (f"{BASE}/+/area", 1)])

    def in_use(self, cam):
        self.c.publish(f"{BASE}/{cam}/area/in-use", json.dumps(areas.flat(cam)), 1, True)

    def area(self, cam, d):
        if areas.use(cam, d):
            self.cams[cam].repaint = True
            areas.save(self.painted, cam)
            self.log(cam, "new painted area, watched:", f"{d['grid'].count('1') / len(d['grid']):.0%}")
        self.in_use(cam)

    def message(self, c, u, m):
        try:
            if m.topic.endswith("/area"):  # kept by the broker, so also an old one counts
                return self.area(m.topic.split("/")[1], json.loads(m.payload)) if m.payload else None
            if m.retain:
                return
            if m.topic.endswith("/test"):
                return self.test()
            x, now = json.loads(m.payload), time.monotonic()
            if m.topic.endswith("/again"):
                gap = min(60.0, max(0.0, float(x)))
                for cam in self.cams.values():
                    cam.again(gap)
                return self.log("announce again after", gap, "s")
            for cam in x["cams"]:
                if cam in self.cams:
                    self.want[cam] = (now + min(20, float(x.get("s", 8))), 1 / min(5, max(0.2, float(x.get("fps", 5)))))
        except Exception as e:
            self.log("panel request failed:", type(e).__name__, str(e)[:80])

    def test(self):
        cam = next(iter(self.cams))
        k, img = self.cams[cam].last
        name = f"{cam}-{int(time.time())}-test"
        cv2.imwrite(f"{self.snaps}/{name}.raw.jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 92])
        self.event({"id": name, "cam": cam, "kind": "person", "t": round(time.time(), 2), "score": 1, "boxes": [], "sent": round(time.time(), 2), "test": True})
        self.log("test message sent")

    def picture(self, cam, t, img):
        """From the camera's reader, for every picture. Only notes it."""
        w = self.want.get(cam)
        if w and time.monotonic() < w[0]:
            self.slot[cam] = (t, img)
            self.go.set()

    def run(self):
        last = {}
        while True:
            self.go.wait()
            self.go.clear()
            for cam in list(self.slot):
                try:
                    t, img = self.slot.pop(cam)
                    if t - last.get(cam, 0) < self.want[cam][1] - 0.05 or not self.c.is_connected() or (cam in self.sent and not self.sent[cam].is_published()):
                        continue
                    last[cam], cm = t, self.cams[cam]
                    k, boxes = cm.seen[-1] if cm.seen else (0, [])
                    awake = t - cm.awake_at <= 5
                    head = json.dumps({"t": round(t, 2), "awake": awake, "looked": k, "fired": cm.rules.last_fire if t - cm.rules.last_fire < 10 else None,
                                       "boxes": [[b[0], round(b[1], 2), *(round(v, 4) for v in b[2:])] for b in boxes if b[1] >= 0.25] if t - k < 2.5 else []}).encode()
                    ok, j = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 75])
                    self.sent[cam] = self.c.publish(f"{BASE}/{cam}/live", struct.pack(">I", len(head)) + head + j.tobytes(), 0)
                except Exception as e:
                    self.sent.pop(cam, None)
                    self.log("live picture failed:", cam, type(e).__name__, str(e)[:80])
                    time.sleep(1)
