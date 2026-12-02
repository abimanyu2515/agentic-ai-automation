"""
Deterministic screenshot diff (spec 0013, AC-4). Pure functions, no I/O.

A pixel counts as changed when any RGB channel differs by more than
`pixel_tolerance`. When the sizes differ, both images are padded to the
larger canvas and the padding counts as changed. A page is changed when the
changed share is above `threshold_percent`.

`regions` are the bounding boxes of connected groups of changed 16 px cells,
largest first. `diff_png` is the current image dimmed, with changed pixels red.
"""

from __future__ import annotations

import io
from collections import deque
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

CELL = 16
_RED = np.array([230, 30, 60], dtype=np.uint8)


@dataclass
class VisualDiff:
    changed: bool
    changed_ratio: float
    size_changed: bool
    width: int
    height: int
    regions: list[dict] = field(default_factory=list)
    diff_png: bytes | None = None


def load_rgb(data: bytes) -> np.ndarray:
    with Image.open(io.BytesIO(data)) as image:
        return np.asarray(image.convert("RGB"), dtype=np.uint8)


def image_size(data: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(data)) as image:
        return image.size


def _pad(pixels: np.ndarray, height: int, width: int) -> np.ndarray:
    out = np.zeros((height, width, 3), dtype=np.uint8)
    out[: pixels.shape[0], : pixels.shape[1]] = pixels
    return out


def _regions(mask: np.ndarray, limit: int) -> list[dict]:
    height, width = mask.shape
    rows, cols = -(-height // CELL), -(-width // CELL)
    padded = np.zeros((rows * CELL, cols * CELL), dtype=bool)
    padded[:height, :width] = mask
    cells = padded.reshape(rows, CELL, cols, CELL).any(axis=(1, 3))

    seen = np.zeros_like(cells)
    boxes: list[dict] = []
    for r, c in zip(*np.nonzero(cells)):
        if seen[r, c]:
            continue
        seen[r, c] = True
        queue = deque([(r, c)])
        r0 = r1 = r
        c0 = c1 = c
        while queue:
            y, x = queue.popleft()
            r0, r1, c0, c1 = min(r0, y), max(r1, y), min(c0, x), max(c1, x)
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < rows and 0 <= nx < cols and cells[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    queue.append((ny, nx))
        x, y = int(c0 * CELL), int(r0 * CELL)
        boxes.append({
            "x": x,
            "y": y,
            "width": int(min((c1 + 1) * CELL, width) - x),
            "height": int(min((r1 + 1) * CELL, height) - y),
        })
    boxes.sort(key=lambda b: b["width"] * b["height"], reverse=True)
    return boxes[:limit]


def _diff_image(current: np.ndarray, mask: np.ndarray) -> bytes:
    dimmed = (current.astype(np.uint16) * 3 // 10 + 178).astype(np.uint8)
    dimmed[mask] = _RED
    buffer = io.BytesIO()
    Image.fromarray(dimmed, "RGB").save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def compare(
    baseline: bytes,
    current: bytes,
    *,
    pixel_tolerance: int = 16,
    threshold_percent: float = 0.1,
    max_regions: int = 10,
) -> VisualDiff:
    old = load_rgb(baseline)
    new = load_rgb(current)
    size_changed = old.shape != new.shape
    height = max(old.shape[0], new.shape[0])
    width = max(old.shape[1], new.shape[1])

    if size_changed:
        outside = np.ones((height, width), dtype=bool)
        overlap_h = min(old.shape[0], new.shape[0])
        overlap_w = min(old.shape[1], new.shape[1])
        outside[:overlap_h, :overlap_w] = False
        old, new = _pad(old, height, width), _pad(new, height, width)
    else:
        outside = None

    delta = np.abs(old.astype(np.int16) - new.astype(np.int16)).max(axis=2)
    mask = delta > pixel_tolerance
    if outside is not None:
        mask |= outside

    total = height * width
    ratio = float(mask.sum()) / total if total else 0.0
    changed = ratio * 100.0 > threshold_percent
    if not changed:
        return VisualDiff(False, ratio, size_changed, width, height)
    return VisualDiff(
        True, ratio, size_changed, width, height,
        regions=_regions(mask, max_regions),
        diff_png=_diff_image(new, mask),
    )


def crop_for_triage(data: bytes, regions: list[dict], *, margin: int = 48, max_width: int = 1024) -> bytes:
    """The union of `regions` plus a margin, downscaled to `max_width`, as PNG (AC-5)."""
    with Image.open(io.BytesIO(data)) as source:
        image = source.convert("RGB")
    if regions:
        left = max(min(r["x"] for r in regions) - margin, 0)
        top = max(min(r["y"] for r in regions) - margin, 0)
        right = min(max(r["x"] + r["width"] for r in regions) + margin, image.width)
        bottom = min(max(r["y"] + r["height"] for r in regions) + margin, image.height)
        if right > left and bottom > top:
            image = image.crop((left, top, right, bottom))
    # Very tall crops are cut, so one screenshot never becomes a huge request.
    if image.height > max_width * 3:
        image = image.crop((0, 0, image.width, max_width * 3))
    if image.width > max_width:
        image = image.resize((max_width, max(1, round(image.height * max_width / image.width))))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()
