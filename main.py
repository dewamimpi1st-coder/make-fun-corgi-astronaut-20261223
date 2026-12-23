#!/usr/bin/env python3
"""Zero-G Ramen Rescue: one original picture, drawn entirely by this program.

A cheerful corgi astronaut floats beside a round station window overlooking
Earth, wrestling instant ramen whose noodles refuse to stay in the cup.
Pure standard library: a tiny scanline rasterizer plus a PNG encoder, so the
entry runs anywhere python3 does. Output: $MAKEFUN_OUTPUT_DIR/entry.png
(1024x1024), falling back to ./entry.png for a local run.
"""

import math
import os
import struct
import zlib

SIZE = 1024
SS = 2  # supersample factor; shapes are drawn big, then box-averaged down


def hexcol(text):
    return (int(text[1:3], 16), int(text[3:5], 16), int(text[5:7], 16))


def mix(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


class Canvas:
    def __init__(self, size=SIZE, ss=SS):
        self.size = size
        self.ss = ss
        self.w = size * ss
        self.rows = [bytearray(self.w * 3) for _ in range(self.w)]
        self.clip = None  # optional (cx, cy, r) circle in image coords

    # -- low level ------------------------------------------------------
    def span(self, y, x0, x1, color, alpha=255):
        """Fill one horizontal run on supersampled row y."""
        if y < 0 or y >= self.w:
            return
        if self.clip is not None:
            ccx, ccy, cr = (v * self.ss for v in self.clip)
            dy = y + 0.5 - ccy
            if abs(dy) >= cr:
                return
            dx = math.sqrt(cr * cr - dy * dy)
            x0 = max(x0, ccx - dx)
            x1 = min(x1, ccx + dx)
        x0 = max(0, int(math.floor(x0)))
        x1 = min(self.w - 1, int(math.ceil(x1)))
        if x1 < x0:
            return
        row = self.rows[y]
        if alpha >= 255:
            row[x0 * 3:(x1 + 1) * 3] = bytes(color) * (x1 - x0 + 1)
        else:
            inv = 255 - alpha
            r, g, b = color
            for x in range(x0, x1 + 1):
                i = x * 3
                row[i] = (r * alpha + row[i] * inv) // 255
                row[i + 1] = (g * alpha + row[i + 1] * inv) // 255
                row[i + 2] = (b * alpha + row[i + 2] * inv) // 255

    def poly(self, points, color, alpha=255):
        """Scanline polygon fill; points are in final-image coordinates."""
        pts = [(x * self.ss, y * self.ss) for x, y in points]
        ys = [p[1] for p in pts]
        y_lo = max(0, int(math.floor(min(ys))))
        y_hi = min(self.w - 1, int(math.ceil(max(ys))))
        edges = list(zip(pts, pts[1:] + pts[:1]))
        for y in range(y_lo, y_hi + 1):
            yc = y + 0.5
            nodes = []
            for (ax, ay), (bx, by) in edges:
                if (ay <= yc < by) or (by <= yc < ay):
                    nodes.append(ax + (yc - ay) * (bx - ax) / (by - ay))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self.span(y, nodes[i], nodes[i + 1], color, alpha)

    # -- shapes ---------------------------------------------------------
    def ellipse(self, cx, cy, rx, ry, color, alpha=255, rot=0.0, seg=56):
        cr, sr = math.cos(rot), math.sin(rot)
        pts = []
        for i in range(seg):
            t = 2 * math.pi * i / seg
            ex, ey = rx * math.cos(t), ry * math.sin(t)
            pts.append((cx + ex * cr - ey * sr, cy + ex * sr + ey * cr))
        self.poly(pts, color, alpha)

    def circle(self, cx, cy, r, color, alpha=255):
        self.ellipse(cx, cy, r, r, color, alpha, seg=48)

    def capsule(self, p, q, width, color, alpha=255):
        dx, dy = q[0] - p[0], q[1] - p[1]
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length * width / 2, dx / length * width / 2
        self.poly([(p[0] + nx, p[1] + ny), (q[0] + nx, q[1] + ny),
                   (q[0] - nx, q[1] - ny), (p[0] - nx, p[1] - ny)],
                  color, alpha)
        self.circle(p[0], p[1], width / 2, color, alpha)
        self.circle(q[0], q[1], width / 2, color, alpha)

    def stroke(self, points, width, color, alpha=255):
        for p, q in zip(points, points[1:]):
            self.capsule(p, q, width, color, alpha)

    def arc(self, cx, cy, rx, ry, start, end, width, color, alpha=255,
            rot=0.0):
        steps = max(8, int(abs(end - start) * 28))
        cr, sr = math.cos(rot), math.sin(rot)
        pts = []
        for i in range(steps + 1):
            t = start + (end - start) * i / steps
            ex, ey = rx * math.cos(t), ry * math.sin(t)
            pts.append((cx + ex * cr - ey * sr, cy + ex * sr + ey * cr))
        self.stroke(pts, width, color, alpha)

    def bezier(self, p0, p1, p2, p3, width, color, alpha=255, steps=36):
        pts = []
        for i in range(steps + 1):
            t = i / steps
            u = 1 - t
            x = (u ** 3 * p0[0] + 3 * u * u * t * p1[0]
                 + 3 * u * t * t * p2[0] + t ** 3 * p3[0])
            y = (u ** 3 * p0[1] + 3 * u * u * t * p1[1]
                 + 3 * u * t * t * p2[1] + t ** 3 * p3[1])
            pts.append((x, y))
        self.stroke(pts, width, color, alpha)
        return pts

    def rrect(self, x, y, w, h, r, color, alpha=255, rot=0.0):
        cx, cy = x + w / 2, y + h / 2
        cr, sr = math.cos(rot), math.sin(rot)
        pts = []
        corners = [(x + w - r, y + r, -90), (x + w - r, y + h - r, 0),
                   (x + r, y + h - r, 90), (x + r, y + r, 180)]
        for ccx, ccy, base in corners:
            for i in range(7):
                t = math.radians(base + 90 * i / 6)
                px, py = ccx + r * math.cos(t), ccy + r * math.sin(t)
                dx, dy = px - cx, py - cy
                pts.append((cx + dx * cr - dy * sr, cy + dx * sr + dy * cr))
        self.poly(pts, color, alpha)

    def sparkle(self, cx, cy, r, color, alpha=255):
        pts = []
        for i in range(8):
            t = math.pi * i / 4 - math.pi / 2
            rad = r if i % 2 == 0 else r * 0.28
            pts.append((cx + rad * math.cos(t), cy + rad * math.sin(t)))
        self.poly(pts, color, alpha)

    # -- finish ---------------------------------------------------------
    def downsample(self):
        """Box-average the supersampled rows into final RGB rows."""
        ss, size = self.ss, self.size
        out = []
        for y in range(size):
            src = [self.rows[y * ss + k] for k in range(ss)]
            row = bytearray(size * 3)
            for x in range(size):
                base = x * ss * 3
                for c in range(3):
                    total = 0
                    for srow in src:
                        for k in range(ss):
                            total += srow[base + k * 3 + c]
                    row[x * 3 + c] = total // (ss * ss)
            out.append(bytes(row))
        return out


def write_png(path, rows, size=SIZE):
    raw = b"".join(b"\x00" + row for row in rows)

    def chunk(kind, data):
        body = kind + data
        return (struct.pack(">I", len(data)) + body
                + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(png)
    os.chmod(path, 0o644)
    return len(png)


# Palette: warm corgi and ramen against a teal cabin and deep space.
WALL_TOP = hexcol("#1a4258")
WALL_BOT = hexcol("#0e2438")
WALL_LINE = hexcol("#0a1a2a")
METAL = hexcol("#9fc3d4")
METAL_DARK = hexcol("#33566b")
METAL_DEEP = hexcol("#1d3547")
SPACE = hexcol("#060f28")
STAR = hexcol("#eaf4ff")
EARTH = hexcol("#2f83dc")
EARTH_DEEP = hexcol("#1b5cb4")
LAND = hexcol("#5cb96e")
LAND_DRY = hexcol("#a9c46a")
CLOUD = hexcol("#ffffff")
ORANGE = hexcol("#eda04a")
ORANGE_DARK = hexcol("#cf742c")
CREAM = hexcol("#fff4e2")
PINK = hexcol("#f6a8a8")
INK = hexcol("#2b1c14")
SUIT = hexcol("#f5f8fb")
SUIT_SHADE = hexcol("#c3d3e0")
ACCENT = hexcol("#e05252")
TEAL = hexcol("#2fb3a6")
YELLOW = hexcol("#ffd94d")
BROTH = hexcol("#f8c96e")
NOODLE = hexcol("#ffe08a")
NOODLE_EDGE = hexcol("#dd9435")
CUP_RED = hexcol("#d93a35")
WOOD = hexcol("#8a5a33")
WOOD_DARK = hexcol("#6d4423")

# Tiny 5x7 bitmap font, only the letters this picture needs.
FONT = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "G": ("01110", "10001", "10000", "10111", "10001", "10001", "01111"),
    "I": ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    "!": ("00100", "00100", "00100", "00100", "00100", "00000", "00100"),
    "-": ("00000", "00000", "00000", "01110", "00000", "00000", "00000"),
    " ": ("00000",) * 7,
}


def draw_text(cv, text, cx, cy, px, color, alpha=255):
    """Centred bitmap text; px is the size of one font pixel."""
    width = len(text) * 6 * px - px
    x = cx - width / 2
    y = cy - 3.5 * px
    for ch in text:
        glyph = FONT.get(ch, FONT[" "])
        for gy, line in enumerate(glyph):
            for gx, bit in enumerate(line):
                if bit == "1":
                    cv.rrect(x + gx * px, y + gy * px, px * 1.04, px * 1.04,
                             px * 0.32, color, alpha)
        x += 6 * px


def seeded_points(count, seed, box):
    """Deterministic pseudo-random points (same picture every run)."""
    state = seed
    pts = []
    x0, y0, x1, y1 = box
    for _ in range(count):
        state = (state * 1103515245 + 12345) % (2 ** 31)
        fx = state / 2 ** 31
        state = (state * 1103515245 + 12345) % (2 ** 31)
        fy = state / 2 ** 31
        pts.append((x0 + fx * (x1 - x0), y0 + fy * (y1 - y0)))
    return pts


def draw_cabin(cv):
    # Wall: vertical gradient, panel seams, rivets, a pipe and a plaque.
    for y in range(SIZE):
        color = mix(WALL_TOP, WALL_BOT, y / SIZE)
        cv.span(y * SS, 0, cv.w - 1, color)
        cv.span(y * SS + 1, 0, cv.w - 1, color)
    for x in (86, 938):
        cv.capsule((x, 0), (x, SIZE), 5, WALL_LINE, 150)
    cv.capsule((0, 918), (SIZE, 918), 5, WALL_LINE, 150)
    for x, y in seeded_points(26, 7, (30, 30, 994, 994)):
        if math.hypot(x - 655, y - 415) > 385:
            cv.circle(x, y, 5, METAL_DARK)
            cv.circle(x - 1.5, y - 1.5, 2, METAL)
    # Pipe along the top-left with an elbow joint and a valve wheel.
    cv.capsule((-10, 64), (150, 64), 34, METAL_DARK)
    cv.capsule((-10, 56), (150, 56), 10, METAL)
    cv.capsule((150, 64), (150, 168), 34, METAL_DARK)
    cv.circle(150, 64, 24, METAL_DEEP)
    cv.circle(150, 64, 15, METAL)
    cv.arc(150, 196, 30, 30, 0, 2 * math.pi, 9, ACCENT)
    for ang in (0.4, 2.5, 4.6):
        cv.capsule((150, 196),
                   (150 + 28 * math.cos(ang), 196 + 28 * math.sin(ang)),
                   8, ACCENT)
    # Little status lights under the pipe.
    for i, col in enumerate((ACCENT, YELLOW, TEAL)):
        cv.circle(64 + i * 44, 124, 11, METAL_DEEP)
        cv.circle(64 + i * 44, 124, 7, col)
    # Wall plaque along the bottom edge, clear of the kicking boots.
    cv.rrect(64, 934, 238, 64, 14, METAL_DEEP)
    cv.rrect(72, 942, 222, 48, 10, hexcol("#f2e7c9"))
    draw_text(cv, "ZERO-G", 183, 966, 6, hexcol("#8a4b1f"))


def draw_window(cv):
    cx, cy = 655, 415
    # Frame: layered rings, bolts, a warm rim light on the lower edge.
    cv.circle(cx, cy, 362, METAL_DEEP)
    cv.circle(cx, cy, 348, METAL)
    cv.circle(cx, cy, 330, METAL_DARK)
    cv.circle(cx, cy, 318, SPACE)
    cv.arc(cx, cy, 341, 341, math.radians(18), math.radians(150), 7,
           hexcol("#ffd9a0"), 170)
    cv.arc(cx, cy, 341, 341, math.radians(195), math.radians(320), 7,
           hexcol("#e8f6ff"), 200)
    for i in range(12):
        t = 2 * math.pi * i / 12 + 0.26
        bx, by = cx + 339 * math.cos(t), cy + 339 * math.sin(t)
        cv.circle(bx, by, 10, METAL_DEEP)
        cv.circle(bx - 3, by - 3, 4, hexcol("#e8f6ff"))
    # Everything beyond the glass is clipped to the inner circle.
    cv.clip = (cx, cy, 318)
    for i, (x, y) in enumerate(seeded_points(90, 42, (345, 105, 965, 725))):
        if math.hypot(x - cx, y - cy) < 305:
            r = 1.6 + (i % 4) * 0.9
            cv.circle(x, y, r, STAR, 120 + (i % 5) * 30)
    cv.sparkle(505, 205, 17, STAR, 220)
    cv.sparkle(905, 300, 13, STAR, 200)
    # Small moon near the top of the glass.
    cv.circle(762, 178, 32, hexcol("#e9e4d2"))
    cv.circle(751, 168, 8, hexcol("#cfc8ae"))
    cv.circle(775, 192, 6, hexcol("#cfc8ae"))
    cv.circle(768, 158, 5, hexcol("#d9d2ba"))
    cv.arc(762, 178, 32, 32, math.radians(60), math.radians(200), 5,
           hexcol("#fffaf0"), 160)
    draw_earth(cv)
    # Glass sheen over everything in the window.
    cv.ellipse(540, 240, 150, 62, CLOUD, 26, rot=-0.62)
    cv.ellipse(505, 205, 74, 26, CLOUD, 34, rot=-0.62)
    cv.clip = None


def draw_earth(cv):
    # Planet limb sweeping across the lower window.
    ex, ey, er = 830, 845, 478
    cv.circle(ex, ey, er + 14, hexcol("#7fd0ff"), 90)   # atmosphere halo
    cv.circle(ex, ey, er, EARTH)
    cv.circle(ex - 150, ey - 210, 300, EARTH_DEEP, 110)  # night-side shade
    # Continents: blobby overlapping ellipses clipped by eye to the limb.
    land = [(655, 535, 72, 40, -0.4), (745, 590, 92, 50, 0.25),
            (862, 512, 68, 36, 0.5), (925, 612, 82, 46, -0.2),
            (705, 672, 62, 35, 0.15), (840, 705, 74, 40, -0.45),
            (600, 618, 40, 26, 0.6), (952, 482, 42, 24, 0.3)]
    for i, (x, y, rx, ry, rot) in enumerate(land):
        cv.ellipse(x, y, rx, ry, LAND if i % 3 else LAND_DRY, 235, rot=rot)
        cv.ellipse(x - rx * 0.3, y - ry * 0.35, rx * 0.45, ry * 0.5,
                   LAND, 200, rot=rot + 0.4)
    # Cloud swirls.
    clouds = [(640, 478, 84, 18, -0.25), (805, 552, 104, 21, 0.12),
              (915, 662, 84, 18, -0.3), (690, 732, 98, 20, 0.2),
              (868, 442, 64, 15, 0.35), (575, 590, 54, 13, 0.4)]
    for x, y, rx, ry, rot in clouds:
        cv.ellipse(x, y, rx, ry, CLOUD, 205, rot=rot)
        cv.ellipse(x + rx * 0.35, y - ry * 0.7, rx * 0.5, ry * 0.8,
                   CLOUD, 180, rot=rot)
    # Bright limb where the sun catches the atmosphere.
    cv.arc(ex, ey, er - 4, er - 4, math.radians(196), math.radians(292),
           9, hexcol("#bfeaff"), 230)


OUTLINE = hexcol("#12303f")


def limb(cv, points, width, color):
    """A suit limb with a soft outline, drawn as joined capsules."""
    cv.stroke(points, width + 13, OUTLINE, 235)
    cv.stroke(points, width, color)
    cv.stroke([(x - width * 0.18, y - width * 0.16) for x, y in points],
              width * 0.34, CLOUD, 90)


def paw(cv, cx, cy, r, rot=0.0):
    cv.ellipse(cx, cy, r + 6, r * 0.92 + 6, OUTLINE, 235, rot=rot)
    cv.ellipse(cx, cy, r, r * 0.92, ORANGE, rot=rot)
    cv.ellipse(cx + r * 0.12, cy + r * 0.22, r * 0.55, r * 0.42, CREAM,
               rot=rot)
    for dx in (-0.42, 0.0, 0.42):
        cv.capsule((cx + dx * r, cy - r * 0.78),
                   (cx + dx * r * 1.05, cy - r * 0.42), 5, ORANGE_DARK, 200)


def draw_corgi_body(cv):
    # Fluffy tail peeking out low on the left.
    cv.ellipse(192, 772, 76, 50, OUTLINE, 235, rot=0.55)
    cv.ellipse(192, 772, 68, 43, ORANGE, rot=0.55)
    cv.ellipse(166, 792, 40, 26, CREAM, rot=0.55)
    # Backpack with antenna and a blinking tip.
    cv.rrect(138, 462, 158, 252, 42, OUTLINE, 235, rot=0.14)
    cv.rrect(146, 470, 142, 236, 38, TEAL, rot=0.14)
    cv.rrect(166, 512, 102, 66, 16, hexcol("#1f8a7f"), rot=0.14)
    cv.rrect(166, 600, 102, 52, 16, hexcol("#1f8a7f"), rot=0.14)
    cv.capsule((196, 478), (150, 348), 10, METAL)
    cv.circle(148, 336, 17, OUTLINE, 235)
    cv.circle(148, 336, 12, ACCENT)
    cv.circle(143, 331, 4, CLOUD)
    # Kicking suit legs and chunky boots.
    limb(cv, [(345, 782), (272, 862)], 88, SUIT_SHADE)
    limb(cv, [(492, 792), (586, 862)], 88, SUIT)
    cv.ellipse(248, 886, 62, 40, OUTLINE, 235, rot=0.5)
    cv.ellipse(248, 886, 54, 33, ACCENT, rot=0.5)
    cv.ellipse(232, 872, 30, 15, hexcol("#f28b82"), rot=0.5)
    cv.ellipse(626, 892, 62, 40, OUTLINE, 235, rot=-0.3)
    cv.ellipse(626, 892, 54, 33, ACCENT, rot=-0.3)
    cv.ellipse(608, 878, 30, 15, hexcol("#f28b82"), rot=-0.3)
    # Round little suit body, slightly too small for the belly.
    cv.ellipse(408, 668, 206, 186, OUTLINE, 240, rot=-0.10)
    cv.ellipse(408, 668, 196, 176, SUIT, rot=-0.10)
    cv.ellipse(330, 590, 110, 92, CLOUD, 120, rot=-0.35)
    cv.ellipse(428, 722, 128, 112, hexcol("#eef3f8"), rot=-0.08)
    cv.arc(428, 722, 128, 112, math.radians(15), math.radians(165), 6,
           SUIT_SHADE, 200, rot=-0.08)
    # Belt and buckle.
    cv.capsule((258, 758), (566, 716), 34, ACCENT)
    cv.rrect(392, 712, 58, 42, 10, YELLOW, rot=-0.10)
    cv.rrect(406, 722, 30, 22, 6, hexcol("#c79a1d"), rot=-0.10)
    # Chest control panel with buttons and a tiny heartbeat screen.
    cv.rrect(318, 614, 164, 104, 20, OUTLINE, 235, rot=-0.06)
    cv.rrect(326, 622, 148, 88, 16, SUIT_SHADE, rot=-0.06)
    cv.rrect(340, 634, 78, 40, 9, hexcol("#10333b"), rot=-0.06)
    cv.stroke([(348, 656), (364, 656), (372, 642), (382, 666), (390, 656),
               (410, 656)], 5, TEAL)
    for i, col in enumerate((ACCENT, YELLOW, TEAL)):
        cv.circle(446, 640 + i * 28, 10, col)
        cv.circle(442, 636 + i * 28, 4, CLOUD, 200)
    for i in range(3):
        cv.rrect(342 + i * 34, 686, 24, 12, 5, METAL_DARK, rot=-0.06)
    # Mission patch on the other side of the chest: tiny Earth, one star.
    cv.circle(268, 612, 34, OUTLINE, 235)
    cv.circle(268, 612, 28, EARTH)
    cv.ellipse(257, 605, 15, 9, LAND, rot=-0.4)
    cv.ellipse(281, 622, 11, 7, LAND_DRY, rot=0.3)
    cv.sparkle(286, 596, 9, YELLOW)
    # Arms reaching for the ramen: one high with chopsticks, one to the cup.
    limb(cv, [(532, 626), (612, 574)], 82, SUIT)
    limb(cv, [(528, 736), (612, 734)], 78, SUIT_SHADE)


def draw_corgi_head(cv):
    # Big ears first, then the round head over them.
    for cx, cy, rot in ((258, 228, -0.40), (522, 218, 0.44)):
        cv.ellipse(cx, cy, 68, 124, OUTLINE, 240, rot=rot)
        cv.ellipse(cx, cy, 59, 115, ORANGE, rot=rot)
        cv.ellipse(cx, cy + 16, 34, 82, PINK, rot=rot)
        cv.ellipse(cx, cy + 34, 20, 52, hexcol("#f9c6c6"), rot=rot)
    cv.ellipse(392, 378, 196, 172, OUTLINE, 240, rot=-0.05)
    cv.ellipse(392, 378, 187, 163, ORANGE, rot=-0.05)
    cv.ellipse(300, 300, 105, 78, hexcol("#f7b96a"), 150, rot=-0.4)
    # White blaze and muzzle.
    cv.ellipse(416, 392, 64, 138, CREAM, rot=0.04)
    cv.ellipse(430, 462, 112, 76, CREAM, rot=-0.04)
    cv.ellipse(292, 470, 66, 52, CREAM, 235, rot=0.3)
    cv.ellipse(548, 448, 58, 46, CREAM, 235, rot=-0.3)
    # Blush and freckles.
    cv.ellipse(282, 438, 40, 24, PINK, 165, rot=0.25)
    cv.ellipse(556, 420, 36, 22, PINK, 165, rot=-0.25)
    for x, y in ((356, 452), (374, 462), (492, 448), (508, 458)):
        cv.circle(x, y, 4, ORANGE_DARK, 190)
    # Eyes glancing sideways at the escaping noodle, brows up in delight.
    cv.arc(338, 318, 40, 26, math.radians(195), math.radians(335), 10,
           ORANGE_DARK)
    cv.arc(478, 306, 40, 26, math.radians(205), math.radians(345), 10,
           ORANGE_DARK)
    for cx, cy in ((348, 368), (480, 356)):
        cv.ellipse(cx, cy, 30, 39, CLOUD)
        cv.ellipse(cx + 12, cy + 3, 21, 30, INK)
        cv.circle(cx + 19, cy - 10, 8, CLOUD)
        cv.circle(cx + 2, cy + 12, 4, CLOUD, 220)
    # Nose, open slurping mouth, tongue and one hopeful tooth.
    cv.ellipse(458, 438, 37, 27, INK)
    cv.ellipse(446, 428, 15, 9, hexcol("#7a5a4a"))
    cv.ellipse(442, 502, 58, 42, hexcol("#7c2d2d"))
    cv.ellipse(442, 522, 42, 25, hexcol("#f28ba0"))
    cv.capsule((442, 502), (442, 536), 5, hexcol("#d96b84"))
    cv.arc(386, 478, 34, 26, math.radians(20), math.radians(120), 8, INK)
    cv.arc(502, 468, 32, 24, math.radians(55), math.radians(160), 8, INK)
    # Glass helmet bubble over the whole head, collar at the neck.
    cv.ellipse(394, 366, 266, 248, hexcol("#bfe6ff"), 30)
    cv.arc(394, 366, 262, 244, 0, 2 * math.pi, 11, hexcol("#dff3ff"), 215)
    cv.arc(394, 366, 262, 244, math.radians(150), math.radians(245), 15,
           CLOUD, 235)
    cv.arc(394, 366, 238, 220, math.radians(168), math.radians(228), 9,
           CLOUD, 150)
    # Collar: a curved metal band where the bubble meets the suit.
    cv.arc(408, 568, 138, 52, math.radians(-8), math.radians(188), 30,
           OUTLINE, 235)
    cv.arc(408, 568, 138, 52, math.radians(-8), math.radians(188), 21,
           METAL)
    cv.arc(408, 562, 138, 52, math.radians(18), math.radians(162), 7,
           hexcol("#e8f6ff"), 200)
    for i in range(5):
        t = math.radians(30 + i * 30)
        cv.circle(408 + 138 * math.cos(t), 568 + 52 * math.sin(t), 6,
                  METAL_DEEP)



def noodle(cv, p0, p1, p2, p3, width=13):
    """One wavy noodle strand: darker edge under a pale centre."""
    cv.bezier(p0, p1, p2, p3, width + 5, NOODLE_EDGE)
    cv.bezier(p0, p1, p2, p3, width, NOODLE)


def draw_ramen(cv):
    # The cup, tilted as it drifts, held by the lower paw.
    cup = [(638, 622), (828, 622), (792, 796), (676, 796)]
    cv.poly([(x, y + 8) for x, y in cup], OUTLINE, 235)
    cv.poly(cup, CUP_RED)
    cv.poly([(652, 682), (814, 682), (802, 752), (664, 752)], CREAM)
    cv.poly([(652, 682), (814, 682), (810, 700), (656, 700)], YELLOW)
    draw_text(cv, "RAMEN", 735, 726, 4.6, CUP_RED)
    cv.ellipse(733, 622, 100, 29, OUTLINE, 235)
    cv.ellipse(733, 618, 94, 25, CREAM)
    cv.ellipse(733, 619, 82, 20, BROTH)
    for x, y, r in ((688, 614, 9), (724, 624, 7), (766, 612, 8),
                    (796, 620, 6)):
        cv.circle(x, y, r, hexcol("#ffe9b8"))
    # A green-onion sprinkle that is already escaping.
    for x, y in ((700, 618), (748, 626), (782, 616)):
        cv.arc(x, y, 8, 6, 0, 2 * math.pi, 5, hexcol("#4da653"))
    paw(cv, 622, 740, 40, rot=0.3)
    # Noodle bundle rising from the cup to the chopstick tips.
    noodle(cv, (706, 618), (664, 540), (742, 512), (750, 458))
    noodle(cv, (734, 622), (712, 528), (786, 520), (762, 466))
    noodle(cv, (764, 618), (800, 548), (716, 500), (756, 460), 11)
    noodle(cv, (690, 620), (640, 566), (700, 492), (744, 464), 10)
    # The heroic slurp: one long strand loops through the air to the mouth.
    noodle(cv, (752, 458), (668, 392), (612, 470), (556, 438), 12)
    cv.arc(590, 438, 44, 30, 0, 2 * math.pi, 17, NOODLE_EDGE)
    cv.arc(590, 438, 44, 30, 0, 2 * math.pi, 12, NOODLE)
    noodle(cv, (556, 452), (520, 486), (492, 470), (468, 492), 12)
    # A stray strand has landed on top of the helmet. Nobody knows how.
    noodle(cv, (296, 146), (356, 104), (420, 168), (486, 128), 11)
    cv.circle(500, 140, 10, BROTH)
    cv.circle(496, 136, 4, CLOUD, 220)
    # Chopsticks over the noodles so the grip reads at a glance.
    cv.capsule((610, 596), (758, 446), 16, WOOD_DARK)
    cv.capsule((610, 596), (758, 446), 10, WOOD)
    cv.capsule((630, 612), (780, 484), 16, WOOD_DARK)
    cv.capsule((630, 612), (780, 484), 10, WOOD)
    paw(cv, 626, 584, 45, rot=-0.25)


def draw_floaters(cv):
    # Escaping chopstick, top-right, with motion ticks.
    cv.capsule((848, 222), (952, 148), 14, WOOD_DARK)
    cv.capsule((848, 222), (952, 148), 9, WOOD)
    for i in range(3):
        cv.capsule((820 - i * 6, 252 + i * 26), (858 - i * 6, 228 + i * 26),
                   7, STAR, 170)
    # Floating broth sphere, one noodle draped over its top.
    cv.circle(806, 322, 30, BROTH, 235)
    cv.circle(806, 322, 30, hexcol("#fff0c4"), 70)
    cv.circle(794, 308, 10, CLOUD, 235)
    noodle(cv, (768, 306), (792, 278), (826, 282), (842, 312), 9)
    # Halved egg, yolk first.
    cv.ellipse(872, 438, 52, 40, OUTLINE, 220, rot=-0.5)
    cv.ellipse(872, 438, 46, 34, CLOUD, rot=-0.5)
    cv.circle(880, 432, 21, hexcol("#ffb52e"))
    cv.circle(872, 424, 7, hexcol("#ffd97a"))
    # Narutomaki slice with its pink swirl.
    cv.circle(896, 552, 40, OUTLINE, 220)
    cv.circle(896, 552, 34, CLOUD)
    for r in (24, 16, 8):
        cv.arc(896, 552, r, r, math.radians(20), math.radians(320), 7,
               hexcol("#f28bb4"))
    # Broth droplets and onion rings drifting everywhere.
    drops = [(612, 330, 11), (676, 402, 8), (852, 640, 10), (560, 640, 8),
             (910, 360, 8), (640, 828, 9), (330, 130, 8), (150, 560, 9)]
    for x, y, r in drops:
        cv.circle(x, y, r, BROTH, 230)
        cv.circle(x - r * 0.35, y - r * 0.35, r * 0.36, CLOUD, 235)
    for x, y in ((716, 372), (596, 548), (936, 680), (212, 300)):
        cv.arc(x, y, 13, 13, 0, 2 * math.pi, 7, hexcol("#4da653"))
    # Sparkles and little motion arcs around the kicking boots.
    cv.sparkle(150, 240, 20, YELLOW)
    cv.sparkle(940, 820, 22, YELLOW)
    cv.sparkle(120, 700, 15, STAR, 220)
    cv.arc(250, 886, 92, 62, math.radians(120), math.radians(215), 8,
           STAR, 180)
    cv.arc(626, 892, 92, 62, math.radians(-40), math.radians(45), 8,
           STAR, 180)
    # Comic slurp, because the moment deserves a sound effect.
    draw_text(cv, "SLURP!", 672, 262, 8, OUTLINE)
    draw_text(cv, "SLURP!", 667, 257, 8, YELLOW)
    # A spoon that has given up and drifted to the bottom-right corner.
    cv.capsule((838, 918), (912, 852), 13, METAL_DARK)
    cv.capsule((838, 918), (912, 852), 8, METAL)
    cv.ellipse(928, 838, 30, 21, METAL_DARK, rot=-0.72)
    cv.ellipse(928, 838, 24, 16, hexcol("#dceef7"), rot=-0.72)
    cv.circle(806, 946, 9, BROTH, 230)
    cv.circle(803, 943, 3, CLOUD, 235)


def render():
    cv = Canvas()
    draw_cabin(cv)
    draw_window(cv)
    draw_corgi_body(cv)
    draw_corgi_head(cv)
    draw_ramen(cv)
    draw_floaters(cv)
    return cv.downsample()


def main():
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "."
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "entry.png")
    size = write_png(path, render())
    print(f"wrote {path} ({size} bytes, {SIZE}x{SIZE})")


if __name__ == "__main__":
    main()
