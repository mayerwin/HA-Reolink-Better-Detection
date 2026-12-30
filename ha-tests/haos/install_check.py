"""The whole installation as a new person does it, in a real Home Assistant OS (a virtual machine, made for this and thrown away): a new home, the app repository, the
broker, this app, one restart, "Add" on what Home Assistant found, and then a person in front of a camera has to arrive as a sensor. Needs Linux with /dev/kvm, qemu, aiohttp.

  python install_check.py REPOSITORY IMAGE       REPOSITORY = address of the app repository, IMAGE = the image of the version to test
REGISTRY_USER, REGISTRY_PASSWORD: a login for the image, while it is not public. The camera (an API and a stream) only exists on this machine: camera.py."""
import asyncio, json, os, re, socket, subprocess, sys, time
import aiohttp

REPO, IMAGE = sys.argv[1:3]
HERE = os.path.dirname(os.path.abspath(__file__))
U = "http://127.0.0.1:8123"  # port 80 of the virtual machine: a new Home Assistant OS listens there
HOST = "10.0.2.2"  # this machine, seen from the virtual one
SLUG = "ha_reolink_better_detection"
t0 = time.time()


def say(*a):
    print(f"{time.time() - t0:5.0f} s ", *a, flush=True)


def fail(why):
    say("FAIL", why)
    sys.exit(1)


