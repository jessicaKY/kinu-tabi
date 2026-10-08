from pathlib import Path

import numpy as np
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"


def smooth_profile(values: np.ndarray, radius: int = 26) -> np.ndarray:
    kernel = np.ones(radius * 2 + 1, dtype=np.float32)
    kernel /= kernel.sum()
    padded = np.pad(values, (radius, radius), mode="edge")
    return np.convolve(padded, kernel, mode="valid")


def raise_left_top(alpha: np.ndarray) -> np.ndarray:
    height, width = alpha.shape
    threshold = 24
    top = np.full(width, height * 0.22, dtype=np.float32)

    for x in range(width):
        ys = np.flatnonzero(alpha[:, x] > threshold)
        if ys.size:
            top[x] = ys[0]

    top = smooth_profile(top)
    t = np.linspace(0.0, 1.0, width, dtype=np.float32)

    # A restrained upward arc. Keep the original dry-brush contour visible
    # after object-fit cropping, then lift the right half toward the guide.
    if width >= 1500:
        u = np.clip((t - 0.45) / 0.55, 0.0, 1.0)
        guide = 155.0 - 20.0 * (u * u * (3.0 - 2.0 * u))
        target = np.where(t < 0.45, top - 8.0, np.minimum(top - 8.0, guide))
    else:
        target = top - (8.0 + 20.0 * t)
    shift = np.maximum(top - target, 8.0)

    result = alpha.astype(np.float32).copy()
    source = alpha.astype(np.float32)
    y_axis = np.arange(height, dtype=np.float32)

    for x in range(width):
        fade = np.clip((y_axis - target[x]) / 235.0, 0.0, 1.0)
        fade = fade * fade * (3.0 - 2.0 * fade)
        sample_y = y_axis + shift[x] * (1.0 - fade)
        result[:, x] = np.interp(sample_y, y_axis, source[:, x])

    return np.clip(result, 0, 255).astype(np.uint8)


def align_inner_edge(alpha: np.ndarray, side: str, intercept: float, slope: float) -> np.ndarray:
    height, width = alpha.shape
    result = alpha.astype(np.float32).copy()

    # Small deterministic variation keeps a dry-brush edge without changing
    # the shared overall slope of the two sides.
    y = np.arange(height, dtype=np.float32)
    texture = 1.15 * np.sin(y * 0.083) + 0.65 * np.sin(y * 0.217 + 0.8)
    edge = intercept + slope * y + texture
    feather = 4.5

    for row in range(height):
        e = edge[row]
        if side == "left-photo":
            inside_x = int(np.clip(e - 70, 0, width - 1))
            envelope = float(np.max(result[row, max(0, inside_x - 8): inside_x + 9]))
            start = min(width, max(0, int(e - 34)))
            end = min(width, max(0, int(e + 12)))
            if end <= start:
                continue
            xs = np.arange(start, end, dtype=np.float32)
            line = np.clip((e - xs) / feather + 0.5, 0.0, 1.0) * envelope
            result[row, start:end] = line
            if end < width:
                result[row, end:] = 0
        else:
            inside_x = int(np.clip(e + 70, 0, width - 1))
            envelope = float(np.max(result[row, inside_x: min(width, inside_x + 17)]))
            start = min(width, max(0, int(e - 12)))
            end = min(width, max(0, int(e + 34)))
            if end <= start:
                continue
            xs = np.arange(start, end, dtype=np.float32)
            line = np.clip((xs - e) / feather + 0.5, 0.0, 1.0) * envelope
            result[row, start:end] = line
            if start > 0:
                result[row, :start] = 0

    return np.clip(result, 0, 255).astype(np.uint8)


def build(source_name: str, output_name: str, side: str, intercept: float, slope: float, raise_top: bool) -> None:
    image = Image.open(ASSETS / source_name).convert("RGBA")
    rgba = np.array(image)
    alpha = rgba[:, :, 3]

    if raise_top:
        alpha = raise_left_top(alpha)
    alpha = align_inner_edge(alpha, side, intercept, slope)

    rgba[:, :, 3] = alpha
    Image.fromarray(rgba, "RGBA").save(ASSETS / output_name, optimize=True)


build(
    "kimono-couple-brush-v7-desktop.png",
    "kimono-couple-brush-v8-desktop.png",
    "left-photo",
    intercept=1641.0,
    slope=-0.30,
    raise_top=True,
)
build(
    "kimono-portrait-brush-v7-desktop.png",
    "kimono-portrait-brush-v8-desktop.png",
    "right-photo",
    intercept=269.0,
    slope=-0.30,
    raise_top=False,
)
build(
    "kimono-couple-brush-v7-mobile.png",
    "kimono-couple-brush-v8-mobile.png",
    "left-photo",
    intercept=1195.0,
    slope=-0.30,
    raise_top=True,
)
build(
    "kimono-portrait-brush-v7-mobile.png",
    "kimono-portrait-brush-v8-mobile.png",
    "right-photo",
    intercept=255.0,
    slope=-0.30,
    raise_top=False,
)
