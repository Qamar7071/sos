"""Rule-based detector for the international "Signal for Help" hand sign.

The sign has three steps (as shown on the dashboard):
    1. Show the palm to the camera (open hand)
    2. Tuck the thumb into the palm (4 fingers still up)
    3. Fold the fingers down, trapping the thumb (fist)

We look at the 21 MediaPipe hand landmarks of each frame, classify the hand
pose as OPEN / TUCK / FIST / OTHER and watch for TUCK -> FIST happening within
a short time window. Geometry uses distances only, so it works for the left or
right hand and for a mirrored webcam image.
"""
from __future__ import annotations

import math
import time
from collections import deque

WRIST = 0
THUMB_TIP, THUMB_IP = 4, 3
FINGERS = [  # (mcp, pip, tip)
    (5, 6, 8),     # index
    (9, 10, 12),   # middle
    (13, 14, 16),  # ring
    (17, 18, 20),  # pinky
]

OPEN, TUCK, FIST, OTHER, NONE = "open_palm", "thumb_tucked", "fist", "other", "no_hand"


def _d(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def classify_hand(points):
    """points: list of 21 (x, y) tuples. Returns one of OPEN/TUCK/FIST/OTHER."""
    if not points or len(points) < 21:
        return NONE
    palm = _d(points[WRIST], points[9]) or 1e-6
    extended = folded = 0
    for mcp, pip, tip in FINGERS:
        tip_dist = _d(points[WRIST], points[tip])
        if tip_dist > _d(points[WRIST], points[pip]) * 1.12 and tip_dist > palm * 1.3:
            extended += 1
        elif tip_dist < _d(points[WRIST], points[pip]) * 1.02:
            folded += 1

    # Thumb tip distance from the pinky knuckle: large when thumb sticks out,
    # small when it is tucked across the palm.
    thumb_span = _d(points[THUMB_TIP], points[17]) / palm
    thumb_to_index = _d(points[THUMB_TIP], points[5]) / palm

    if extended >= 4:
        if thumb_span < 0.75:
            return TUCK
        if thumb_span > 0.95 and thumb_to_index > 0.45:
            return OPEN
        return OTHER
    if folded >= 3 and thumb_span < 0.95:
        return FIST
    return OTHER


class HelpSignalDetector:
    """Tracks hand poses over time and fires when TUCK is followed by FIST."""

    def __init__(self, window_s: float = 3.0, min_frames: int = 3):
        self.window_s = window_s
        self.min_frames = min_frames
        self.history: deque[tuple[float, str]] = deque(maxlen=120)
        self.stage = 0           # 0 = waiting, 1 = palm seen, 2 = thumb tucked, 3 = fist
        self.last_pose = NONE
        self.fired_at = -1e9

    def reset(self):
        self.history.clear()
        self.stage = 0

    def _stable(self, pose, since):
        n = sum(1 for t, p in self.history if p == pose and t >= since)
        return n >= self.min_frames

    def update(self, points, now: float | None = None) -> bool:
        """Feed one frame. Returns True exactly once when the full sign is completed."""
        now = time.time() if now is None else now
        pose = classify_hand(points)
        self.last_pose = pose
        self.history.append((now, pose))
        since = now - self.window_s

        tuck_times = [t for t, p in self.history if p == TUCK and t >= since]
        if self._stable(OPEN, since):
            self.stage = max(self.stage, 1)
        if len(tuck_times) >= self.min_frames:
            self.stage = max(self.stage, 2)
            first_tuck = tuck_times[0]
            fist_after = [t for t, p in self.history if p == FIST and t > first_tuck]
            if len(fist_after) >= self.min_frames:
                self.stage = 3
                self.fired_at = now
                self.history.clear()
                return True
        elif now - self.fired_at < 2.0:
            self.stage = 3  # keep "completed" visible on the dashboard briefly
        elif not any(p in (OPEN, TUCK) for t, p in self.history if t >= since):
            self.stage = 0
        return False
