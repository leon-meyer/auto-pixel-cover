# pixelate.py
# Usage:
#   python pixelate.py input.jpg output.png --scale 10

import argparse
from PIL import Image

def pixel_art(img: Image.Image, scale: int) -> Image.Image:
    w, h = img.size
    out_w = max(1, w // scale)
    out_h = max(1, h // scale)

    small = img.convert("RGBA").resize((out_w, out_h), resample=Image.Resampling.LANCZOS)
    result = small.resize((out_w * scale, out_h * scale), resample=Image.Resampling.NEAREST)
    return result

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input", help="Input image path")
    ap.add_argument("output", help="Output image path (e.g., output.png)")
    ap.add_argument("--scale", type=int, default=10, help="Pixel block size (default: 10)")
    args = ap.parse_args()

    img = Image.open(args.input)
    out = pixel_art(img, args.scale)
    out.save(args.output)

if __name__ == "__main__":
    main()
