#!/usr/bin/env python3
"""
App Store Screenshot Composer
Composites headline text, device frame template, and app screenshot
into a pixel-perfect App Store Connect image, sized per --profile.

The device frame is positioned dynamically based on text height,
matching the proportions seen in professional App Store screenshots.
"""

import argparse
import os
from PIL import Image, ImageDraw, ImageFont, ImageChops

ASSETS_DIR = os.path.join(os.path.dirname(__file__), "assets")
FONT_PATH = "/Library/Fonts/SF-Pro-Display-Black.otf"

# SF Pro Display Black has no glyphs for these scripts (verified via fontTools cmap
# inspection) — Latin-script languages and Russian (Cyrillic, which SF Pro *does* cover)
# fall through to FONT_PATH unlisted. Each entry is the boldest same-family system font
# shipped with macOS; `stroke` fakes extra weight via an outline for the ones
# that only ship Medium/Regular locally (no true Black/Heavy instance found), so headline
# weight reads consistently across the whole language set despite the underlying font
# files differing. `variation` sets a variable font's wght axis directly (SFHebrew.ttf
# supports 1–1000, so Hebrew gets a *true* Black weight, no stroke faking needed).
LANG_FONTS = {
    "he": {"path": "/System/Library/Fonts/SFHebrew.ttf", "variation": 1000, "rtl": True, "stroke": 0},
    "zh-Hans": {"path": "/System/Library/Fonts/Hiragino Sans GB.ttc", "index": 3, "stroke": 3},
    # stroke=5 (matching zh-Hans's boost) filled in dense traditional characters entirely,
    # e.g. 圖 rendered as a solid black blob instead of its internal strokes — confirmed via an
    # isolated glyph-render test, not a missing-glyph issue (cmap has it). stroke=1 stays legible.
    "zh-Hant": {"path": "/System/Library/Fonts/STHeiti Medium.ttc", "index": 0, "stroke": 1},
    "ja": {"path": "/System/Library/Fonts/Hiragino Sans GB.ttc", "index": 3, "stroke": 3},
    "ko": {"path": "/System/Library/Fonts/AppleSDGothicNeo.ttc", "index": 16, "stroke": 1},
    # Devanagari matras are small combining glyphs — a large stroke_width applied uniformly
    # makes FreeType's stroke-outline generation break them into disconnected dotted-circle
    # artifacts instead of a clean thicker mark. Already has a real Bold instance, so a much
    # smaller stroke is enough and safe.
    "hi": {"path": "/System/Library/Fonts/Supplemental/Devanagari Sangam MN.ttc", "index": 1, "stroke": 1},
    # Thai tone marks need real mark positioning (GPOS), which Pillow only does with libraqm.
    # Without it each mark falls back to its isolated glyph form, which for Thonburi includes a
    # dotted-circle placeholder. Check with `PIL.features.check("raqm")`; if False, rebuild Pillow
    # against libraqm (e.g. `brew install libraqm` then `pip install --no-binary :all: pillow`).
    # With `layout_engine=RAQM` below, marks shape cleanly up to stroke=3. Only requested for Thai:
    # switching Hebrew to raqm's own bidi would conflict with `bidi_line`'s manual reversal below
    # (double-reversal), so Hebrew intentionally keeps the manual path rather than being touched
    # here without re-verifying its already-approved output.
    "th": {"path": "/System/Library/Fonts/Supplemental/Thonburi.ttc", "index": 1, "stroke": 3, "layout_engine": ImageFont.Layout.RAQM},
}


def load_font(size, lang=None):
    """Return (font, stroke_width, rtl) for `lang`, falling back to SF Pro Display Black
    for any language not in LANG_FONTS (covers every Latin-script target language plus
    Russian, whose Cyrillic SF Pro already covers natively)."""
    spec = LANG_FONTS.get(lang)
    if not spec:
        return ImageFont.truetype(FONT_PATH, size), 0, False
    kwargs = {"index": spec["index"]} if "index" in spec else {}
    if "layout_engine" in spec:
        kwargs["layout_engine"] = spec["layout_engine"]
    font = ImageFont.truetype(spec["path"], size, **kwargs)
    if "variation" in spec:
        font.set_variation_by_axes([spec["variation"]])
    return font, spec.get("stroke", 0), spec.get("rtl", False)


def bidi_line(line, rtl):
    """Simple full-reversal RTL flip — correct for pure-Hebrew headline text with no
    embedded Latin/digits (true of every headline this skill has generated so far); a
    mixed-direction string would need a real bidi algorithm (e.g. python-bidi) instead."""
    return line[::-1] if rtl else line

