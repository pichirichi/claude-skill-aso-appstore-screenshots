#!/usr/bin/env python3
"""
Generate iPad device frame template PNG.
Output: assets/device_frame_ipad.png — standalone device image (not positioned on canvas).
compose.py positions this dynamically based on text height (--profile ipad).

Unlike the iPhone frame, this has no Dynamic Island — modern iPad Pro (M4)
models have a plain flat bezel with a small off-center Face ID camera that's
not worth rendering at this scale (Nano Banana's photorealistic enhancement
pass redraws the device anyway; this scaffold only needs correct bounds).
"""

from PIL import Image, ImageDraw, ImageChops

# ── Device dimensions ───────────────────────────────────────────────
# Width tuned for the ipad profile's DEVICE_W in compose.py (1550, ~75% of
# the 2064px-wide canvas). Height is deliberately generous ("tall enough to
# bleed off any canvas") rather than matching the iPad's true 3:4 screen
# ratio — compose.py's screenshot compositing already overflows/masks
# independently of this frame's exact height.
DEVICE_W = 1550
DEVICE_H = 2800
DEVICE_CORNER_R = 116
BEZEL = 23
SCREEN_CORNER_R = 93

SCREEN_W = DEVICE_W - 2 * BEZEL
SCREEN_H = DEVICE_H - 2 * BEZEL


def generate():
    frame = Image.new("RGBA", (DEVICE_W, DEVICE_H), (0, 0, 0, 0))
    fd = ImageDraw.Draw(frame)

    # ── Device body (dark grey outer, darker inner) ─────────────────
    fd.rounded_rectangle(
        [0, 0, DEVICE_W - 1, DEVICE_H - 1],
        radius=DEVICE_CORNER_R,
        fill=(30, 30, 30, 255),
    )
    fd.rounded_rectangle(
        [1, 1, DEVICE_W - 2, DEVICE_H - 2],
        radius=DEVICE_CORNER_R - 1,
        fill=(20, 20, 20, 255),
    )

    # ── Screen cutout (transparent) ─────────────────────────────────
    screen_x = BEZEL
    screen_y = BEZEL

    cutout = Image.new("L", (DEVICE_W, DEVICE_H), 255)
    ImageDraw.Draw(cutout).rounded_rectangle(
        [screen_x, screen_y, screen_x + SCREEN_W, screen_y + SCREEN_H],
        radius=SCREEN_CORNER_R,
        fill=0,
    )
    frame.putalpha(ImageChops.multiply(frame.getchannel("A"), cutout))

    out = "assets/device_frame_ipad.png"
    frame.save(out, "PNG")
    print(f"✓ {out} ({DEVICE_W}×{DEVICE_H})")
    print(f"  BEZEL={BEZEL}, SCREEN_W={SCREEN_W}, SCREEN_H={SCREEN_H}")
    print(f"  SCREEN_CORNER_R={SCREEN_CORNER_R}")


if __name__ == "__main__":
    generate()
