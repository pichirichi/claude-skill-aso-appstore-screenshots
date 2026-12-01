#!/usr/bin/env python3
"""
App Store Creative Assets Composer (iOS 27+ "Header and Search Results")

Apple's optional creative assets, separate from screenshots:
  https://developer.apple.com/app-store/asset-best-practices/

  Format     Size          Aspect  Art safe area (x, y, w, h)     Ext
  ---------  ------------  ------  -----------------------------  ------------
  header     3840 × 1646   21:9    (1097, 493, 1646, 661)         .png
  search     3840 × 2560   3:2     (836,  765, 2168, 1030)        .png/.jpg
  search-sm  1920 × 1280   3:2     same rect scaled ×0.5          .png/.jpg
  universal  5244 × 2950   16:9    (1921, 660, 1402, 962)         .png only

The universal asset can serve both placements. In App Store Connect, tick
"Use header asset in search results".

Rules baked in:
  - No alpha channel. Output is flattened to RGB.
  - Everything critical goes inside the art safe area: icon, verb, descriptor.
  - The auxiliary area (outside the safe rect) holds only atmosphere: brand
    gradient (or --bg-image artwork) plus tilted app screens that may clip at
    the canvas edge.
  - Apple: no pricing, URLs, ©, awards, or other-platform logos. Use a short
    phrase that adds to the visual instead of describing it, localized.

Layout:
  [ tilted screens ]  [ (icon) VERB / descriptor ]  [ tilted screens ]
  Screens alternate left/right; a second screen per side fans behind the first.

Fonts: same as compose.py. SF Pro Display Black for Latin/Cyrillic; --lang picks the
LANG_FONTS fallback (and RTL / stroke) for non-Latin scripts.

Usage:
  # one format
  python3 compose_creative.py --format header --bg "#2563EB" --verb "TRACK" \
      --desc "CARD PRICES" --screenshots shot1.png shot2.png \
      --output screenshots/creative/en-US/header.png
  # several formats at once into a folder ({format}.png)
  python3 compose_creative.py --format header search universal --bg "#2563EB" \
      --verb "TRACK" --desc "CARD PRICES" --screenshots shot1.png shot2.png \
      --out-dir screenshots/creative/en-US
  # --guides draws the safe rect, for review only. Never upload a guided render.

Nano Banana workflow (see SKILL.md):
  1. Background: generate a text-free 16:9 4K background, pass it as --bg-image.
  2. Plate: --no-text renders background + phones only (out to Nano Banana edit_image).
  3. Final: --plate <enhanced.png> cover-fits the enhanced plate to the exact size and
     draws the verb/descriptor in code, so the words are always exact and inside the safe area.
"""

import argparse
import math
import os
from PIL import Image, ImageDraw, ImageFilter

from compose import LANG_FONTS, load_font, bidi_line, hex_to_rgb

# name -> (canvas_w, canvas_h, (safe_x, safe_y, safe_w, safe_h))
FORMATS = {
    "header":    (3840, 1646, (1097, 493, 1646, 661)),
    "search":    (3840, 2560, (836, 765, 2168, 1030)),
    "search-sm": (1920, 1280, (418, 382, 1084, 515)),   # Apple's 3840 rect ×0.5
    "universal": (5244, 2950, (1921, 660, 1402, 962)),
}
PNG_ONLY = {"header", "universal"}

SAFE_PAD = 0.06          # inner padding inside the safe rect (fraction of its height)
SCREEN_CORNER = 0.085    # corner radius as a fraction of screen width
BEZEL = 0.035            # bezel thickness as a fraction of screen width
SCREEN_GAP = 0.04        # gap between safe rect and nearest screen (fraction of canvas w)


def shade(rgb, f):
    """f < 1 darkens, f > 1 lightens toward white."""
    if f <= 1:
        return tuple(int(c * f) for c in rgb)
    return tuple(int(c + (255 - c) * (f - 1)) for c in rgb)


def prep_text(text, lang, rtl):
    # Latin/Cyrillic (no LANG_FONTS entry) are upper-cased, like compose.py.
    if lang not in LANG_FONTS:
        text = text.upper()
    return bidi_line(text, rtl)


