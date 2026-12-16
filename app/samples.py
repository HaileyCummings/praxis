"""Procedurally generated test plates. They are SYNTHETIC IMAGES (discs on a table), not food
photographs; they exist so the image-analysis pipeline runs on real pixels in a public demo
without anyone uploading content. Each is deterministic."""
import cv2
import numpy as np

SAMPLES = {
    "even_golden": "Evenly golden disc",
    "pale": "Pale, under-browned disc",
    "patchy": "Patchy disc with pale and dark regions",
    "burnt": "Over-dark disc",
    "dark_photo": "Underexposed image",
    "blurred": "Out-of-focus image",
}


def _plate(base_bgr, patchy=False, seed=7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    img = np.full((360, 480, 3), (200, 205, 210), np.uint8)
    cv2.circle(img, (240, 180), 150, (235, 235, 235), -1)
    layer = np.zeros((360, 480, 3), np.uint8)
    layer[:] = base_bgr
    noise = rng.normal(0, 6, layer.shape)
    layer = np.clip(layer + noise, 0, 255).astype(np.uint8)
    if patchy:
        for _ in range(6):
            cx, cy = int(rng.integers(150, 330)), int(rng.integers(100, 260))
            col = (170, 190, 210) if rng.random() < .5 else (20, 30, 45)
            cv2.circle(layer, (cx, cy), int(rng.integers(25, 50)), col, -1)
    mask = np.zeros((360, 480), np.uint8)
    cv2.ellipse(mask, (240, 180), (105, 70), 15, 0, 360, 255, -1)
    img[mask > 0] = layer[mask > 0]
    return img


def make(name: str) -> bytes:
    if name not in SAMPLES:
        raise KeyError(name)
    golden = (60, 140, 200)  # BGR: golden brown
    img = {
        "even_golden": lambda: _plate(golden),
        "pale": lambda: _plate((175, 195, 215)),
        "patchy": lambda: _plate(golden, patchy=True),
        "burnt": lambda: _plate((15, 25, 38)),
        "dark_photo": lambda: (_plate(golden) * 0.08).astype(np.uint8),
        "blurred": lambda: cv2.GaussianBlur(_plate(golden), (0, 0), 14),
    }[name]()
    ok, buf = cv2.imencode(".png", img)
    return buf.tobytes()


# ---- real, licensed photographs (Pexels License; see static/media/food/register.json and docs/MEDIA_REGISTER.csv)
import json
from pathlib import Path

_FOOD = Path(__file__).resolve().parent.parent / "static" / "media" / "food"


def _register() -> dict:
    p = _FOOD / "register.json"
    return json.loads(p.read_text()) if p.exists() else {"photos": []}


PHOTO_KEYS = ("plated_main", "sushi_platter", "pancakes", "dry_pasta", "dark_toast", "leftovers")


def photo_file(key: str) -> Path:
    for ph in _register()["photos"]:
        if ph["key"] == key:
            return _FOOD / f"{ph['id']}.jpg"
    raise KeyError(key)


def photo_bytes(key: str) -> bytes:
    return photo_file(key).read_bytes()