def console(*commands, wait=20):
    """What the machine itself says: its text console (user root, no password)."""
    with socket.socket(socket.AF_UNIX) as c:
        c.connect("console.sock")
        c.settimeout(1)
        for x in ("", "root", *commands):
            c.sendall(x.encode() + b"\n")
            end, out = time.time() + (wait if x in commands else 6), b""
            while time.time() < end:
                try:
                    out += c.recv(65536)
                except TimeoutError:
                    pass
            if x in commands:
                print(re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", out.decode(errors="replace"))[-5000:], flush=True)


class HA:
    def __init__(self, s):
        self.s, self.token, self.ws, self.n, self.refresh = s, None, None, 0, None

    async def up(self, wait=600):
        end, last, seen = time.time() + wait, None, ""
        while time.time() < end:
            if seen != last:
                last = seen
                say("    ", seen)
            try:
                async with self.s.get(f"{U}/api/onboarding", timeout=aiohttp.ClientTimeout(total=5)) as r:
                    seen = f"{r.status} {r.headers.get('Content-Type')} {(await r.text())[:80]!r}"
                    if r.status in (200, 404) and "json" in r.headers.get("Content-Type", "") + ("json" if r.status == 404 else ""):
                        if r.status == 404 or isinstance(await r.json(), list):
                            return
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as x:
                seen = f"{type(x).__name__} {x}"[:120]
            await asyncio.sleep(5)
        console("docker ps -a", "df -h /mnt/data; free -m; ip -4 addr show; cat /etc/resolv.conf", "docker logs --tail 40 hassio_supervisor", "docker logs --tail 15 homeassistant")
        fail("Home Assistant does not come up")

    async def post(self, path, data=None, form=False):
        kw = {"data": data} if form else {"json": data or {}}
        async with self.s.post(U + path, headers={"Authorization": f"Bearer {self.token}"} if self.token else {}, **kw) as r:
            text = await r.text()
            if r.status >= 400:
                raise RuntimeError(f"{path}: {r.status} {text[:300]}")
            return json.loads(text) if text[:1] in "{[" else text

    async def get(self, path):
        async with self.s.get(U + path, headers={"Authorization": f"Bearer {self.token}"}) as r:
            return await r.json() if r.status == 200 else None

    async def connect(self):
        self.ws = await self.s.ws_connect(f"{U}/api/websocket", max_msg_size=0)
        await self.ws.receive_json()
        await self.ws.send_json({"type": "auth", "access_token": self.token})
        if (await self.ws.receive_json())["type"] != "auth_ok":
            fail("the login was refused")

    async def call(self, type_, **kw):
        self.n += 1
        await self.ws.send_json({"id": self.n, "type": type_, **kw})
        while True:
            m = await self.ws.receive_json()
            if m.get("id") == self.n and m["type"] == "result":
                if not m["success"]:
                    raise RuntimeError(f"{type_} {kw.get('endpoint', '')}: {m['error']}")
                return m["result"]

    async def sup(self, method, endpoint, data=None, timeout=60):
        return await self.call("supervisor/api", endpoint=endpoint, method=method, timeout=timeout, **({"data": data} if data else {}))

    async def until(self, what, f, wait=120, every=3):
        end, last = time.time() + wait, None
        while time.time() < end:
            try:
                if last := await f():
                    say("ok  ", what)
                    return last
            except (RuntimeError, KeyError) as x:
                last = x
            await asyncio.sleep(every)
        fail(f"{what}: {last}")

    async def flows(self, handler):
        return [f for f in await self.call("config_entries/flow/progress") if f["handler"] == handler]


async def logs(h, app):
    async with h.s.get(f"{U}/api/hassio/addons/{app}/logs", headers={"Authorization": f"Bearer {h.token}"}) as r:
        return re.sub(r"\x1b\[[0-9;]*m", "", await r.text())


async def main():
    async with aiohttp.ClientSession() as s:
        h = HA(s)
        await h.up()
        say("ok   Home Assistant is up")
        code = (await h.post("/api/onboarding/users", {"client_id": U + "/", "name": "Test", "username": "test", "password": "only-for-this-test", "language": "en"}))["auth_code"]
        h.token = (await h.post("/auth/token", {"client_id": U + "/", "grant_type": "authorization_code", "code": code}, form=True))["access_token"]
        for step, d in (("core_config", {}), ("analytics", {}), ("integration", {"client_id": U + "/", "redirect_uri": U + "/"})):
            await h.post(f"/api/onboarding/{step}", d)
        await h.connect()
        say("ok   a new home")
        await h.until("the supervisor is ready", lambda: h.sup("get", "/store"), 300)
        if os.environ.get("REGISTRY_PASSWORD"):
            await h.sup("post", "/docker/registries", {"ghcr.io": {"username": os.environ["REGISTRY_USER"], "password": os.environ["REGISTRY_PASSWORD"]}})

        # 1. the broker and this app
        async def install(app):
            try:
                await h.sup("post", f"/store/addons/{app}/install", timeout=900)
            except RuntimeError as x:
                if "already" not in str(x):
                    raise
            return True
        await h.until("the broker is installed", lambda: install("core_mosquitto"), 900, 10)
        await h.sup("post", "/addons/core_mosquitto/start", timeout=120)
        await h.sup("post", "/store/repositories", {"repository": REPO}, 120)
        async def ours():
            return next((a["slug"] for a in (await h.sup("get", "/store"))["addons"] if a["slug"].endswith(SLUG)), None)
        app = await h.until("the app is in the store", ours)
        info = await h.sup("get", f"/store/addons/{app}")
        if f"{info['version_latest']}" != IMAGE.rsplit(":", 1)[1]:
            fail(f"the store offers {info['version_latest']}, the image to test is {IMAGE}")
        await h.until("the app is installed", lambda: install(app), 1200, 10)
        await h.sup("post", f"/addons/{app}/options", {"options": {"cameras": [HOST], "vehicles": [], "faces": [], "reolink_user": "test", "reolink_password": "test", "sirens": False, "device": "CPU"}})
        async def mqtt():
            for f in await h.flows("mqtt"):
                await h.post(f"/api/config/config_entries/flow/{f['flow_id']}", {})
            return any(e["domain"] == "mqtt" for e in await h.call("config_entries/get"))
        await h.until("the broker is set up in Home Assistant", mqtt)
        await h.sup("post", f"/addons/{app}/start", timeout=300)

        # 2. it asks for one restart
        async def notice():
            return next((n for n in await h.call("persistent_notification/get") if n["notification_id"] == "cctv_detection_restart"), None)
        async def tell(f, *a):
            try:
                return await f(*a)
            except SystemExit:
                print((await logs(h, app))[-6000:], flush=True)
                console("grep -m1 'model name' /proc/cpuinfo; grep -m1 flags /proc/cpuinfo", "dmesg | grep -iE 'trap|opcode|segfault|oom' | tail -5", wait=6)
                raise
        n = await tell(h.until, "it asks for the restart", notice, 180)
        say("     \"" + n["message"][:90] + "...\"")
        async def runs():
            return "cameras" in (await logs(h, app)) and (await h.sup("get", f"/addons/{app}/info"))["state"] == "started"
        await tell(h.until, "the app runs", runs, 180)
        try:
            await h.call("call_service", domain="homeassistant", service="restart")
        except (RuntimeError, TypeError):
            pass
        await asyncio.sleep(20)
        await h.up(300)
        await h.connect()
        say("ok   restarted")

        # 3. Home Assistant offers it, one click
        f = await tell(h.until, "Home Assistant found it by itself", lambda: h.flows("cctv_detection"), 240)
        r = await h.post(f"/api/config/config_entries/flow/{f[0]['flow_id']}", {"phones": [], "kinds": ["person", "vehicle"]})
        if r["type"] != "create_entry":
            fail(r)
        say("ok   added")

        # 4. and it works
        async def state(e):
            return await h.get(f"/api/states/{e}")
        async def charge():
            return (await state("sensor.camera_detection_in_charge") or {}).get("state") == "own trigger"
        await tell(h.until, "our detection is in charge", charge, 240)
        async def person():
            x = await state("binary_sensor.camera_detection_door_person")
            return x and x["state"] == "on" and x["attributes"].get("source") == "own trigger"
        await tell(h.until, "a person in front of the camera is seen", person, 120, 1)
        async def panel():
            return next((p for p in (await h.call("get_panels")).values() if p.get("url_path") == "camera-detection"), None)
        await h.until("the page is in the sidebar", panel, 20)
        async def visits():
            return await h.get("/api/cctv_detection/ask/visits")
        v = await tell(h.until, "the visit is in the list", visits, 60)
        async with s.get(f"{U}/api/cctv_detection/ask/picture?visit={v[0]['id']}", headers={"Authorization": f"Bearer {h.token}"}) as p:
            if (await p.read())[:2] != b"\xff\xd8":
                fail("no picture of the visit")
        say("ok   and has its picture")
        await h.sup("post", f"/addons/{app}/restart", timeout=300)
        await asyncio.sleep(30)
        if await notice():
            fail("asks for a restart again although nothing changed")
        say("ok   started again: nothing to do")
        print("INSTALLATION OK", flush=True)


def machine(disk):
    code = next(p for p in ("/usr/share/OVMF/OVMF_CODE_4M.fd", "/usr/share/OVMF/OVMF_CODE.fd") if os.path.exists(p))
    return subprocess.Popen(["qemu-system-x86_64", "-enable-kvm", "-cpu", os.environ.get("CPU_TYPE", "host"), "-smp", "4", "-m", "7168", "-machine", "q35", "-display", "none", "-chardev", "socket,id=c,path=console.sock,server=on,wait=off,logfile=haos.log", "-serial", "chardev:c",
        "-drive", f"if=pflash,format=raw,readonly=on,file={code}", "-drive", f"file={disk},if=virtio,cache=unsafe,discard=unmap",
        "-netdev", "user,id=n,hostfwd=tcp:127.0.0.1:8123-:80", "-device", "virtio-net-pci,netdev=n"])


if __name__ == "__main__":
    vm = machine(os.environ.get("DISK", "haos.qcow2"))
    try:
        asyncio.run(main())
    finally:
        vm.kill()