# ── Device profiles ──────────────────────────────────────────────────
# Each profile's DEVICE_W/BEZEL/SCREEN_CORNER_R must match the constants
# used to generate its frame PNG (generate_frame.py / generate_frame_ipad.py).
# Typography sizes scale with canvas width relative to the iphone profile
# (2064/1290 ≈ 1.6×) so headline proportions look consistent across devices.
PROFILES = {
    "iphone": {
        "canvas_w": 1290,
        "canvas_h": 2796,
        "device_w": 1030,
        "bezel": 15,
        "screen_corner_r": 62,
        "device_y": 720,
        "text_top": 200,
        "verb_size_max": 256,
        "verb_size_min": 150,
        "desc_size": 124,
        "verb_desc_gap": 20,
        "desc_line_gap": 24,
        "frame_path": os.path.join(ASSETS_DIR, "device_frame.png"),
    },
    "ipad": {
        "canvas_w": 2064,
        "canvas_h": 2752,
        "device_w": 1550,
        "bezel": 23,
        "screen_corner_r": 93,
        # 1050, not 700: a 2-line-wrapped descriptor at
        # desc_size=198 runs the text block down to y≈956 before this gets applied —
        # device_y=700 let the opaque device frame (composited last, on top of the
        # text layer) silently cover the second description line. Check against the
        # tallest headline in the set, since this is a shared profile constant.
        "device_y": 1050,
        "text_top": 220,
        "verb_size_max": 410,
        "verb_size_min": 240,
        "desc_size": 198,
        "verb_desc_gap": 32,
        "desc_line_gap": 38,
        "frame_path": os.path.join(ASSETS_DIR, "device_frame_ipad.png"),
    },
}


def hex_to_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))


def word_wrap(draw, text, font, max_w, stroke_width=0):
    words = text.split()
    lines, cur = [], ""
    for w in words:
        test = f"{cur} {w}".strip()
        if draw.textlength(test, font=font) <= max_w:
            cur = test
        else:
            if cur:
                lines.append(cur)
            # `w` itself doesn't fit on its own line — either a single overlong Latin
            # word, or (for CJK/Thai, which has no spaces at all) the ENTIRE input
            # string arriving as one "word" from .split(). Fall back to packing it
            # character-by-character instead of leaving it to overflow uncontained.
            if draw.textlength(w, font=font) > max_w:
                cur = ""
                for ch in w:
                    test_ch = cur + ch
                    if draw.textlength(test_ch, font=font) <= max_w:
                        cur = test_ch
                    else:
                        if cur:
                            lines.append(cur)
                        cur = ch
            else:
                cur = w
    if cur:
        lines.append(cur)
    return lines


def fit_font(text, max_w, size_max, size_min, lang=None):
    """Return the largest (font, stroke_width, rtl) where text fits within max_w."""
    dummy = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    for size in range(size_max, size_min - 1, -4):
        font, stroke_width, rtl = load_font(size, lang)
        bbox = dummy.textbbox((0, 0), text, font=font, stroke_width=stroke_width)
        if (bbox[2] - bbox[0]) <= max_w:
            return font, stroke_width, rtl
    return load_font(size_min, lang)


