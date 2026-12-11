"""Character preset loading for H3 Play Chain.

Preset layout (character only; frame/audio are always wired in directly):

    refs/characters/<preset name>/
        01.png          reference image (up to 2 images are used)
        02.png          optional second angle
        ref.json        optional {"desc": "...", "retention": "..."}

Images are used in filename order. A folder with images but no ref.json
works fine; desc/retention then come from the node inputs.
"""
from __future__ import annotations

import json
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
CHAR_DIR = PACKAGE_DIR / "refs" / "characters"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
NONE = "(none)"


def character_presets() -> list[str]:
    names = []
    if CHAR_DIR.is_dir():
        for d in sorted(CHAR_DIR.iterdir()):
            if d.is_dir() and not d.name.startswith("_"):
                names.append(d.name)
    return [NONE] + names


def load_character_preset(name: str):
    """Return (image_paths, meta_dict). Empty list if preset is (none)/missing."""
    if not name or name == NONE:
        return [], {}
    folder = CHAR_DIR / name
    if not folder.is_dir():
        return [], {}
    images = sorted(p for p in folder.iterdir()
                    if p.is_file() and p.suffix.lower() in IMAGE_EXTS)
    meta = {}
    ref_json = folder / "ref.json"
    if ref_json.is_file():
        try:
            data = json.loads(ref_json.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                meta = data
        except Exception:
            meta = {}
    order = meta.get("image_order")
    if isinstance(order, list) and order:
        by_name = {p.name: p for p in images}
        ordered = [by_name[n] for n in order if n in by_name]
        ordered += [p for p in images if p not in ordered]
        images = ordered
    return images[:2], meta
