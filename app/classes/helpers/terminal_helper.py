"""terminal_helper.py — utilities for rendering server console output as HTML.

Converts ANSI SGR escape sequences and Minecraft §-colour codes found in
server stdout into safe HTML <span> tags so the virtual terminal in the
browser can display coloured text.

Supports
--------
- ANSI 4-bit foreground/background (codes 30-37, 40-47, 90-97, 100-107)
- ANSI 256-colour mode  (38;5;N  /  48;5;N)
- ANSI True-colour RGB  (38;2;R;G;B  /  48;2;R;G;B)
- ANSI text attributes  bold (1), italic (3), underline (4), reset (0)
- Minecraft §0-§f colour codes
- Minecraft §l §m §n §o format codes
- Minecraft §r reset

Usage
-----
    from app.classes.helpers.terminal_helper import ansi_to_html

    safe_html = ansi_to_html(raw_server_line)
    # safe_html already has its literal text HTML-escaped — do NOT call
    # html.escape() on it again.
"""

import html
import re

__all__ = ["ansi_to_html"]


# ---------------------------------------------------------------------------
# xterm 256-colour palette — computed once at import time
# ---------------------------------------------------------------------------

def _build_xterm_256() -> list:
    """Return the xterm 256-colour palette as a list of '#rrggbb' strings.

    Layout
    ------
    0-7    Standard colours (match ANSI 4-bit dark set)
    8-15   High-intensity colours (match ANSI 4-bit bright set)
    16-231 6×6×6 RGB colour cube
    232-255 24-step greyscale ramp
    """
    # 0-7: standard dark colours
    base = [
        (0, 0, 0), (128, 0, 0), (0, 128, 0), (128, 128, 0),
        (0, 0, 128), (128, 0, 128), (0, 128, 128), (192, 192, 192),
    ]
    # 8-15: high-intensity colours
    bright = [
        (128, 128, 128), (255, 0, 0), (0, 255, 0), (255, 255, 0),
        (0, 0, 255), (255, 0, 255), (0, 255, 255), (255, 255, 255),
    ]
    palette = [f"#{r:02x}{g:02x}{b:02x}" for r, g, b in base + bright]

    # 16-231: 6×6×6 RGB cube
    # Channel mapping: index → value  (0→0, 1→95, 2→135, 3→175, 4→215, 5→255)
    cube_steps = (0, 95, 135, 175, 215, 255)
    for r in cube_steps:
        for g in cube_steps:
            for b in cube_steps:
                palette.append(f"#{r:02x}{g:02x}{b:02x}")

    # 232-255: greyscale ramp  (8, 18, 28, … 238)
    for i in range(24):
        v = 8 + i * 10
        palette.append(f"#{v:02x}{v:02x}{v:02x}")

    return palette


_XTERM_256: list = _build_xterm_256()

# 4-bit ANSI colours reuse the first 16 entries of the xterm palette
_ANSI_4BIT: list = _XTERM_256[:16]


# ---------------------------------------------------------------------------
# Minecraft §-code → CSS mapping
# Reference: https://minecraft.wiki/w/Formatting_codes
# ---------------------------------------------------------------------------

_MC_COLORS: dict = {
    "0": "color:#000000",                   # black
    "1": "color:#0000aa",                   # dark blue
    "2": "color:#00aa00",                   # dark green
    "3": "color:#00aaaa",                   # dark aqua
    "4": "color:#aa0000",                   # dark red
    "5": "color:#aa00aa",                   # dark purple
    "6": "color:#ffaa00",                   # gold
    "7": "color:#aaaaaa",                   # gray
    "8": "color:#555555",                   # dark gray
    "9": "color:#5555ff",                   # blue
    "a": "color:#55ff55",                   # green
    "b": "color:#55ffff",                   # aqua
    "c": "color:#ff5555",                   # red
    "d": "color:#ff55ff",                   # light purple
    "e": "color:#ffff55",                   # yellow
    "f": "color:#ffffff",                   # white
    "l": "font-weight:bold",                # bold
    "m": "text-decoration:line-through",    # strikethrough
    "n": "text-decoration:underline",       # underline
    "o": "font-style:italic",               # italic
    # §k = obfuscated (randomised glyphs) — not representable in plain HTML
    # §r = reset — handled separately below
}