def draw_centered(draw, y, text, font, canvas_w, line_gap, max_w=None, stroke_width=0, rtl=False):
    lines = word_wrap(draw, text, font, max_w, stroke_width) if max_w else [text]
    for line in lines:
        display_line = bidi_line(line, rtl)
        bbox = draw.textbbox((0, 0), display_line, font=font, stroke_width=stroke_width)
        h = bbox[3] - bbox[1]
        # Use anchor="mt" (middle-top) for pixel-perfect horizontal centering
        # Adjust y by bbox[1] offset so text top aligns with intended position
        draw.text(
            (canvas_w // 2, y - bbox[1]), display_line, fill="white", font=font,
            anchor="mt", stroke_width=stroke_width, stroke_fill="white",
        )
        y += h + line_gap
    return y


def compose(bg_hex, verb, desc, screenshot_path, output_path, profile_name="iphone", lang=None):
    profile = PROFILES[profile_name]
    canvas_w, canvas_h = profile["canvas_w"], profile["canvas_h"]
    device_w, bezel = profile["device_w"], profile["bezel"]
    screen_w = device_w - 2 * bezel
    screen_corner_r = profile["screen_corner_r"]
    max_text_w = int(canvas_w * 0.92)
    max_verb_w = int(canvas_w * 0.92)

    bg = hex_to_rgb(bg_hex)

    # ── 1. Canvas ───────────────────────────────────────────────────
    canvas = Image.new("RGBA", (canvas_w, canvas_h), (*bg, 255))
    draw = ImageDraw.Draw(canvas)

    # ── 2. Measure text, then center between top of canvas & device ─
    # Case-folding uppercase is meaningless (and sometimes harmful) for scripts with no
    # case distinction — CJK/Hebrew/Thai/Devanagari all pass through .upper() unchanged
    # anyway, but skip it explicitly rather than relying on that being universally true.
    is_latin_case = lang not in LANG_FONTS
    verb_text = verb.upper() if is_latin_case else verb
    desc_text = desc.upper() if is_latin_case else desc

    verb_font, verb_stroke, rtl = fit_font(verb_text, max_verb_w, profile["verb_size_max"], profile["verb_size_min"], lang)
    desc_font, desc_stroke, _ = load_font(profile["desc_size"], lang)

    # Device at fixed Y; text starts at fixed position
    device_y = profile["device_y"]
    text_top = profile["text_top"]

    # Draw text at centered position
    y = text_top
    y = draw_centered(draw, y, verb_text, verb_font, canvas_w, profile["desc_line_gap"], stroke_width=verb_stroke, rtl=rtl)
    y += profile["verb_desc_gap"]
    draw_centered(draw, y, desc_text, desc_font, canvas_w, profile["desc_line_gap"], max_w=max_text_w, stroke_width=desc_stroke, rtl=rtl)
    device_x = (canvas_w - device_w) // 2
    screen_x = device_x + bezel
    screen_y = device_y + bezel

    # ── 4. Screenshot into screen area ──────────────────────────────
    shot = Image.open(screenshot_path).convert("RGBA")

    # Scale to fill screen width
    scale = screen_w / shot.width
    sc_w = screen_w
    sc_h = int(shot.height * scale)
    shot = shot.resize((sc_w, sc_h), Image.LANCZOS)

    # Screen extends to bottom of canvas + overflow
    screen_h = canvas_h - screen_y + 500

    # Screen mask (rounded rect)
    scr_mask = Image.new("L", canvas.size, 0)
    ImageDraw.Draw(scr_mask).rounded_rectangle(
        [screen_x, screen_y, screen_x + screen_w, screen_y + screen_h],
        radius=screen_corner_r,
        fill=255,
    )

    # White screen bg (matches every source screenshot's white app background,
    # so any exposed sliver reads as "more blank app background" rather than a
    # broken black void) + screenshot on top.
    scr_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(scr_layer).rounded_rectangle(
        [screen_x, screen_y, screen_x + screen_w, screen_y + screen_h],
        radius=screen_corner_r,
        fill=(255, 255, 255, 255),
    )
    # A full-height (uncropped) screenshot is always taller than the visible
    # window, so anchoring it to the top (screen_y) and letting the canvas
    # edge crop the excess has always been correct. But a deliberately
    # shortened screenshot (see the ASO skill's splice-crop step, used to keep
    # a keyboard extension's keys from getting lost near the bottom of a tall
    # iPad screen) is often SHORTER than that window — top-anchoring it then
    # leaves visible empty screen below the content, which is exactly wrong
    # for a keyboard: keyboards dock to the real device's bottom edge, they
    # never float above blank space. Bottom-anchor whenever content is
    # shorter than the space available down to the canvas edge, so the
    # bottom of the screenshot (typically the keyboard) sits flush against
    # the canvas edge instead; any leftover gap lands above the content,
    # where it reads as ordinary blank app background instead.
    visible_window = canvas_h - screen_y
    paste_y = screen_y if sc_h >= visible_window else max(screen_y, canvas_h - sc_h)
    scr_layer.paste(shot, (screen_x, paste_y))
    scr_layer.putalpha(scr_mask)

    canvas = Image.alpha_composite(canvas, scr_layer)

    # ── 6. Device frame template ───────────────────────────────────
    frame_template = Image.open(profile["frame_path"]).convert("RGBA")

    # Place frame template onto canvas-sized layer at calculated position
    frame_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    frame_layer.paste(frame_template, (device_x, device_y))
    canvas = Image.alpha_composite(canvas, frame_layer)

    # ── 7. Save ────────────────────────────────────────────────────
    canvas.convert("RGB").save(output_path, "PNG")
    print(f"✓ {output_path} ({canvas_w}×{canvas_h}, profile={profile_name})")


def main():
    p = argparse.ArgumentParser(description="Compose App Store screenshot")
    p.add_argument("--bg", required=True, help="Background hex colour (#E31837)")
    p.add_argument("--verb", required=True, help="Action verb (TRACK)")
    p.add_argument("--desc", required=True, help="Benefit descriptor (TRADING CARD PRICES)")
    p.add_argument("--screenshot", required=True, help="Simulator screenshot path")
    p.add_argument("--output", required=True, help="Output file path")
    p.add_argument("--profile", default="iphone", choices=sorted(PROFILES.keys()), help="Device profile (default: iphone)")
    p.add_argument("--lang", default=None, help="Language code (e.g. he, zh-Hans, ja) — selects a non-Latin font fallback from LANG_FONTS; omit for Latin-script languages and Russian")
    args = p.parse_args()

    compose(args.bg, args.verb, args.desc, args.screenshot, args.output, profile_name=args.profile, lang=args.lang)


if __name__ == "__main__":
    main()
