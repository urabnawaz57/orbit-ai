"""FalcTrust brand mark - exact geometry from the approved SVG. Used by PDF header, watermark and seal."""
import re

# (path data, flat RGB approximation of the SVG gradient, role)
_SHAPES = [
    ("M 250 55 L 420 110 L 420 280 Q 420 420 250 490 Q 80 420 80 280 L 80 110 Z", (203, 213, 225), "shield"),
    ("M 250 72 L 403 122 L 403 278 Q 403 408 250 472 Q 97 408 97 278 L 97 122 Z", (12, 24, 48), "inner"),
    ("M 155 105 L 250 78 L 345 105 L 335 118 L 250 94 L 165 118 Z", (226, 232, 240), None),
    ("M 235 155 L 250 130 L 265 155 L 258 165 L 250 158 L 242 165 Z", (241, 245, 249), None),
    ("M 245 148 L 250 135 L 255 148 L 252 155 L 250 152 L 248 155 Z", (250, 251, 253), None),
    ("M 230 175 L 100 130 L 115 145 L 220 190 L 210 200 L 110 160 L 120 172 L 215 210 Z", (226, 232, 240), None),
    ("M 225 195 L 110 165 L 122 180 L 215 215 L 205 225 L 115 190 L 125 202 L 210 235 Z", (148, 163, 184), None),
    ("M 220 215 L 120 195 L 130 210 L 210 240 L 200 250 L 125 220 L 132 232 L 205 260 Z", (110, 125, 146), None),
    ("M 270 175 L 400 130 L 385 145 L 280 190 L 290 200 L 390 160 L 380 172 L 285 210 Z", (226, 232, 240), None),
    ("M 275 195 L 390 165 L 378 180 L 285 215 L 295 225 L 385 190 L 375 202 L 290 235 Z", (148, 163, 184), None),
    ("M 280 215 L 380 195 L 370 210 L 290 240 L 300 250 L 375 220 L 368 232 L 295 260 Z", (110, 125, 146), None),
    ("M 130 230 L 245 370 L 255 360 L 145 220 Z", (226, 232, 240), None),
    ("M 140 240 L 248 375 L 252 368 L 148 232 Z", (183, 196, 212), None),
    ("M 370 230 L 255 370 L 245 360 L 355 220 Z", (226, 232, 240), None),
    ("M 360 240 L 252 375 L 248 368 L 352 232 Z", (183, 196, 212), None),
    ("M 240 355 L 250 380 L 260 355 L 255 365 L 250 372 L 245 365 Z", (255, 255, 255), None),
    ("M 210 390 L 240 440 L 248 435 L 220 385 Z", (148, 163, 184), None),
    ("M 215 395 L 242 442 L 246 438 L 222 390 Z", (117, 132, 152), None),
    ("M 290 390 L 260 440 L 252 435 L 280 385 Z", (148, 163, 184), None),
    ("M 285 395 L 258 442 L 254 438 L 278 390 Z", (117, 132, 152), None),
    ("M 240 400 L 250 420 L 260 400 L 255 410 L 250 415 L 245 410 Z", (241, 245, 249), None),
    ("M 200 450 L 250 470 L 300 450 L 290 455 L 250 465 L 210 455 Z", (163, 177, 196), None),
]
_CACHE = {}


def _parse(d):
    if d in _CACHE: return _CACHE[d]
    toks = re.findall(r"[MLQZ]|-?\d*\.?\d+", d)
    pts = []; i = 0; cur = (0.0, 0.0); cmd = None
    while i < len(toks):
        if toks[i] in ("M", "L", "Q", "Z"):
            cmd = toks[i]; i += 1
            if cmd == "Z": break
            continue
        if cmd == "M":
            cur = (float(toks[i]), float(toks[i + 1])); i += 2
            pts.append(cur); cmd = "L"
        elif cmd == "L":
            cur = (float(toks[i]), float(toks[i + 1])); i += 2
            pts.append(cur)
        elif cmd == "Q":
            cx, cy, x, y = (float(v) for v in toks[i:i + 4]); i += 4
            p0 = cur
            for k in range(1, 17):
                t = k / 16.0; u = 1 - t
                pts.append((u * u * p0[0] + 2 * u * t * cx + t * t * x,
                            u * u * p0[1] + 2 * u * t * cy + t * t * y))
            cur = (x, y)
        else:
            i += 1
    _CACHE[d] = pts
    return pts


def _fill(pdf, pts, col):
    try:
        pdf.set_fill_color(*col)
        pdf.polygon(pts, style="F")
    except Exception:
        pass


def _outline(pdf, pts, col, lw):
    try:
        pdf.set_draw_color(*col); pdf.set_line_width(lw)
        pdf.polygon(pts, style="D")
    except Exception:
        try:
            pdf.set_draw_color(*col); pdf.set_line_width(lw)
            for i in range(len(pts)):
                a, b = pts[i], pts[(i + 1) % len(pts)]
                pdf.line(a[0], a[1], b[0], b[1])
        except Exception:
            pass


def draw(pdf, x0, y0, size, mono=None):
    """Draw the approved mark inside a size x size box at (x0, y0). mono = single-colour version."""
    s = size / 435.0
    ox = x0 + (size - 340 * s) / 2.0 - 80 * s
    oy = y0 - 55 * s
    for d, col, role in _SHAPES:
        pts = [(ox + px * s, oy + py * s) for px, py in _parse(d)]
        if mono:
            if role == "inner":
                continue
            if role == "shield":
                _outline(pdf, pts, mono, max(0.15, size * 0.014))
                continue
            _fill(pdf, pts, mono)
        else:
            _fill(pdf, pts, col)
            if role == "inner":
                _outline(pdf, pts, (71, 85, 105), max(0.08, size * 0.006))
