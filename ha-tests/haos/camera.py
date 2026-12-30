"""A Reolink camera that does not exist, for install_check.py: camera.py api   answers the questions of setup.py on https port 443;   camera.py film OUT.mp4   makes 50 s of film
(runs inside the detection's image, which has the picture of the person): nobody, then somebody walks through."""
import http.server, json, ssl, subprocess, sys, time

ANSWERS = {
    "Login": {"Token": {"name": "test", "leaseTime": 3600}}, "Logout": {}, "GetDevInfo": {"DevInfo": {"channelNum": 1, "model": "Test"}}, "GetDevName": {"DevName": {"name": "Door"}},
    "GetEnc": {"Enc": {"mainStream": {"size": "2560*1920"}, "subStream": {"size": "640*480"}}},
    "GetMdAlarm": {"MdAlarm": {"scope": {"cols": 80, "rows": 60, "table": "1" * 4800}}},
}


class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        q = json.loads(self.rfile.read(int(self.headers["Content-Length"])))[0]["cmd"]
        a = {"cmd": q, "code": 0, "value": ANSWERS[q]} if q in ANSWERS else {"cmd": q, "code": 1, "error": {"detail": "not support", "rspCode": -9}}
        b = json.dumps([a]).encode()
        print(q, flush=True)
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def log_message(self, *a):
        pass


def api():
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=camera", "-keyout", "cam.key", "-out", "cam.crt"], check=True, capture_output=True)
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain("cam.crt", "cam.key")
    for i in range(20):  # the virtual machine reaches 127.0.0.1 of this machine as 10.0.2.2
        try:
            s = http.server.ThreadingHTTPServer(("127.0.0.1", 443), H)
            break
        except OSError as x:
            print(x, subprocess.run("ss -Htanp 'sport = :443'", shell=True, capture_output=True, text=True).stdout, flush=True)
            time.sleep(3)
    s.socket = c.wrap_socket(s.socket, server_side=True)
    s.serve_forever()


def film(to):
    import av, cv2, numpy as np
    pic = cv2.resize(cv2.imread("/models/selftest-normal.jpg")[283:642, 434:574], None, fx=.7, fy=.7, interpolation=cv2.INTER_AREA)
    h, w = pic.shape[:2]
    back = cv2.resize(np.random.default_rng(3).integers(90, 150, (12, 16, 3), np.uint8), (640, 480), interpolation=cv2.INTER_CUBIC)
    out = av.open(to, "w"); v = out.add_stream("libx264", rate=10, options={"preset": "veryfast", "g": "10", "bf": "0"}); v.width, v.height, v.pix_fmt = 640, 480, "yuv420p"
    for i in range(500):
        g, x = back.copy(), 20 + (i % 250 - 150) * 6
        if 0 <= x <= 640 - w:
            g[200:200 + h, x:x + w] = pic
        out.mux(v.encode(av.VideoFrame.from_ndarray(g, format="bgr24")))
    out.mux(v.encode()); out.close()


if __name__ == "__main__":
    api() if sys.argv[1] == "api" else film(sys.argv[2])
