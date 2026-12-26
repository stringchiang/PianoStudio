"""Generate a multi-resolution piano key .ico file for PianoStudio.

Usage:
    python make_icon.py <output_ico_path>
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

from PIL import Image, ImageDraw

ICON_SIZES = [(16, 16), (32, 32), (48, 48), (64, 64), (256, 256)]


def render_piano_icon(canvas_size: int = 512) -> Image.Image:
    """Render a high-contrast piano key icon on a dark-slate rounded square."""
    img = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = int(canvas_size * 0.04)
    radius = int(canvas_size * 0.18)
    border_w = max(2, int(canvas_size * 0.025))

    # Dark-slate outer badge matching the PianoStudio splash screen (#1E293B).
    draw.rounded_rectangle(
        [pad, pad, canvas_size - pad, canvas_size - pad],
        radius=radius,
        fill=(30, 41, 59, 255),
        outline=(71, 85, 105, 255),
        width=border_w,
    )

    # Inner keyboard tray (#0F172A).
    kb_left = int(canvas_size * 0.14)
    kb_top = int(canvas_size * 0.18)
    kb_right = int(canvas_size * 0.86)
    kb_bottom = int(canvas_size * 0.82)
    kb_radius = int(canvas_size * 0.06)
    draw.rounded_rectangle(
        [kb_left, kb_top, kb_right, kb_bottom],
        radius=kb_radius,
        fill=(15, 23, 42, 255),
    )

    # Three crisp white keys so 16x16 and 32x32 stay sharp and legible.
    gap = max(2, int(canvas_size * 0.024))
    inner_pad = max(2, int(canvas_size * 0.024))
    keys_left = kb_left + inner_pad
    keys_right = kb_right - inner_pad
    keys_top = kb_top + inner_pad
    keys_bottom = kb_bottom - inner_pad
    num_white = 3
    total_width = keys_right - keys_left - gap * (num_white - 1)
    white_w = total_width / num_white
    key_radius = max(2, int(canvas_size * 0.035))

    white_centers: list[float] = []
    for idx in range(num_white):
        x0 = keys_left + idx * (white_w + gap)
        x1 = x0 + white_w
        white_centers.append(x1 + gap * 0.5)
        draw.rounded_rectangle(
            [int(round(x0)), keys_top, int(round(x1)), keys_bottom],
            radius=key_radius,
            fill=(248, 250, 252, 255),
        )
        # Subtle bottom shading for depth.
        shade_top = keys_bottom - max(3, int(canvas_size * 0.035))
        draw.rounded_rectangle(
            [int(round(x0)), shade_top, int(round(x1)), keys_bottom],
            radius=key_radius,
            fill=(203, 213, 225, 255),
        )

    # Two dark accidental keys positioned on the two gaps between white keys.
    black_w = white_w * 0.58
    black_bottom = keys_top + int((keys_bottom - keys_top) * 0.60)
    black_radius = max(2, int(canvas_size * 0.025))
    for boundary_x in white_centers[:-1]:
        bx0 = int(round(boundary_x - black_w * 0.5))
        bx1 = int(round(boundary_x + black_w * 0.5))
        draw.rounded_rectangle(
            [bx0, keys_top - 1, bx1, black_bottom],
            radius=black_radius,
            fill=(15, 23, 42, 255),
            outline=(51, 65, 85, 255),
            width=max(1, int(canvas_size * 0.01)),
        )

    return img.resize((256, 256), Image.Resampling.LANCZOS)


def generate_icon(output_path: Path) -> Path:
    """Generate a multi-resolution .ico file at output_path."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    icon_256 = render_piano_icon(canvas_size=512)
    icon_256.save(output_path, format="ICO", sizes=ICON_SIZES)
    return output_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate PianoStudio .ico icon")
    parser.add_argument("output", help="Destination .ico file path")
    args = parser.parse_args(argv)
    out = generate_icon(Path(args.output))
    print(f"Generated {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