# ── Background ─────────────────────────────────────────────────────
def background(w, h, bg, centre):
    """Brand colour with a soft radial glow centred on the safe area."""
    small = (max(64, w // 16), max(64, h // 16))
    sx, sy = small[0] / w, small[1] / h
    cx, cy = centre[0] * sx, centre[1] * sy
    maxd = ((max(cx, small[0] - cx)) ** 2 + (max(cy, small[1] - cy)) ** 2) ** 0.5
    img = Image.new("RGB", small)
    px = img.load()
    hi, lo = shade(bg, 1.18), shade(bg, 0.62)
    for y in range(small[1]):
        for x in range(small[0]):
            t = min(1.0, (((x - cx) ** 2 + (y - cy) ** 2) ** 0.5) / maxd) ** 1.4
            px[x, y] = tuple(int(hi[i] + (lo[i] - hi[i]) * t) for i in range(3))
    return img.resize((w, h), Image.BICUBIC).convert("RGBA")


def image_background(path, w, h, anchor_y, scrim, centre):
    """Cover-fit an artwork (e.g. a Nano Banana background) to w×h.

    anchor_y picks the vertical crop: 0 = keep the top, 1 = keep the bottom.
    scrim (0–1) darkens a soft ellipse around the safe area so white text stays legible.
    The art is decoration only. Real app screens and text are always composited on top in code."""
    art = Image.open(path).convert("RGB")
    k = max(w / art.width, h / art.height)
    art = art.resize((round(art.width * k), round(art.height * k)), Image.LANCZOS)
    x = (art.width - w) // 2
    y = int((art.height - h) * anchor_y)
    art = art.crop((x, y, x + w, y + h)).convert("RGBA")
    if scrim > 0:
        m = Image.new("L", (w // 8, h // 8), 0)
        cx, cy = centre[0] / 8, centre[1] / 8
        rx, ry = w / 8 * 0.34, h / 8 * 0.36
        ImageDraw.Draw(m).ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=int(255 * scrim))
        m = m.filter(ImageFilter.GaussianBlur(w / 8 * 0.08)).resize((w, h), Image.BICUBIC)
        shade_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        shade_layer.putalpha(m)
        art = Image.alpha_composite(art, shade_layer)
    return art


# ── Device screens for the auxiliary area ──────────────────────────
def phone(shot_path, height):
    shot = Image.open(shot_path).convert("RGBA")
    sw = int(shot.width * height / shot.height)
    shot = shot.resize((sw, height), Image.LANCZOS)
    b = max(4, int(sw * BEZEL))
    r = int(sw * SCREEN_CORNER)
    W, H = sw + 2 * b, height + 2 * b
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(out).rounded_rectangle([0, 0, W - 1, H - 1], radius=r + b, fill=(18, 18, 22, 255))
    mask = Image.new("L", (sw, height), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, sw - 1, height - 1], radius=r, fill=255)
    out.paste(shot, (b, b), mask)
    return out


def place(canvas, img, cx, cy, angle, dim):
    rot = img.rotate(angle, resample=Image.BICUBIC, expand=True)
    if dim:
        veil = Image.new("RGBA", rot.size, (0, 0, 0, 0))
        veil.putalpha(Image.eval(rot.getchannel("A"), lambda a: int(a * dim)))
        rot = Image.alpha_composite(rot, veil)
    x, y = int(cx - rot.width / 2), int(cy - rot.height / 2)
    # soft drop shadow
    pad = int(rot.height * 0.08)
    sh = Image.new("RGBA", (rot.width + 2 * pad, rot.height + 2 * pad), (0, 0, 0, 0))
    sh.paste((0, 0, 0, 150), (pad, pad), rot.getchannel("A"))
    sh = sh.filter(ImageFilter.GaussianBlur(pad / 2.5))
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    layer.paste(sh, (x - pad, y - pad + pad // 3), sh)
    layer.paste(rot, (x, y), rot)
    return Image.alpha_composite(canvas, layer)


def rotated_half_width(w, h, angle):
    a = math.radians(abs(angle))
    return (w * math.cos(a) + h * math.sin(a)) / 2


def draw_screens(canvas, shots, safe, rtl, scale=1.0):
    W, H = canvas.size
    sx, sy, sw, sh = safe
    gap = int(W * SCREEN_GAP)
    front_h = int(H * 0.78 * scale)
    sides = ["left", "right"] if not rtl else ["right", "left"]   # lead screen on the reading side
    per_side = {"left": [], "right": []}
    for i, s in enumerate(shots[:4]):
        per_side[sides[i % 2]].append(s)

    for side, items in per_side.items():
        sign = -1 if side == "left" else 1
        # draw back screen first so the front one overlaps it
        for depth in reversed(range(len(items))):
            img = phone(items[depth], int(front_h * (0.86 if depth else 1.0)))
            angle = sign * -(8 + 6 * depth)          # lean away from the centre
            half = rotated_half_width(img.width, img.height, angle)
            inner = sx - gap if side == "left" else sx + sw + gap
            cx = inner + sign * (half + depth * img.width * 0.55)
            cy = H * (0.56 + 0.04 * depth)
            canvas = place(canvas, img, cx, cy, angle, dim=0.18 * depth)
    return canvas


# ── Safe-area text block ───────────────────────────────────────────
def text_block(canvas, safe, verb, desc, icon_path, color, lang):
    sx, sy, sw, sh = safe
    pad = int(sh * SAFE_PAD)
    ix, iy, iw, ih = sx + pad, sy + pad, sw - 2 * pad, sh - 2 * pad
    d = ImageDraw.Draw(canvas)
    _, _, rtl = load_font(20, lang)
    verb_t = prep_text(verb, lang, rtl)
    desc_t = prep_text(desc, lang, rtl) if desc else ""
    icon = Image.open(icon_path).convert("RGBA") if icon_path else None

    # Shrink until verb + desc (+ icon) fit in the inner rect.
    size = int(ih * 0.62)
    while True:
        vf, vstroke, _ = load_font(size, lang)
        # Descriptor: grow toward the verb's width (balanced block), between 0.42× and 0.62× the verb size.
        dsize = int(size * 0.42)
        if desc_t:
            vw = d.textlength(verb_t, font=vf)
            dw = d.textlength(desc_t, font=load_font(dsize, lang)[0])
            dsize = int(min(size * 0.62, max(size * 0.42, dsize * vw / max(dw, 1))))
        df, dstroke, _ = load_font(max(12, dsize), lang)
        # LANG_FONTS strokes are tuned for compose.py's ~250px verb; scale them with size.
        vs = round(vstroke * size / 256)
        ds = round(dstroke * dsize / 256)
        vb = d.textbbox((0, 0), verb_t, font=vf, anchor="ls", stroke_width=vs)
        db = d.textbbox((0, 0), desc_t, font=df, anchor="ls", stroke_width=ds) if desc_t else (0, 0, 0, 0)
        vh, dh = vb[3] - vb[1], db[3] - db[1]
        gap = int(size * 0.14) if desc_t else 0
        icon_s = int(vh + gap + dh) if icon else 0
        icon_gap = int(icon_s * 0.22) if icon else 0
        text_w = max(vb[2] - vb[0], db[2] - db[0])
        total_w = text_w + icon_s + icon_gap
        total_h = vh + gap + dh
        if (total_w <= iw and total_h <= ih) or size <= 24:
            break
        size -= 4

    top = iy + (ih - total_h) // 2
    left = ix + (iw - total_w) // 2
    if icon:
        # icon sits on the leading side (right side for RTL)
        icon_x = left if not rtl else left + total_w - icon_s
        text_x0 = left + icon_s + icon_gap if not rtl else left
        ic = icon.resize((icon_s, icon_s), Image.LANCZOS)
        m = Image.new("L", ic.size, 0)
        ImageDraw.Draw(m).rounded_rectangle([0, 0, icon_s - 1, icon_s - 1], radius=int(icon_s * 0.225), fill=255)
        canvas.paste(ic, (icon_x, top), m)
        tx, anchor_x = (text_x0, "l") if not rtl else (text_x0 + text_w, "r")
    else:
        tx, anchor_x = ix + iw // 2, "m"

    d = ImageDraw.Draw(canvas)
    d.text((tx, top - vb[1]), verb_t, font=vf, fill=color, anchor=anchor_x + "s",
           stroke_width=vs, stroke_fill=color)
    if desc_t:
        d.text((tx, top + vh + gap - db[1]), desc_t, font=df, fill=color, anchor=anchor_x + "s",
               stroke_width=ds, stroke_fill=color)
    return canvas


def compose_creative(fmt, bg_hex, verb, desc, shots, output, text_color="#FFFFFF",
                     icon=None, lang=None, guides=False,
                     bg_image=None, bg_anchor=0.5, scrim=0.0, screen_scale=1.0,
                     no_text=False, plate=None):
    """plate: an already-finished background + screens image (e.g. Nano Banana enhanced);
    it is cover-fitted centred, no screens are drawn, only the text goes on top.
    no_text: render background + screens only, as the plate to send for enhancement."""
    W, H, safe = FORMATS[fmt]
    if plate:
        if shots:
            raise SystemExit("--plate already contains the screens; drop --screenshots")
        bg_image, bg_anchor = plate, 0.5
    sx, sy, sw, sh = safe
    rtl = load_font(20, lang)[2]
    centre = (sx + sw / 2, sy + sh / 2)
    canvas = (image_background(bg_image, W, H, bg_anchor, scrim, centre) if bg_image
              else background(W, H, hex_to_rgb(bg_hex), centre))
    if shots:
        canvas = draw_screens(canvas, shots, safe, rtl, screen_scale)
    if not no_text:
        canvas = text_block(canvas, safe, verb, desc, icon, hex_to_rgb(text_color), lang)

    if guides:
        ImageDraw.Draw(canvas).rectangle([sx, sy, sx + sw, sy + sh], outline=(255, 64, 64, 255),
                                         width=max(2, W // 800))

    out = canvas.convert("RGB")      # Apple: no alpha channels or transparency
    os.makedirs(os.path.dirname(os.path.abspath(output)), exist_ok=True)
    if output.lower().endswith((".jpg", ".jpeg")):
        if fmt in PNG_ONLY:
            raise SystemExit(f"{fmt} must be PNG (Apple spec)")
        out.save(output, "JPEG", quality=95)
    else:
        out.save(output, "PNG")
    print(f"✓ {output} ({W}×{H}, {fmt})")


def main():
    p = argparse.ArgumentParser(description="Compose App Store header / search-result creative assets")
    p.add_argument("--format", nargs="+", required=True, choices=list(FORMATS),
                   help="one or more formats; with several, use --out-dir")
    p.add_argument("--bg", required=True, help="brand hex colour (used for the gradient)")
    p.add_argument("--verb", default="", help="required unless --no-text")
    p.add_argument("--desc", default="")
    p.add_argument("--screenshots", nargs="*", default=[],
                   help="0-4 raw simulator screens fanned in the auxiliary area (alternating sides)")
    p.add_argument("--icon", default=None, help="optional square app-icon PNG, shown beside the text")
    out = p.add_mutually_exclusive_group(required=True)
    out.add_argument("--output", help="output file (single --format only)")
    out.add_argument("--out-dir", help="output folder; writes {format}.png per format")
    p.add_argument("--text-color", default="#FFFFFF")
    p.add_argument("--lang", default=None,
                   help="language code (he, ja, zh-Hans, …) — same LANG_FONTS fallback as compose.py; "
                        "omit for Latin-script languages and Russian")
    p.add_argument("--guides", action="store_true", help="draw the art safe area, for review only")
    p.add_argument("--bg-image", default=None,
                   help="artwork to use instead of the gradient (e.g. a Nano Banana render), cover-fitted")
    p.add_argument("--bg-anchor", type=float, default=0.5,
                   help="vertical crop of --bg-image: 0 keeps the top, 1 keeps the bottom")
    p.add_argument("--scrim", type=float, default=0.0,
                   help="0-1 soft darkening behind the safe area, for text legibility on busy art")
    p.add_argument("--screen-scale", type=float, default=1.0, help="size of the fanned screens (1.0 = default)")
    p.add_argument("--no-text", action="store_true",
                   help="background + screens only: the plate to send to Nano Banana for enhancement")
    p.add_argument("--plate", default=None,
                   help="enhanced plate (background + screens); cover-fitted, text drawn on top in code")
    a = p.parse_args()

    if not a.verb and not a.no_text:
        p.error("--verb is required unless --no-text")
    if a.no_text and a.guides:
        p.error("--no-text renders a plate for enhancement; don't draw guides on it")
    if a.output and len(a.format) > 1:
        p.error("several formats need --out-dir")
    for fmt in a.format:
        dest = a.output or os.path.join(a.out_dir, f"{fmt}.png")
        compose_creative(fmt, a.bg, a.verb, a.desc, a.screenshots, dest, a.text_color,
                         a.icon, a.lang, a.guides, a.bg_image, a.bg_anchor, a.scrim, a.screen_scale,
                         a.no_text, a.plate)


if __name__ == "__main__":
    main()
