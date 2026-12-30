"""Gets the model files from their makers while the image is built:  fetch.py HERE TO. A file that is in HERE already is taken from there. Wrong checksum: the build stops."""
import hashlib, os, shutil, sys, urllib.request

DINO = "https://huggingface.co/facebook/dinov2-small/resolve/ed25f3a31f01632728cabb09d1542f84ab7b0056"
FILES = {
    "yolo26m.pt": ("401cea9ab23ad19246ff7744859816bc599f350e93c9dd30367b6f0a0745d0b7", "https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo26m.pt"),
    "mobilenet_v3_small.pth": ("047dcff4addef86ea5bc2eff13c9614dc11f47ab1160d0a71a25e7db994f4e1f", "https://download.pytorch.org/models/mobilenet_v3_small-047dcff4.pth"),
    "dinov2-small/model.safetensors": ("ae1e99fcefd534ed978cdeb8326f08030c96e28b7a81ffcbc98a857c84d14be1", DINO + "/model.safetensors"),
    "dinov2-small/config.json": ("1809f83e3bdb1609a501a610ad4a742f4fd8ae44d72ca4aa0df52d1f2ac8628d", DINO + "/config.json"),
}
here, to = sys.argv[1:3]
for name, (want, url) in FILES.items():
    p = f"{to}/{name}"
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if os.path.exists(f"{here}/{name}"):
        shutil.copy(f"{here}/{name}", p)
        said = "was here"
    else:
        urllib.request.urlretrieve(url, p)
        said = "downloaded"
    with open(p, "rb") as f:
        got = hashlib.file_digest(f, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else hashlib.sha256(f.read()).hexdigest()
    if got != want:
        raise SystemExit(f"{name}: checksum {got}, wanted {want}")
    print(name, said, flush=True)