# ---------------------------------------------------------------------------
# Compiled regexes — module-level so they are only compiled once
# ---------------------------------------------------------------------------

# ANSI CSI SGR sequence:  ESC [ <params> m
_SGR_RE = re.compile(r"\x1b\[([0-9;]*)m")

# Minecraft section-sign colour/format codes (§ or its unicode U+00A7)
_MC_RE = re.compile(r"[§\u00a7]([0-9a-fk-or])", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def ansi_to_html(text: str) -> str:
    """Convert ANSI SGR and Minecraft §-codes in *text* to HTML ``<span>`` tags.

    Literal text portions are HTML-escaped inside this function.
    **Do not** call ``html.escape()`` on the return value — it would double-
    escape the output and break the embedded tags.

    Parameters
    ----------
    text:
        Raw line from server stdout, possibly containing ANSI escape sequences
        and/or Minecraft §-colour codes.

    Returns
    -------
    str
        HTML-safe string with colour/format codes replaced by ``<span>`` tags.
        All ``<span>`` tags opened by colour codes are closed before the end
        of the string.
    """
    result: list = []
    open_spans: int = 0
    last_end: int = 0

    # Process ANSI and Minecraft codes in document order
    matches = sorted(
        [*_SGR_RE.finditer(text), *_MC_RE.finditer(text)],
        key=lambda m: m.start(),
    )

    for m in matches:
        # Append HTML-escaped literal text up to this match
        result.append(html.escape(text[last_end:m.start()]))
        last_end = m.end()

        styles: list = []
        is_reset = False

        if m.re is _SGR_RE:
            # ---- ANSI SGR sequence ----------------------------------------
            params_str = m.group(1)
            params = (
                [int(p) for p in params_str.split(";") if p.isdigit()]
                if params_str
                else [0]
            )
            i = 0
            while i < len(params):
                p = params[i]
                if p == 0:
                    is_reset = True
                    i += 1
                elif p == 1:
                    styles.append("font-weight:bold")
                    i += 1
                elif p == 3:
                    styles.append("font-style:italic")
                    i += 1
                elif p == 4:
                    styles.append("text-decoration:underline")
                    i += 1
                elif 30 <= p <= 37:
                    styles.append(f"color:{_ANSI_4BIT[p - 30]}")
                    i += 1
                elif 90 <= p <= 97:
                    styles.append(f"color:{_ANSI_4BIT[p - 90 + 8]}")
                    i += 1
                elif 40 <= p <= 47:
                    styles.append(f"background-color:{_ANSI_4BIT[p - 40]}")
                    i += 1
                elif 100 <= p <= 107:
                    styles.append(f"background-color:{_ANSI_4BIT[p - 100 + 8]}")
                    i += 1
                elif p in (38, 48):
                    prop = "color" if p == 38 else "background-color"
                    if i + 2 < len(params) and params[i + 1] == 5:
                        # 256-colour: 38;5;N
                        idx = params[i + 2]
                        if 0 <= idx < len(_XTERM_256):
                            styles.append(f"{prop}:{_XTERM_256[idx]}")
                        i += 3
                    elif i + 4 < len(params) and params[i + 1] == 2:
                        # True-colour RGB: 38;2;R;G;B
                        r, g, b = params[i + 2], params[i + 3], params[i + 4]
                        styles.append(f"{prop}:rgb({r},{g},{b})")
                        i += 5
                    else:
                        i += 1
                else:
                    i += 1

        else:
            # ---- Minecraft §-code -----------------------------------------
            code = m.group(1).lower()
            if code == "r":
                is_reset = True
            elif code in _MC_COLORS:
                styles.append(_MC_COLORS[code])
            # §k (obfuscated) is intentionally ignored

        if is_reset and open_spans:
            result.append("</span>" * open_spans)
            open_spans = 0

        if styles:
            result.append(f'<span style="{";".join(styles)}">')
            open_spans += 1

    # Remaining literal text after the last match
    result.append(html.escape(text[last_end:]))

    # Close any spans that were never explicitly reset
    if open_spans:
        result.append("</span>" * open_spans)

    return "".join(result)
