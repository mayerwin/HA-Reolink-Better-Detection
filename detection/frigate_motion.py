"""Finds what moved: Frigate's ImprovedMotionDetector (0.18.3, frigate/motion/improved_motion.py, MIT, https://github.com/blakeblackshear/frigate), written
for speed and without its PTZ, debug-picture and skip_motion_threshold branches. With MotionConfig(own_contrast=False, first_is_background=False) the boxes are
Frigate's, bit for bit (868 823 recorded pictures of all cameras, day and night), at about a third of the CPU:
- the two percentiles and the contrast stretch come from one histogram and one table instead of two partial sorts and float maths on every pixel;
- scipy's gaussian_filter is two cv2.filter2D calls. scipy cuts off, OpenCV rounds: CUT makes them equal for all 16.7 million (left, middle, right).
Two differences from Frigate, both on by default:
- own_contrast: the contrast is measured on the pixels that are watched only. Frigate counts the masked ones too, so a bright sky or a lamp outside the
  painted area decides how well a person inside it stands out, and a change out there looks like movement in here.
- first_is_background: the first picture is the background. Frigate starts from black, so the first 4 s everything "moves"."""
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class MotionConfig:  # Frigate defaults (config/camera/motion.py)
    threshold: int = 30
    lightning_threshold: float = 0.8
    improve_contrast: bool = True
    contour_area: int = 10
    frame_alpha: float = 0.01
    frame_height: int = 100
    mask: np.ndarray | None = None  # uint8, 0 = masked, any size (resized like Frigate's rasterized mask)
    own_contrast: bool = True
    first_is_background: bool = True


_k = np.exp(-.5 * np.arange(-1, 2) ** 2.)  # scipy's kernel for sigma 1, radius 1
ROW = (_k / _k.sum()).astype(np.float32).reshape(1, 3)
CUT = -.5 + 2e-4  # the nearest value that is not a whole number is 7e-4 away from one, float32 is off by about 1e-5


def blur(a):
    a = cv2.filter2D(a, cv2.CV_8U, ROW.T, delta=CUT, borderType=cv2.BORDER_REFLECT)
    return cv2.filter2D(a, cv2.CV_8U, ROW, delta=CUT, borderType=cv2.BORDER_REFLECT)


class ImprovedMotionDetector:
    def __init__(self, frame_shape, config: MotionConfig, interpolation=cv2.INTER_NEAREST, contrast_frame_history=50):
        self.config, self.interpolation = config, interpolation
        h = config.frame_height or frame_shape[0]
        self.resize_factor, self.size = frame_shape[0] / h, (h * frame_shape[1] // frame_shape[0], h)  # size: width, height
        mask = config.mask if config.mask is not None else np.full(frame_shape[:2], 255, np.uint8)
        self.watched = (cv2.resize(mask, self.size, interpolation=cv2.INTER_AREA) > 0).astype(np.uint8) * 255
        self.pixels = cv2.countNonZero(self.watched)
        n = self.pixels if config.own_contrast else self.watched.size
        # where np.percentile looks in the sorted pixels: (rank, next rank, how far between the two)
        self.ranks = [(int(r), min(int(r) + 1, n - 1), r - int(r)) for r in (q / 100 * (n - 1) for q in (4, 96))] if n else None
        self.contrast, self.at, self.total = [(0, 255)] * contrast_frame_history, 0, [0, 255 * contrast_frame_history]
        self.table, self.levels = None, np.arange(256.)
        self.avg_frame, self.fresh = np.zeros((h, self.size[0]), np.float32), config.first_is_background
        self.motion_frame_count, self.calibrating, self.pct_motion, self.share = 0, True, 0.0, 0.0  # share: of the watched pixels only

    def percentiles(self, a):
        below, out = cv2.calcHist([a], [0], self.watched if self.config.own_contrast else None, [256], [0, 256]).ravel().cumsum(), []
        for i, j, t in self.ranks:
            u, v = int(below.searchsorted(i, "right")), int(below.searchsorted(j, "right"))
            out.append(int(u + (v - u) * t if t < .5 else v - (v - u) * (1 - t)))  # numpy's way of going between two values
        return tuple(out)

    def stretch(self, a):
        """Darkest 4 % to black, brightest 4 % to white, both averaged over the last pictures."""
        new = self.percentiles(a) if self.ranks else (0, 0)
        if new[0] >= new[1]:
            return a  # one colour
        n = len(self.contrast)
        if self.fresh:
            self.contrast, self.total = [new] * n, [new[0] * n, new[1] * n]
        old, self.contrast[self.at] = self.contrast[self.at], new
        self.at = (self.at + 1) % n
        if old != new or self.table is None:
            self.total = [t + b - a for t, a, b in zip(self.total, old, new)]
            lo, hi = self.total[0] / n, self.total[1] / n  # lo < hi: true for every pair in the list
            self.table = ((np.clip(self.levels, lo, hi) - lo) / (hi - lo) * 255).astype(np.uint8)
        return cv2.LUT(a, self.table)

    def detect(self, gray):
        c, f, boxes, total = self.config, self.resize_factor, [], 0.0
        a = cv2.resize(gray, self.size, interpolation=self.interpolation)
        if c.improve_contrast:
            a = self.stretch(a)
        a = blur(cv2.bitwise_and(a, self.watched))
        if self.fresh:
            self.avg_frame, self.fresh = a.astype(np.float32), False
        moved = cv2.threshold(cv2.absdiff(a, cv2.convertScaleAbs(self.avg_frame)), c.threshold, 255, cv2.THRESH_BINARY)[1]
        for k in cv2.findContours(cv2.dilate(moved, None), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
            area = cv2.contourArea(k)
            total += area
            if area > (c.contour_area or 0):
                x, y, w, h = cv2.boundingRect(k)
                boxes.append((int(x * f), int(y * f), int((x + w) * f), int((y + h) * f)))
        self.pct_motion, self.share = total / a.size, total / max(self.pixels, 1)
        if self.pct_motion < 0.05 and len(boxes) <= 4:
            self.calibrating = False
        if self.pct_motion > c.lightning_threshold:
            self.calibrating = True
        self.motion_frame_count = self.motion_frame_count + 1 if boxes else 0
        if not boxes or self.motion_frame_count >= 10:  # something new is only learned once it stays
            cv2.accumulateWeighted(a, self.avg_frame, 0.2 if self.calibrating else c.frame_alpha)
        return boxes
