"""Makes the detection's model files from the official downloads: build_models.py DOWNLOADS OUT. Called while the image is
built; nothing here comes from any camera. DOWNLOADS holds yolo26m.pt, dinov2-small/ (config.json, model.safetensors),
mobilenet_v3_small.pth and buffalo_l.zip. With --shared (for other houses) the face models are left out, and the two pictures of the self-test are made. The one part that learned from cameras (cat/head.npz: only averages and weights) is in learned/ next to this file."""
import os, shutil, sys, zipfile
from ultralytics import YOLO

D, O = (os.path.abspath(p) for p in sys.argv[1:3])
os.makedirs(O + "/cat", exist_ok=True)
for h, w in ((384, 672), (384, 1024), (640, 640), (768, 1376), (768, 2048)):
    shutil.move(YOLO(D + "/yolo26m.pt").export(format="onnx", imgsz=(h, w), dynamic=False, simplify=True), f"{O}/yolo26m_{h}x{w}.onnx")

SHARED = "--shared" in sys.argv
if SHARED:
    import cv2, numpy as np
    from ultralytics.utils import ASSETS
    pic = cv2.imread(str(ASSETS / "bus.jpg"))  # people in front of a bus, part of the ultralytics package
    for name, w in (("normal", 1376), ("wide", 2048)):
        g = np.full((768, w, 3), 114, np.uint8)
        p = cv2.resize(pic, (round(pic.shape[1] * 768 / pic.shape[0]), 768), interpolation=cv2.INTER_AREA)
        x = (w - p.shape[1]) // 2
        g[:, x:x + p.shape[1]] = p
        o = YOLO(f"{O}/yolo26m_768x{w}.onnx", task="detect")(g, imgsz=(768, w), verbose=False)[0].boxes
        best = max((float(s) for c, s in zip(o.cls, o.conf) if int(c) == 0), default=0)
        assert best > 0.7, f"nobody found in the self-test picture: {best}"
        cv2.imwrite(f"{O}/selftest-{name}.jpg", g, [cv2.IMWRITE_JPEG_QUALITY, 92])

import torch, torchvision
from transformers import AutoModel


class Vector(torch.nn.Module):
    def __init__(self, net, dino):
        super().__init__()
        self.net, self.dino = net, dino

    def forward(self, x):
        return self.net(x).pooler_output if self.dino else self.net.avgpool(self.net.features(x)).flatten(1)


m = torchvision.models.mobilenet_v3_small()
m.load_state_dict(torch.load(D + "/mobilenet_v3_small.pth", weights_only=True))
for name, net, dino in (("dinov2s", AutoModel.from_pretrained(D + "/dinov2-small", attn_implementation="eager"), True), ("mobilenet_v3_small", m, False)):
    torch.onnx.export(Vector(net.eval(), dino).eval(), torch.randn(1, 3, 224, 224), f"{O}/cat/{name}.onnx", input_names=["x"], output_names=["f"], opset_version=17, dynamo=False)

z = zipfile.ZipFile(D + "/buffalo_l.zip") if os.path.exists(D + "/buffalo_l.zip") else None
for f in ("det_10g.onnx", "w600k_r50.onnx") if z else ():
    n = next(x for x in z.namelist() if x.endswith(f))
    open(f"{O}/{f}", "wb").write(z.read(n))
print("ALL MODELS MADE")
