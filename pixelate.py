# pixelate.py
# Usage:
#   python pixelate.py input.jpg output.png --scale 10
#   python pixelate.py input.jpg output.png --target 64 --output-scale 8

from __future__ import annotations

import argparse
from pathlib import Path
import io

from PIL import Image, ImageOps


def load_image(path: str | Path | bytes | io.BytesIO) -> Image.Image:
    """Load an image from a path, bytes, or file-like object."""
    if isinstance(path, (bytes, bytearray)):
        img = Image.open(io.BytesIO(path))
    else:
        img = Image.open(path)
    img = ImageOps.exif_transpose(img)
    return img.convert("RGBA")


def crop_center_square(img: Image.Image) -> Image.Image:
    w, h = img.size
    side = min(w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    return img.crop((left, top, left + side, top + side))


def pixelate_manual(img: Image.Image, scale: int) -> Image.Image:
    """Original/manual mode: pixel block size based on input dimensions."""
    if scale < 1:
        raise ValueError("scale must be >= 1")

    img = img.convert("RGBA")
    w, h = img.size
    out_w = max(1, w // scale)
    out_h = max(1, h // scale)

    small = img.resize((out_w, out_h), resample=Image.Resampling.LANCZOS)
    return small.resize((out_w * scale, out_h * scale), resample=Image.Resampling.NEAREST)


def pixelate_auto(
    img: Image.Image,
    target: int = 64,
    output_scale: int = 8,
    crop_square: bool = True,
) -> Image.Image:
    """Auto mode: normalize cover, downscale to target grid, upscale with nearest-neighbor."""
    if target < 1:
        raise ValueError("target must be >= 1")
    if output_scale < 1:
        raise ValueError("output_scale must be >= 1")

    img = img.convert("RGBA")
    if crop_square:
        img = crop_center_square(img)

    small = img.resize((target, target), resample=Image.Resampling.LANCZOS)
    return small.resize((target * output_scale, target * output_scale), resample=Image.Resampling.NEAREST)


def generate_pixel_art(
    img: Image.Image,
    *,
    scale: int | None = None,
    target: int = 64,
    output_scale: int = 8,
    crop_square: bool = True,
) -> Image.Image:
    """Dispatch helper used by CLI/server."""
    if scale is not None:
        return pixelate_manual(img, scale)
    return pixelate_auto(img, target=target, output_scale=output_scale, crop_square=crop_square)


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate pixel-art style album covers.")
    ap.add_argument("input", help="Input image path")
    ap.add_argument("output", help="Output image path (e.g., output.png)")
    ap.add_argument(
        "--scale",
        type=int,
        default=None,
        help="Manual pixel block size (legacy mode). If omitted, auto mode is used.",
    )
    ap.add_argument("--target", type=int, default=64, help="Auto mode grid size (default: 64)")
    ap.add_argument(
        "--output-scale",
        type=int,
        default=8,
        help="Auto mode output multiplier (default: 8, so 64x64 -> 512x512)",
    )
    ap.add_argument(
        "--no-crop",
        action="store_true",
        help="Keep original aspect ratio in auto mode (no center square crop)",
    )
    args = ap.parse_args()

    img = load_image(args.input)
    out = generate_pixel_art(
        img,
        scale=args.scale,
        target=args.target,
        output_scale=args.output_scale,
        crop_square=not args.no_crop,
    )

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    out.save(output_path)


if __name__ == "__main__":
    main()
