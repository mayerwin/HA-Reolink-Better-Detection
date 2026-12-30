"""The painted areas (panel, Settings): kept here with their history, one file per camera in /config/cctv_areas (part of Home Assistant's own backup), and sent to
the detection as a message the broker keeps. The detection answers with the area it really uses. trigger/areas.py is the other side."""
from __future__ import annotations

import json
import logging
import os
import time

_LOGGER = logging.getLogger(__name__)
KEEP = 60  # versions per camera
LEAST = 0.02  # of the picture: less than this is a mistake, the camera would watch nothing


class Areas:
    def __init__(self, folder):
        self.folder = folder
        self.used: dict[str, dict] = {}  # camera -> {"cols", "rows", "grid"} the detection uses now
        self.kept: dict[str, dict] = {}  # camera -> {"cols", "rows", "versions": [{"t", "by", "grid"}]}, newest last

    def load(self):
        os.makedirs(self.folder, exist_ok=True)
        for f in os.listdir(self.folder):
            if f.endswith(".json"):
                try:
                    with open(f"{self.folder}/{f}", encoding="utf-8") as h:
                        k = json.load(h)
                    if k["versions"][-1]["grid"] and k["cols"] and k["rows"]:
                        self.kept[f[:-5]] = k
                except (OSError, ValueError, KeyError, IndexError) as x:
                    _LOGGER.error("painted area %s is not readable (%s): the detection keeps the one it has", f, type(x).__name__)

    def now(self, cam):
        """What was saved last, as a message for the detection."""
        k = self.kept.get(cam)
        return k and {"cols": k["cols"], "rows": k["rows"], "grid": k["versions"][-1]["grid"]}

    def bad(self, cam, grid):
        """Why this cannot be an area of the camera, or None."""
        u = self.used.get(cam)
        if u is None:
            return "The detection has not told which area it uses. Try again in a minute."
        if not isinstance(grid, str) or len(grid) != u["cols"] * u["rows"] or set(grid) - {"0", "1"}:
            return "This does not fit the camera's picture."
        if grid.count("1") < LEAST * len(grid):
            return "Almost everything is ignored: this camera would watch nothing."
        return None

    def add(self, cam, grid, by):
        u = self.used[cam]
        k = self.kept.get(cam) or {"cols": u["cols"], "rows": u["rows"], "versions": [{"t": None, "by": None, "grid": u["grid"]}]}  # first what was there before
        if k["versions"][-1]["grid"] != grid:
            k = {**k, "versions": [*k["versions"], {"t": round(time.time()), "by": by, "grid": grid}][-KEEP:]}
        path = f"{self.folder}/{cam}.json"
        with open(f"{path}.new", "w", encoding="utf-8") as f:
            json.dump(k, f)
        os.replace(f"{path}.new", path)
        self.kept[cam] = k
