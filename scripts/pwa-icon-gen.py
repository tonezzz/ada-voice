#!/usr/bin/env python3
"""Regenerate the Ada PWA icons under pwa/icons/.

The mark is the Ada face lifted verbatim from the #idle-face SVG paths in
pwa/index.html (cyan #17dfff panels, #087ef2 edge, black stage) — the same
branding the PWA shows full-screen, baked into static PNGs so Android Chrome
can offer a real install icon instead of a generic shortcut.

PNGs are rendered with headless Chrome (no extra deps):

    python3 scripts/pwa-icon-gen.py            # rewrite pwa/icons/*.png + *.svg
    google-chrome --headless=new --disable-gpu --hide-scrollbars \
        --window-size=512,512 --screenshot=out.png icon.svg

Icon set (see pwa_server.py manifest routes):
  icon-192.png / icon-512.png          purpose "any"    — face ~86% wide
  icon-maskable-192/512.png            purpose "maskable" — face ~70% wide,
                                      inside the 80% safe zone for circle/
                                      squircle/teardrop masks
  apple-touch-icon.png (180)           iOS A2HS fallback, opaque full-bleed
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "pwa" / "icons"
CHROME = "google-chrome"

# Face paths copied verbatim from pwa/index.html (#idle-face).
LEFT_EYE = ("M215 377 Q237 390 258 376 C356 333 505 327 596 360 "
            "C642 377 666 454 675 560 C554 593 408 600 311 558 "
            "C263 537 238 477 247 396Z")
RIGHT_EYE = ("M1385 377 Q1363 390 1342 376 C1244 333 1095 327 1004 360 "
             "C958 377 934 454 925 560 C1046 593 1192 600 1289 558 "
             "C1337 537 1362 477 1353 396Z")
MOUTH = "M690 742 C758 776 842 776 910 742 C858 805 742 805 690 742Z"

# Content bbox of the face paths (incl. stroke/glow margin):
# x 215-1353, y 327-805 -> center (784, 566), 1138 x 478.
CX, CY = 784.0, 566.0
CONTENT_W = 1138.0

SVG_TEMPLATE = """<svg xmlns="http://www.w3.org/2000/svg" width="{canvas}" height="{canvas}" viewBox="0 0 {canvas} {canvas}">
  <defs>
    <radialGradient id="bg" cx="50%" cy="42%" r="75%">
      <stop offset="0%" stop-color="#0a1a24"/>
      <stop offset="55%" stop-color="#04141c"/>
      <stop offset="100%" stop-color="#000000"/>
    </radialGradient>
    <filter id="glow" x="-60%" y="-60%" width="220%" height="220%">
      <feGaussianBlur stdDeviation="{blur}" result="b"/>
      <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>
    <linearGradient id="faceg" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#5ff2ff"/>
      <stop offset="100%" stop-color="#17dfff"/>
    </linearGradient>
  </defs>
  <rect width="{canvas}" height="{canvas}" fill="url(#bg)"/>
  <g transform="translate({tx:.2f} {ty:.2f}) scale({sx:.5f} {sy:.5f})" filter="url(#glow)">
    <path d="{mouth}" fill="#10dfff" opacity="0.30"/>
    <path d="{left}" fill="url(#faceg)" stroke="#087ef2" stroke-width="{stroke}" stroke-linejoin="round"/>
    <path d="{right}" fill="url(#faceg)" stroke="#087ef2" stroke-width="{stroke}" stroke-linejoin="round"/>
    <path d="{mouth}" fill="url(#faceg)" stroke="#087ef2" stroke-width="{stroke}" stroke-linejoin="round"/>
  </g>
</svg>
"""


def icon_svg(canvas: int, face_frac_w: float, stretch_y: float,
             stroke: float, blur: float) -> str:
    s = canvas * face_frac_w / CONTENT_W
    sy = s * stretch_y
    tx = canvas / 2 - CX * s
    ty = canvas / 2 - CY * sy
    return SVG_TEMPLATE.format(
        canvas=canvas, tx=tx, ty=ty, sx=s, sy=sy, blur=blur, stroke=stroke,
        mouth=MOUTH, left=LEFT_EYE, right=RIGHT_EYE)


def render(svg_path: Path, png_path: Path, size: int) -> None:
    subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
         f"--window-size={size},{size}", f"--screenshot={png_path}",
         svg_path.as_uri()],
        check=True, capture_output=True)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    # (png name, canvas, face width frac, y-stretch, stroke, blur)
    targets = [
        ("icon-192.png", 192, 0.86, 1.20, 14.0, 18.0),
        ("icon-512.png", 512, 0.86, 1.20, 14.0, 18.0),
        ("icon-maskable-192.png", 192, 0.70, 1.15, 16.0, 20.0),
        ("icon-maskable-512.png", 512, 0.70, 1.15, 16.0, 20.0),
        ("apple-touch-icon.png", 180, 0.86, 1.20, 15.0, 18.0),
    ]
    # Committed SVG masters (512px "any" + maskable) for future rebranding.
    (OUT / "ada-icon.svg").write_text(
        icon_svg(512, 0.86, 1.20, 14.0, 18.0), encoding="utf-8")
    (OUT / "ada-icon-maskable.svg").write_text(
        icon_svg(512, 0.70, 1.15, 16.0, 20.0), encoding="utf-8")
    for png_name, canvas, fw, stretch, stroke, blur in targets:
        svg = icon_svg(canvas, fw, stretch, stroke, blur)
        with tempfile.NamedTemporaryFile(
                suffix=".svg", delete=False) as tmp:
            tmp.write(svg.encode())
            tmp_path = Path(tmp.name)
        try:
            render(tmp_path, OUT / png_name, canvas)
        finally:
            tmp_path.unlink(missing_ok=True)
        print(f"wrote {OUT / png_name} ({canvas}px)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
