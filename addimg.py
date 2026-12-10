#!/usr/bin/env python3
"""
addimg.py: puts an image into the site, stripped of metadata and resized.

    python addimg.py ~/Downloads/crtp-badge.png --kind cert --name crtp
    python addimg.py "C:/Users/User/Pictures/dante.png" --kind prolab --name dante

WHY THIS EXISTS
    Two problems, one script.

    1. METADATA. A screenshot or an exported badge can carry EXIF, XMP and
       PNG text chunks: camera model, GPS coordinates, the local file path it
       was exported from, your Windows username. Publishing that on a
       pentester's site is an own goal. This script rebuilds the image from raw
       pixel data, so every metadata chunk is dropped rather than "cleaned".

    2. WEIGHT. A 3 MB badge PNG makes a recruiter on mobile wait. Badges get
       capped at 480px wide, document scans at 1600px, both re-encoded with
       optimisation on.

    The original file is never modified. Output goes to static/assets/img/.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent
# Where each kind of image belongs, and how wide it is allowed to be.
KINDS = {
    "cert":   ROOT / "static" / "assets" / "img" / "certs",
    "prolab": ROOT / "static" / "assets" / "img" / "prolabs",
    "post":   ROOT / "static" / "assets" / "img" / "posts",
    "recent": ROOT / "static" / "assets" / "img" / "recents",
}

# Width caps by shape. A square Credly badge renders at 84px on the page, so
# 480px is already 5x retina overkill. A landscape certificate scan is meant to
# be opened and read, so it keeps real resolution.
BADGE_MAX = 480
WIDE_MAX = 1600
# Photos are never badges, whatever their aspect ratio. A portrait group shot
# is still a photo, so the badge heuristic must not apply to these kinds.
PHOTO_MAX = 1400
PHOTO_KINDS = {"post", "recent"}
# Anything wider than this ratio is treated as a document, not a badge.
# A4 landscape is 1.414, so the threshold has to sit below that.
WIDE_RATIO = 1.2


def strip_and_resize(src: Path, dest: Path, max_width: int) -> tuple[int, int]:
    """
    Rebuilds the image from pixel data only, then resizes if needed.

    Rebuilding is the important part: img.save() can carry metadata forward
    depending on the format and Pillow version, but a brand new Image object
    fed only getdata() has nowhere to hide EXIF, XMP or PNG tEXt chunks.
    """
    with Image.open(src) as img:
        img.load()

        # Keep transparency where it exists (badges are usually RGBA PNGs),
        # otherwise normalise to RGB so odd palettes do not surprise us.
        mode = "RGBA" if img.mode in ("RGBA", "LA", "P") and "A" in img.getbands() else "RGB"
        if img.mode != mode:
            img = img.convert(mode)

        # A brand new canvas has no metadata dict at all, and paste copies
        # only pixels, so EXIF, XMP and PNG text chunks cannot survive.
        clean = Image.new(mode, img.size)
        clean.paste(img)

        if clean.width > max_width:
            ratio = max_width / clean.width
            new_size = (max_width, max(1, round(clean.height * ratio)))
            # LANCZOS is the sharpest downscale filter Pillow ships.
            clean = clean.resize(new_size, Image.Resampling.LANCZOS)

        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.suffix.lower() in (".jpg", ".jpeg"):
            if clean.mode == "RGBA":
                clean = clean.convert("RGB")      # JPEG has no alpha channel
            clean.save(dest, format="JPEG", quality=86, optimize=True,
                       progressive=True)
        elif dest.suffix.lower() == ".webp":
            clean.save(dest, format="WEBP", quality=88, method=6)
        else:
            clean.save(dest, format="PNG", optimize=True)

        return clean.size


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("source", help="path to the image you want to publish")
    p.add_argument("--kind", choices=sorted(KINDS), default="cert")
    p.add_argument("--name", help="output filename without extension "
                                  "(defaults to a slug of the source name)")
    p.add_argument("--format", choices=["auto", "png", "jpg", "webp"], default="auto",
                   help="auto encodes both PNG and WebP and keeps whichever is "
                        "smaller (default)")
    p.add_argument("--max-width", dest="max_width", type=int,
                   help="override the automatic width cap, in pixels")
    args = p.parse_args()

    src = Path(args.source).expanduser()
    if not src.is_file():
        sys.exit(f"not a file: {src}")

    folder = KINDS[args.kind]

    with Image.open(src) as probe:
        ratio = probe.width / probe.height if probe.height else 1.0

    if args.max_width:
        max_width = args.max_width
    elif args.kind in PHOTO_KINDS:
        max_width = PHOTO_MAX          # shape heuristic does not apply to photos
    else:
        max_width = WIDE_MAX if ratio > WIDE_RATIO else BADGE_MAX
    stem = args.name or src.stem.lower().replace(" ", "-")

    # "auto" encodes the image both ways and keeps the smaller file. Re-encoding
    # an already-optimised PNG often makes it BIGGER, and WebP usually wins on
    # flat artwork like certificates and badges while staying lossless-ish.
    formats = ["png", "webp"] if args.format == "auto" else [args.format]

    for fmt in formats:
        candidate = folder / f"{stem}.{fmt}"
        if candidate.exists():
            answer = input(f"{candidate.name} already exists. Overwrite? [y/N] ").strip().lower()
            if answer != "y":
                return 1

    before_kb = src.stat().st_size / 1024
    results = []
    for fmt in formats:
        candidate = folder / f"{stem}.{fmt}"
        size = strip_and_resize(src, candidate, max_width)
        results.append((candidate.stat().st_size, candidate, size))

    results.sort()
    winner_bytes, dest, (width, height) = results[0]
    for _, loser, _ in results[1:]:
        loser.unlink()          # only the smallest survives

    after_kb = winner_bytes / 1024

    print(f"wrote {dest.relative_to(ROOT)}")
    if args.kind in PHOTO_KINDS:
        shape = "photo"
    else:
        shape = "document" if ratio > WIDE_RATIO else "badge"
    verdict = "smaller" if after_kb <= before_kb else "LARGER, source was already tight"
    print(f"  {width}x{height}px ({shape}, capped at {max_width}px), "
          f"{before_kb:.0f} KB -> {after_kb:.0f} KB ({verdict}), metadata stripped")
    print()
    print("put this in the frontmatter:")
    print(f"  image: {dest.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
