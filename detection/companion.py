"""Brings the Home Assistant part along: copies the integration that is in this image to Home Assistant's settings folder, so that there is only one thing to install.

  FROM   the integration in the image (/integration/cctv_detection)
  TO     Home Assistant's settings folder: as an app (add-on) /homeassistant, with Docker the folder in HA_CONFIG. Not there: nothing to do, the integration is copied by hand

Only when something differs, and never half: the new folder is made beside the old one, then their names are swapped. Home Assistant loads it at its next restart, which is
left to the person: as an app it puts a notice there that asks for it. After that Home Assistant finds the detection by itself, over MQTT."""
import hashlib, json, os, shutil, urllib.request

DOMAIN = "cctv_detection"
FROM = os.environ.get("INTEGRATION", f"/integration/{DOMAIN}")


def files(folder):
    """{path: checksum}, without what Python writes there itself."""
    out = {}
    for d, dirs, names in os.walk(folder):
        dirs[:] = [x for x in dirs if x != "__pycache__"]
        for n in names:
            with open(f"{d}/{n}", "rb") as f:
                out[os.path.relpath(f"{d}/{n}", folder)] = hashlib.sha256(f.read()).hexdigest()
    return out


def bring(config, source=FROM):
    """Returns None (nothing to do), "new" or "changed"."""
    if not os.path.isfile(f"{config}/configuration.yaml") or not os.path.isdir(source):
        return None  # not the settings of a Home Assistant
    base = f"{config}/custom_components"
    at, new, old = f"{base}/{DOMAIN}", f"{base}/.{DOMAIN}.new", f"{base}/.{DOMAIN}.old"
    if os.path.islink(at) or os.path.exists(f"{at}/.git"):
        return None  # somebody works on it there
    if not os.path.isdir(at) and os.path.isdir(old):
        os.rename(old, at)  # ended between the two names last time
    if os.path.isdir(at) and files(at) == files(source):
        return None
    os.makedirs(base, exist_ok=True)
    for x in (new, old):
        shutil.rmtree(x, ignore_errors=True)
    shutil.copytree(source, new, ignore=shutil.ignore_patterns("__pycache__"))
    was = os.path.isdir(at)
    if was:
        os.rename(at, old)
    os.rename(new, at)
    shutil.rmtree(old, ignore_errors=True)
    return "changed" if was else "new"


def ask_restart(token, what):
    """A notice in Home Assistant; it is gone after the restart by itself."""
    text = ("The camera detection is installed. **Restart Home Assistant once** (Settings, the three dots at the top right), then add **Camera detection**, "
            "which Home Assistant finds by itself under Settings, Devices & services." if what == "new" else
            "The camera detection has a new version. Restart Home Assistant when it suits you; until then the old page and sensors go on.")
    body = json.dumps({"notification_id": f"{DOMAIN}_restart", "title": "Camera detection", "message": text}).encode()
    r = urllib.request.Request("http://supervisor/core/api/services/persistent_notification/create", body, {"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    urllib.request.urlopen(r, timeout=10).read()


def main(env, log):
    config = env.get("HA_CONFIG") or "/homeassistant"
    try:
        what = bring(config)
        if what:
            log(f"the Home Assistant integration is {'installed' if what == 'new' else 'updated'}: restart Home Assistant once")
            if env.get("SUPERVISOR_TOKEN"):
                ask_restart(env["SUPERVISOR_TOKEN"], what)
    except OSError as x:  # the detection does not depend on it
        log("the Home Assistant integration could not be copied:", type(x).__name__, x)
