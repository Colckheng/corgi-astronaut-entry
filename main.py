#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Corgi Astronaut Slurping Ramen in Zero Gravity
================================================
A pure-standard-library vector-style illustration.  Every shape (gradients,
ellipses, polygons, thick strokes, bezier ribbons, glows) is rasterised by a
small hand-written scanline engine onto a 2x supersampled planar RGB canvas
(2048x2048), box-downsampled to 1024x1024 and encoded as a PNG using zlib and
struct only.

Output: one 1024x1024 PNG written to
    $MAKEFUN_OUTPUT_DIR/entry.png   (if MAKEFUN_OUTPUT_DIR is set)
    /output/entry.png               (otherwise)
"""

import math
import os
import struct
import time
import zlib

# ---------------------------------------------------------------------------
# Canvas (planar RGB, 2x supersampled)
# ---------------------------------------------------------------------------
DESIGN = 1024
SS = 2
W = DESIGN * SS
H = DESIGN * SS
N = W * H

R = bytearray(N)
G = bytearray(N)
B = bytearray(N)

_PX = [bytes([i]) for i in range(256)]
_LUTS = {}


def _hex(h):
    h = h.lstrip('#')
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _parse(color, alpha=None):
    if len(color) == 4:
        rgb = (color[0], color[1], color[2])
        a = color[3]
        if alpha is not None:
            a = a * alpha // 255
    else:
        rgb = color
        a = 255 if alpha is None else alpha
    return rgb, a


def _make_luts(rgb, a):
    key = (rgb[0], rgb[1], rgb[2], a)
    v = _LUTS.get(key)
    if v is None:
        inv = 255 - a
        r, g, b = rgb
        tr = bytes((x * inv + r * a + 127) // 255 for x in range(256))
        tg = bytes((x * inv + g * a + 127) // 255 for x in range(256))
        tb = bytes((x * inv + b * a + 127) // 255 for x in range(256))
        v = (tr, tg, tb)
        _LUTS[key] = v
    return v


def _span(y, x0, x1, rgb, a, luts=None):
    """Paint device row y, columns x0..x1 inclusive."""
    if x0 < 0:
        x0 = 0
    if x1 >= W:
        x1 = W - 1
    if x0 > x1 or y < 0 or y >= H:
        return
    o = y * W + x0
    n = x1 - x0 + 1
    if a >= 255:
        R[o:o + n] = _PX[rgb[0]] * n
        G[o:o + n] = _PX[rgb[1]] * n
        B[o:o + n] = _PX[rgb[2]] * n
    else:
        if luts is None:
            luts = _make_luts(rgb, a)
        R[o:o + n] = R[o:o + n].translate(luts[0])
        G[o:o + n] = G[o:o + n].translate(luts[1])
        B[o:o + n] = B[o:o + n].translate(luts[2])


def _clip_x(clip, y):
    """Horizontal device pixel range allowed by a design-space circle clip."""
    if clip is None:
        return None
    cx, cy, r = clip
    cxd = cx * SS
    cyd = cy * SS
    rd = r * SS
    dy = y + 0.5 - cyd
    if dy <= -rd or dy >= rd:
        return None
    half = math.sqrt(rd * rd - dy * dy)
    return (int(math.ceil(cxd - half - 0.5)), int(math.floor(cxd + half - 0.5)))


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------
def rot_pt(cx, cy, lx, ly, deg):
    t = math.radians(deg)
    c = math.cos(t)
    s = math.sin(t)
    return (cx + lx * c - ly * s, cy + lx * s + ly * c)


def rrect_pts(cx, cy, w, h, r, rot=0.0, n=6):
    t = math.radians(rot)
    c = math.cos(t)
    s = math.sin(t)
    hw = max(0.0, w / 2.0 - r)
    hh = max(0.0, h / 2.0 - r)
    pts = []
    for (ox, oy, a0) in ((hw, hh, 0), (-hw, hh, 90), (-hw, -hh, 180), (hw, -hh, 270)):
        for i in range(n + 1):
            ang = math.radians(a0 + 90.0 * i / n)
            x = ox + r * math.cos(ang)
            y = oy + r * math.sin(ang)
            pts.append((cx + x * c - y * s, cy + x * s + y * c))
    return pts


def arc_pts(cx, cy, r, a0, a1, n=24):
    pts = []
    for i in range(n + 1):
        a = math.radians(a0 + (a1 - a0) * i / n)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def spiral_pts(cx, cy, r0, r1, a0, a1, n=36):
    pts = []
    for i in range(n + 1):
        t = i / n
        a = math.radians(a0 + (a1 - a0) * t)
        r = r0 + (r1 - r0) * t
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def bez_pts(p0, p1, p2, p3, n=28):
    out = []
    for i in range(n + 1):
        t = i / n
        mt = 1.0 - t
        a = mt * mt * mt
        b = 3 * mt * mt * t
        c = 3 * mt * t * t
        d = t * t * t
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
                    a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return out


def quad_pts(p0, p1, p2, n=20):
    out = []
    for i in range(n + 1):
        t = i / n
        mt = 1.0 - t
        out.append((mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0],
                    mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1]))
    return out


def wavy(p0, p1, amp, waves, phase=0.0, n=40, taper=0.0):
    x0, y0 = p0
    x1, y1 = p1
    dx = x1 - x0
    dy = y1 - y0
    l = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / l, dx / l
    pts = []
    for i in range(n + 1):
        t = i / n
        s = math.sin(2 * math.pi * waves * t + phase) * amp * (1.0 - taper * t)
        pts.append((x0 + dx * t + nx * s, y0 + dy * t + ny * s))
    return pts


def wavy_on(base, amp, waves, phase=0.0, taper=0.0):
    """Wiggle an existing polyline sideways (by arc-length parameter)."""
    n = len(base)
    L = [0.0]
    for i in range(1, n):
        L.append(L[-1] + math.hypot(base[i][0] - base[i - 1][0], base[i][1] - base[i - 1][1]))
    total = L[-1] or 1.0
    out = []
    for i, (x, y) in enumerate(base):
        if i == 0:
            dx, dy = base[1][0] - base[0][0], base[1][1] - base[0][1]
        elif i == n - 1:
            dx, dy = base[-1][0] - base[-2][0], base[-1][1] - base[-2][1]
        else:
            dx, dy = base[i + 1][0] - base[i - 1][0], base[i + 1][1] - base[i - 1][1]
        l = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / l, dx / l
        t = L[i] / total
        s = math.sin(2 * math.pi * waves * t + phase) * amp * (1.0 - taper * abs(2.0 * t - 1.0))
        out.append((x + nx * s, y + ny * s))
    return out


# ---------------------------------------------------------------------------
# Rasterisation primitives (all public coordinates in 1024-design space)
# ---------------------------------------------------------------------------
def ellipse(cx, cy, rx, ry, color, rot=0.0, clip=None):
    if rx <= 0 or ry <= 0:
        return
    rgb, a = _parse(color)
    luts = None if a >= 255 else _make_luts(rgb, a)
    cxd = cx * SS
    cyd = cy * SS
    rxd = rx * SS
    ryd = ry * SS
    if rot == 0.0:
        y0 = max(0, int(math.floor(cyd - ryd)))
        y1 = min(H - 1, int(math.ceil(cyd + ryd)))
        inv = 1.0 / ryd
        for y in range(y0, y1 + 1):
            dy = (y + 0.5 - cyd) * inv
            if dy <= -1.0 or dy >= 1.0:
                continue
            half = rxd * math.sqrt(1.0 - dy * dy)
            x0 = int(math.ceil(cxd - half - 0.5))
            x1 = int(math.floor(cxd + half - 0.5))
            if clip is not None:
                cs = _clip_x(clip, y)
                if cs is None:
                    continue
                if x0 < cs[0]:
                    x0 = cs[0]
                if x1 > cs[1]:
                    x1 = cs[1]
            if x0 <= x1:
                _span(y, x0, x1, rgb, a, luts)
        return
    th = math.radians(rot)
    c = math.cos(th)
    s = math.sin(th)
    invx = 1.0 / (rxd * rxd)
    invy = 1.0 / (ryd * ryd)
    A = c * c * invx + s * s * invy
    Bf = 2.0 * c * s * (invx - invy)
    Cf = s * s * invx + c * c * invy
    yext = math.sqrt((rxd * s) ** 2 + (ryd * c) ** 2)
    y0 = max(0, int(math.floor(cyd - yext)))
    y1 = min(H - 1, int(math.ceil(cyd + yext)))
    for y in range(y0, y1 + 1):
        dy = y + 0.5 - cyd
        Bq = Bf * dy
        Cq = Cf * dy * dy - 1.0
        disc = Bq * Bq - 4.0 * A * Cq
        if disc <= 0.0:
            continue
        sq = math.sqrt(disc)
        xa = (-Bq - sq) / (2.0 * A) + cxd
        xb = (-Bq + sq) / (2.0 * A) + cxd
        x0 = int(math.ceil(xa - 0.5))
        x1 = int(math.floor(xb - 0.5))
        if clip is not None:
            cs = _clip_x(clip, y)
            if cs is None:
                continue
            if x0 < cs[0]:
                x0 = cs[0]
            if x1 > cs[1]:
                x1 = cs[1]
        if x0 <= x1:
            _span(y, x0, x1, rgb, a, luts)


def circle(cx, cy, r, color, clip=None):
    ellipse(cx, cy, r, r, color, 0.0, clip)


def poly(pts, color, clip=None):
    n = len(pts)
    if n < 3:
        return
    rgb, a = _parse(color)
    luts = None if a >= 255 else _make_luts(rgb, a)
    dpts = [(p[0] * SS, p[1] * SS) for p in pts]
    ys = [p[1] for p in dpts]
    y0 = max(0, int(math.floor(min(ys) - 0.5)))
    y1 = min(H - 1, int(math.ceil(max(ys) + 0.5)))
    edges = []
    for i in range(n):
        ax, ay = dpts[i]
        bx, by = dpts[(i + 1) % n]
        if ay == by:
            continue
        if ay > by:
            ax, ay, bx, by = bx, by, ax, ay
        edges.append((ay, by, ax, (bx - ax) / (by - ay)))
    for y in range(y0, y1 + 1):
        yc = y + 0.5
        xs = [ex + (yc - ay) * es for (ay, by, ex, es) in edges if ay <= yc < by]
        if len(xs) < 2:
            continue
        xs.sort()
        cs = _clip_x(clip, y) if clip is not None else None
        if clip is not None and cs is None:
            continue
        for k in range(0, len(xs) - 1, 2):
            xa = xs[k]
            xb = xs[k + 1]
            x0 = int(math.ceil(xa - 0.5))
            x1 = int(math.ceil(xb - 0.5)) - 1
            if clip is not None:
                if x0 < cs[0]:
                    x0 = cs[0]
                if x1 > cs[1]:
                    x1 = cs[1]
            if x0 <= x1:
                _span(y, x0, x1, rgb, a, luts)


def rrect(cx, cy, w, h, r, color, rot=0.0, clip=None):
    poly(rrect_pts(cx, cy, w, h, r, rot), color, clip)


def rrect_stroke(cx, cy, w, h, r, width, color, rot=0.0, clip=None):
    ribbon(rrect_pts(cx, cy, w, h, r, rot, n=8), width, color, closed=True, clip=clip)


def _stamp(cxd, cyd, rad, rgb, a, luts):
    y0 = int(math.floor(cyd - rad))
    y1 = int(math.ceil(cyd + rad))
    if y0 < 0:
        y0 = 0
    if y1 >= H:
        y1 = H - 1
    r2 = rad * rad
    for y in range(y0, y1 + 1):
        dy = y + 0.5 - cyd
        rem = r2 - dy * dy
        if rem <= 0.0:
            continue
        half = math.sqrt(rem)
        x0 = int(math.ceil(cxd - half - 0.5))
        x1 = int(math.floor(cxd + half - 0.5))
        _span(y, x0, x1, rgb, a, luts)


def ribbon(pts, width, color, closed=False, clip=None, round_ends=False):
    """Variable-join strip polygon (works for translucent colours)."""
    n = len(pts)
    if n < 2:
        if n == 1:
            rgb, a = _parse(color)
            circle(pts[0][0], pts[0][1], width / 2.0, color, clip)
        return
    hw = width / 2.0
    segn = []
    for i in range(n - 1):
        dx = pts[i + 1][0] - pts[i][0]
        dy = pts[i + 1][1] - pts[i][1]
        l = math.hypot(dx, dy)
        if l < 1e-9:
            segn.append((0.0, 0.0))
        else:
            segn.append((-dy / l, dx / l))
    left = []
    right = []
    for i in range(n):
        if i == 0:
            if closed:
                n1, n2 = segn[-1], segn[0]
            else:
                n1 = n2 = segn[0]
        elif i == n - 1:
            if closed:
                n1, n2 = segn[-1], segn[0]
            else:
                n1 = n2 = segn[-1]
        else:
            n1, n2 = segn[i - 1], segn[i]
        mx = n1[0] + n2[0]
        my = n1[1] + n2[1]
        ml = math.hypot(mx, my)
        if ml < 1e-6:
            mx, my, sc = n1[0], n1[1], 1.0
        else:
            mx /= ml
            my /= ml
            d = mx * n1[0] + my * n1[1]
            sc = 1.0 / max(d, 0.4)
        ox = mx * hw * sc
        oy = my * hw * sc
        left.append((pts[i][0] + ox, pts[i][1] + oy))
        right.append((pts[i][0] - ox, pts[i][1] - oy))
    poly(left + right[::-1], color, clip)
    if round_ends and not closed:
        circle(pts[0][0], pts[0][1], hw, color, clip)
        circle(pts[-1][0], pts[-1][1], hw, color, clip)


def stroke(pts, width, color, closed=False):
    """Thick round-joined stroke.  Opaque -> circle stamps; alpha -> ribbon."""
    rgb, a = _parse(color)
    if a < 255:
        ribbon(pts, width, color, closed=closed, round_ends=True)
        return
    dpts = [(p[0] * SS, p[1] * SS) for p in pts]
    rad = width * SS / 2.0
    m = len(dpts)
    if m == 1:
        _stamp(dpts[0][0], dpts[0][1], rad, rgb, 255, None)
        return
    rng = range(m) if closed else range(m - 1)
    for i in rng:
        ax, ay = dpts[i]
        bx, by = dpts[(i + 1) % m]
        dx = bx - ax
        dy = by - ay
        l = math.hypot(dx, dy)
        if l < 1e-6:
            _stamp(ax, ay, rad, rgb, 255, None)
            continue
        step = max(1.0, rad * 0.42)
        cnt = int(math.ceil(l / step))
        for k in range(cnt + 1):
            t = k / cnt
            _stamp(ax + dx * t, ay + dy * t, rad, rgb, 255, None)


def ring(cx, cy, r_out, r_in, color, a0=0.0, a1=360.0, n=None, cap=False, clip=None):
    full = abs(a1 - a0) >= 359.999
    if full:
        n = n or 80
        outer = arc_pts(cx, cy, r_out, a0, a0 + 360.0, n)[:-1]
        inner = arc_pts(cx, cy, r_in, a0 + 360.0, a0, n)[:-1]
        poly(outer + inner, color, clip)
    else:
        n = n or max(6, int(abs(a1 - a0) / 5) + 1)
        outer = arc_pts(cx, cy, r_out, a0, a1, n)
        inner = arc_pts(cx, cy, r_in, a1, a0, n)
        poly(outer + inner, color, clip)
        if cap:
            rr = (r_out - r_in) / 2.0
            circle(outer[0][0], outer[0][1], rr, color, clip)
            circle(outer[-1][0], outer[-1][1], rr, color, clip)


def glow(cx, cy, radius, color, max_alpha=0.5, power=2.0, levels=16, clip=None):
    """Soft radial glow approximated with quantised concentric bands."""
    rgb, _ = _parse(color)
    cxd = cx * SS
    cyd = cy * SS
    rd = radius * SS
    dxs = []
    for i in range(levels + 1):
        frac = i / levels
        t = 1.0 - frac ** (1.0 / power)
        dxs.append(rd * t)
    y0 = max(0, int(math.floor(cyd - rd)))
    y1 = min(H - 1, int(math.ceil(cyd + rd)))
    for y in range(y0, y1 + 1):
        dy = y + 0.5 - cyd
        rem = rd * rd - dy * dy
        if rem <= 0.0:
            continue
        dmax = math.sqrt(rem)
        cs = _clip_x(clip, y) if clip is not None else None
        if clip is not None and cs is None:
            continue
        for i in range(levels - 1, -1, -1):
            dhi = dxs[i]
            dlo = dxs[i + 1]
            if dlo >= dmax:
                continue
            x_hi = min(dhi, dmax)
            al = int(round(255 * max_alpha * (i + 0.5) / levels))
            if al <= 0 or x_hi <= dlo:
                continue
            luts = _make_luts(rgb, al)
            if dlo <= 0.001:
                x0 = int(math.ceil(cxd - x_hi - 0.5))
                x1 = int(math.floor(cxd + x_hi - 0.5))
                if clip is not None:
                    if x0 < cs[0]:
                        x0 = cs[0]
                    if x1 > cs[1]:
                        x1 = cs[1]
                if x0 <= x1:
                    _span(y, x0, x1, rgb, al, luts)
                continue
            xa0 = int(math.ceil(cxd - x_hi - 0.5))
            xa1 = int(math.floor(cxd - dlo - 0.5))
            xb0 = int(math.ceil(cxd + dlo - 0.5))
            xb1 = int(math.floor(cxd + x_hi - 0.5))
            if clip is not None:
                if xa0 < cs[0]:
                    xa0 = cs[0]
                if xa1 > cs[1]:
                    xa1 = cs[1]
                if xb0 < cs[0]:
                    xb0 = cs[0]
                if xb1 > cs[1]:
                    xb1 = cs[1]
            if xa0 <= xa1:
                _span(y, xa0, xa1, rgb, al, luts)
            if xb0 <= xb1:
                _span(y, xb0, xb1, rgb, al, luts)


def vgrad(y0, y1, stops):
    """Opaque vertical gradient over full canvas rows y0..y1 (design coords)."""
    d0 = max(0, int(y0 * SS))
    d1 = min(H - 1, int(y1 * SS))
    n = len(stops)
    for y in range(d0, d1 + 1):
        t = y / (H - 1)
        c0, c1, f = stops[0][1], stops[-1][1], 0.0
        for i in range(n - 1):
            if stops[i][0] <= t <= stops[i + 1][0]:
                span = stops[i + 1][0] - stops[i][0]
                f = (t - stops[i][0]) / span if span > 0 else 0.0
                c0, c1 = stops[i][1], stops[i + 1][1]
                break
        r = int(c0[0] + (c1[0] - c0[0]) * f + 0.5)
        g = int(c0[1] + (c1[1] - c0[1]) * f + 0.5)
        b = int(c0[2] + (c1[2] - c0[2]) * f + 0.5)
        o = y * W
        R[o:o + W] = _PX[r] * W
        G[o:o + W] = _PX[g] * W
        B[o:o + W] = _PX[b] * W


# ---------------------------------------------------------------------------
# Scene constants
# ---------------------------------------------------------------------------
WC = (275.0, 275.0)          # porthole centre
W_SEAT = 280.0
W_RIM = 262.0
W_GLASS = 224.0
EC = (282.0, 332.0)          # Earth centre
ER = 169.0

HC = (665.0, 350.0)          # helmet glass centre
H_GLASS = 196.0
H_RIM = 214.0


def _bands(n, y0, y1):
    return [(i / n) for i in range(n + 1)]


# ---------------------------------------------------------------------------
# Background : cosy spaceship cabin wall
# ---------------------------------------------------------------------------
def draw_background():
    vgrad(0, DESIGN, [
        (0.00, (7, 19, 40)),
        (0.34, (13, 46, 70)),
        (0.68, (11, 40, 64)),
        (1.00, (6, 20, 40)),
    ])

    # wall panel on the right (behind the corgi)
    rrect(812, 560, 470, 1020, 42, (150, 205, 230, 12))
    rrect_stroke(812, 560, 470, 1020, 42, 4.0, (150, 205, 230, 42))
    rrect(812, 560, 438, 988, 34, (150, 205, 230, 7))

    # horizontal seam under the ceiling + vertical seam
    ribbon([(0, 84), (1024, 84)], 5.0, (4, 12, 26, 130))
    ribbon([(0, 89), (1024, 89)], 2.5, (150, 205, 230, 38))
    ribbon([(556, 86), (556, 1024)], 5.0, (4, 12, 26, 110))
    ribbon([(561, 86), (561, 1024)], 2.5, (150, 205, 230, 30))

    # rivets
    for (rx, ry) in ((588, 114), (994, 114), (588, 398), (588, 690), (588, 972),
                     (994, 398), (994, 690), (994, 972), (628, 114), (802, 114)):
        circle(rx, ry, 6.5, (4, 14, 28, 150))
        circle(rx - 1.4, ry - 1.4, 2.6, (150, 205, 230, 130))

    # small star-sticker on wall (mission patch) top centre
    circle(560, 132, 22, (30, 60, 92))
    circle(560, 132, 18, (56, 110, 164))
    ring(560, 132, 19.5, 17, (224, 236, 248, 220))
    sparkle_pts = []
    for i in range(8):
        ang = math.radians(i * 45 - 90)
        rr = 11 if i % 2 == 0 else 3.6
        sparkle_pts.append((560 + rr * math.cos(ang), 132 + rr * math.sin(ang)))
    poly(sparkle_pts, (255, 220, 120))

    # ceiling light bar + warm lamp glow
    glow(872, 34, 470, (255, 194, 116), 0.34, power=2.1, levels=18)
    rrect(866, 30, 214, 30, 15, (62, 78, 104))
    rrect(866, 29, 202, 22, 11, (255, 224, 170))
    rrect(866, 27, 184, 8, 4, (255, 247, 224))
    glow(866, 30, 210, (255, 226, 160), 0.30, power=2.0, levels=12)


def draw_wall_shadow():
    # soft drop shadow of the floating corgi on the cabin wall
    ellipse(682, 702, 212, 300, (3, 10, 22, 26), rot=15)
    ellipse(688, 696, 188, 268, (3, 10, 22, 26), rot=15)
    ellipse(694, 690, 162, 236, (3, 10, 22, 26), rot=15)


# ---------------------------------------------------------------------------
# Porthole window with Earth
# ---------------------------------------------------------------------------
def draw_window():
    cx, cy = WC
    clip = (cx, cy, W_GLASS - 1.0)

    # seat plate + metal rim base
    circle(cx, cy, W_SEAT, (12, 27, 46))
    circle(cx, cy, W_SEAT - 2, (21, 42, 64))
    ring(cx, cy, W_RIM, W_GLASS, (126, 148, 172))
    ring(cx, cy, W_RIM, W_RIM - 6, (78, 98, 124))
    ring(cx, cy, W_GLASS + 5, W_GLASS, (52, 68, 92))

    # deep space behind the glass
    circle(cx, cy, W_GLASS, (5, 12, 30), clip=clip)
    glow(385, 420, 250, (22, 62, 112), 0.55, power=2.0, levels=14, clip=clip)

    # stars (deterministic hand-placed + pseudo random)
    star_seed = 1234567

    def rnd():
        nonlocal star_seed
        star_seed = (star_seed * 1103515245 + 12345) & 0x7FFFFFFF
        return star_seed / 0x7FFFFFFF

    for _ in range(70):
        a = rnd() * 6.2831853
        rr = math.sqrt(rnd()) * (W_GLASS - 10)
        x = cx + rr * math.cos(a)
        y = cy + rr * math.sin(a)
        if math.hypot(x - EC[0], y - EC[1]) < ER + 14:
            continue
        sr = 1.2 + rnd() * 1.8
        circle(x, y, sr, (230, 240, 255, 170 + int(rnd() * 85)), clip=clip)
    for (sx, sy, sr, al) in ((116, 130, 3.4, 255), (152, 206, 2.6, 220), (98, 240, 2.8, 230),
                             (188, 148, 2.2, 210), (126, 330, 2.4, 200), (78, 300, 2.0, 190),
                             (160, 164, 1.8, 200), (96, 190, 2.0, 190)):
        circle(sx, sy, sr, (240, 248, 255, al), clip=clip)

    # sparkle stars in space
    for (sx, sy, sr, col) in ((136, 170, 12, (255, 244, 196)), (206, 128, 8.5, (220, 240, 255)),
                              (108, 286, 7, (255, 236, 180))):
        pts = []
        for i in range(8):
            ang = math.radians(i * 45 - 90)
            rr = sr if i % 2 == 0 else sr * 0.25
            pts.append((sx + rr * math.cos(ang), sy + rr * math.sin(ang)))
        poly(pts, col + (235,), clip)

    # --- Earth ---------------------------------------------------------
    ex, ey = EC
    eclip = (ex, ey, ER)

    # atmosphere halo into space
    glow(ex, ey, ER + 36, (96, 200, 255), 0.55, power=2.2, levels=18, clip=clip)

    circle(ex, ey, ER, (24, 104, 190), clip=clip)
    # lit ocean on the upper-right
    glow(ex + 48, ey - 46, 152, (118, 208, 255), 0.62, power=1.8, levels=16, clip=eclip)

    green = (62, 156, 90)
    green_hi = (104, 194, 102)
    green_hi2 = (128, 210, 116)
    tan = (222, 194, 120)

    def land(pts, thickness, col):
        P = [(ex + x, ey + y) for x, y in pts]
        poly(P, col, clip=eclip)
        stroke(P, thickness, col, closed=True)

    # continent A (big, centre / right) – smooth rounded silhouette
    land([(8, -78), (44, -94), (84, -78), (98, -46), (86, -16), (96, 14), (74, 48),
          (58, 84), (30, 104), (8, 88), (2, 54), (-22, 34), (-30, 2), (-16, -30), (-14, -62)], 24, green)
    land([(30, -70), (62, -74), (80, -48), (70, -22), (44, -28), (24, -48)], 14, green_hi)
    land([(56, -14), (74, -10), (74, 24), (56, 42), (42, 22)], 16, tan)
    land([(14, 34), (34, 28), (42, 56), (30, 82), (14, 70)], 14, green_hi2)
    # continent B (left, like the Americas)
    land([(-100, -124), (-72, -118), (-58, -88), (-72, -58), (-90, -40), (-84, -6),
          (-68, 16), (-62, 48), (-74, 84), (-92, 92), (-102, 64), (-92, 34),
          (-104, 6), (-108, -30), (-100, -62), (-116, -92)], 22, green)
    land([(-90, -106), (-70, -96), (-66, -72), (-84, -60), (-96, -80)], 13, green_hi)
    land([(-80, 20), (-68, 34), (-70, 60), (-84, 68), (-88, 44)], 14, tan)
    land([(-88, -40), (-74, -34), (-72, -8), (-86, -10)], 11, green_hi2)
    # continent C (lower right)
    land([(120, 48), (142, 58), (148, 82), (128, 98), (104, 88), (96, 66)], 19, green)
    land([(124, 58), (140, 66), (136, 80), (120, 84), (112, 72)], 11, green_hi)
    # small islands
    land([(34, -130), (54, -132), (60, -118), (44, -110)], 13, green)
    land([(-36, -140), (-14, -142), (-8, -128), (-28, -122)], 13, green)
    land([(142, -52), (156, -44), (150, -28), (136, -36)], 13, green)

    # white clouds : swirls + bands
    cw = (255, 255, 255, 205)
    cw2 = (255, 255, 255, 150)
    ribbon(spiral_pts(ex + 62, ey - 62, 48, 12, 20, 430, n=44), 12.5, cw, clip=eclip, round_ends=True)
    ribbon(wavy((ex - 116, ey - 31), (ex - 36, ey + 18), 9, 1.4, 0.4, 26), 10.5, cw, clip=eclip, round_ends=True)
    ribbon(wavy((ex - 92, ey + 46), (ex - 24, ey + 72), 7, 1.2, 1.0, 22), 9.5, cw, clip=eclip, round_ends=True)
    ribbon(wavy((ex + 14, ey + 56), (ex + 98, ey + 40), 8, 1.3, 0.2, 24), 10.0, cw, clip=eclip, round_ends=True)
    ribbon(wavy((ex + 42, ey + 96), (ex + 104, ey + 78), 6, 1.0, 0.8, 20), 8.5, cw, clip=eclip, round_ends=True)
    ribbon(wavy((ex - 54, ey - 112), (ex + 18, ey - 128), 7, 1.1, 0.5, 22), 8.0, cw2, clip=eclip, round_ends=True)
    ribbon(wavy((ex - 128, ey + 8), (ex - 84, ey - 4), 5, 1.0, 0.0, 16), 7.0, cw2, clip=eclip, round_ends=True)
    for (wx, wy, wrx, wry, wrot, wa) in (
            (-12, 108, 24, 8, -14, 190), (72, -34, 17, 6, 28, 170), (-54, -14, 14, 5, -30, 150),
            (46, 36, 15, 5, 40, 140), (106, 16, 11, 4, 25, 130), (-30, -84, 16, 5, -18, 150)):
        ellipse(ex + wx, ey + wy, wrx, wry, (255, 255, 255, wa), rot=wrot, clip=eclip)

    # polar ice cap (top-left)
    ellipse(ex - 22, ey - 136, 62, 30, (238, 246, 255, 245), rot=-28, clip=eclip)
    ellipse(ex - 34, ey - 146, 42, 15, (255, 255, 255), rot=-28, clip=eclip)

    # night-side terminator shading on the lower-left
    glow(ex - 76, ey + 82, 196, (4, 16, 48), 0.66, power=1.7, levels=20, clip=eclip)

    # bright sunlit limb + soft cyan atmosphere over the edge
    ring(ex, ey, ER - 1, ER - 4.5, (196, 240, 255, 185), a0=-78, a1=16, cap=True, clip=eclip)
    ring(ex, ey, ER - 1.5, ER - 5.0, (8, 28, 70, 140), a0=105, a1=196, cap=True, clip=eclip)
    glow(ex, ey, ER + 16, (120, 214, 255), 0.30, power=3.0, levels=14, clip=clip)

    # --- glass reflections --------------------------------------------
    poly([(48, 168), (150, 62), (300, 212), (198, 318)], (255, 255, 255, 20), clip=clip)
    poly([(168, 422), (446, 144), (462, 160), (184, 438)], (255, 255, 255, 14), clip=clip)
    ring(cx, cy, 212.5, 199, (255, 255, 255, 78), a0=196, a1=251, cap=True, clip=clip)
    ring(cx, cy, 211.5, 204, (190, 240, 255, 60), a0=258, a1=270, cap=True, clip=clip)
    ring(cx, cy, 209, 202, (255, 236, 200, 46), a0=18, a1=64, cap=True, clip=clip)

    # --- rim details ---------------------------------------------------
    ring(cx, cy, 255.5, 246, (226, 238, 248, 235), a0=-72, a1=4, cap=True)
    ring(cx, cy, 252, 248.5, (255, 255, 255, 160), a0=8, a1=24, cap=True)
    ring(cx, cy, 250.5, 238, (64, 82, 108, 190), a0=98, a1=186, cap=True)
    ring(cx, cy, 247, 239, (255, 214, 160, 120), a0=-58, a1=-28, cap=True)
    ring(cx, cy, 236, 229, (44, 60, 84, 120), a0=190, a1=262, cap=True)
    # bolts
    for k in range(10):
        a = math.radians(18 + 36 * k)
        bx = cx + 243 * math.cos(a)
        by = cy + 243 * math.sin(a)
        circle(bx + 1.2, by + 1.6, 9.2, (30, 44, 64, 190))
        circle(bx, by, 8.8, (122, 144, 168))
        circle(bx, by, 7.2, (168, 186, 206))
        circle(bx - 2.2, by - 2.2, 3.0, (238, 246, 252, 235))
        circle(bx + 2.0, by + 2.2, 2.0, (78, 96, 122, 200))


# ---------------------------------------------------------------------------
# Small shape helpers
# ---------------------------------------------------------------------------
def sparkle(cx, cy, r, color):
    pts = []
    for i in range(8):
        ang = math.radians(i * 45 - 90)
        rr = r if i % 2 == 0 else r * 0.24
        pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
    poly(pts, color)


def heart(cx, cy, s, rot, color):
    pts = []
    for i in range(44):
        t = 2 * math.pi * i / 44
        x = 16 * math.sin(t) ** 3
        y = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
        pts.append(rot_pt(cx, cy, x * s / 16.0, y * s / 16.0, rot))
    poly(pts, color)
    # soft highlight
    hx, hy = rot_pt(cx, cy, -s * 0.42, -s * 0.34, rot)
    ellipse(hx, hy, s * 0.20, s * 0.12, (255, 255, 255, 150), rot=rot - 35)


# ---------------------------------------------------------------------------
# Corgi astronaut
# ---------------------------------------------------------------------------
def puffy(pts, width, main=(246, 249, 252), shade=(184, 200, 220)):
    stroke([(x - 4, y + 5) for x, y in pts], width + 4, shade)
    stroke(pts, width, main)


def paw(cx, cy, rx, ry, rot, base=(238, 134, 48), shade=(174, 84, 26)):
    toes = [(-rx * 0.58, ry * 0.74, rx * 0.34, ry * 0.40),
            (0.0, ry * 0.92, rx * 0.36, ry * 0.42),
            (rx * 0.58, ry * 0.74, rx * 0.34, ry * 0.40)]
    # shade underlay
    ellipse(cx - 3, cy + 4, rx, ry, shade, rot=rot)
    for (lx, ly, trx, try_) in toes:
        tx, ty = rot_pt(cx - 3, cy + 4, lx, ly, rot)
        ellipse(tx, ty, trx, try_, shade, rot=rot)
    # main body + scalloped toe bumps
    ellipse(cx, cy, rx, ry, base, rot=rot)
    for (lx, ly, trx, try_) in toes:
        tx, ty = rot_pt(cx, cy, lx, ly, rot)
        ellipse(tx, ty, trx, try_, base, rot=rot)
    hx, hy = rot_pt(cx, cy, rx * 0.24, -ry * 0.36, rot)
    ellipse(hx, hy, rx * 0.46, ry * 0.28, (255, 188, 108, 150), rot=rot)
    # toe creases between the bumps
    for lx in (-rx * 0.29, rx * 0.29):
        p0 = rot_pt(cx, cy, lx, ry * 0.24, rot)
        p1 = rot_pt(cx, cy, lx * 1.12, ry * 0.88, rot)
        stroke([p0, p1], 3.4, shade)
    # soft paw pad dimple
    px_, py_ = rot_pt(cx, cy, 0, ry * 0.52, rot)
    ellipse(px_, py_, rx * 0.28, ry * 0.20, (255, 176, 104, 120), rot=rot)


def cuff(px, py, ang_deg, half_len, width, color, shade=(176, 62, 40)):
    """Curved-looking cuff band across a limb; ang_deg = band direction."""
    p0 = rot_pt(px, py, -half_len, 3.5, ang_deg)
    p1 = rot_pt(px, py, half_len, 3.5, ang_deg)
    stroke([p0, p1], width + 2.5, shade)
    q0 = rot_pt(px, py, -half_len, 0, ang_deg)
    q1 = rot_pt(px, py, half_len, 0, ang_deg)
    stroke([q0, q1], width, color)
    r0 = rot_pt(px, py, -half_len * 0.7, -width * 0.22, ang_deg)
    r1 = rot_pt(px, py, half_len * 0.7, -width * 0.22, ang_deg)
    ribbon([r0, r1], max(2.2, width * 0.16), (255, 200, 170, 150), round_ends=True)


def draw_corgi():
    # ---------------- backpack (behind torso / right shoulder) --------
    rrect(814, 630, 84, 150, 26, (146, 164, 186), rot=16)
    rrect(808, 624, 82, 146, 26, (206, 218, 232), rot=16)
    rrect(800, 612, 54, 96, 18, (232, 240, 248), rot=16)
    rrect(818, 652, 22, 42, 9, (64, 84, 112), rot=16)
    for k in range(3):
        p0 = rot_pt(806, 636 + k * 15, -20, 0, 16)
        p1 = rot_pt(806, 636 + k * 15, 6, 0, 16)
        ribbon([p0, p1], 4.0, (148, 166, 188, 200), round_ends=True)
    # antenna
    stroke([(842, 568), (862, 506)], 6.5, (150, 168, 190))
    stroke([(841, 566), (860, 506)], 3.4, (224, 234, 244))
    circle(863, 500, 10.5, (190, 50, 42))
    circle(862, 498, 8.8, (255, 96, 82))
    circle(858.5, 494.5, 3.2, (255, 214, 200, 230))

    # ---------------- legs --------------------------------------------
    # right leg (viewer right, far, slightly shaded)
    puffy([(752, 800), (788, 866), (790, 928)], 60, main=(224, 233, 244), shade=(154, 172, 196))
    cuff(789, 922, 4, 29, 21, (206, 70, 48), shade=(146, 46, 34))
    paw(790, 962, 38, 32, 6, base=(216, 120, 42), shade=(154, 76, 24))

    # left leg (viewer left, near)
    puffy([(668, 806), (626, 856), (590, 898)], 62)
    cuff(596, 890, 57, 29.5, 22, (232, 86, 58))
    paw(558, 924, 39, 32, 40)

    # ---------------- torso -------------------------------------------
    ellipse(695, 662, 114, 102, (166, 184, 206), rot=10)
    ellipse(720, 754, 104, 90, (166, 184, 206), rot=10)
    ellipse(703, 648, 112, 100, (246, 249, 252), rot=10)
    ellipse(728, 744, 102, 88, (246, 249, 252), rot=10)
    # soft inner shading along lower-left of the chest
    glow(660, 760, 130, (150, 172, 200), 0.30, power=2.0, levels=10, clip=(740, 720, 190))
    # suit fold lines
    ribbon(bez_pts((636, 700), (646, 728), (672, 746), (702, 750), 22), 5.0, (150, 172, 198, 85), round_ends=True)
    ribbon(bez_pts((702, 802), (730, 820), (760, 824), (788, 816), 20), 5.0, (150, 172, 198, 80), round_ends=True)

    # chest control panel (tilted with the body)
    pr = 12.0
    px, py = 716, 668
    rrect(px + 2, py + 4, 100, 70, 16, (150, 168, 192), rot=pr)
    rrect(px, py, 100, 70, 16, (230, 238, 246), rot=pr)
    rrect(px, py, 88, 58, 11, (26, 40, 66), rot=pr)
    rrect_stroke(px, py, 88, 58, 11, 2.6, (120, 146, 178, 180), rot=pr)
    buttons = [(-26, -13, (255, 92, 84), (150, 40, 36)), (-2, -13, (255, 208, 84), (160, 116, 30)),
               (-26, 11, (92, 220, 255), (30, 110, 150)), (-2, 11, (110, 230, 140), (36, 120, 62))]
    for (lx, ly, ccol, csh) in buttons:
        bx, by = rot_pt(px, py, lx, ly, pr)
        circle(bx + 1, by + 1.4, 8.2, csh)
        circle(bx, by, 8.0, ccol)
        circle(bx - 2.4, by - 2.6, 2.4, (255, 255, 255, 190))
    # tiny heart screen
    sx, sy = rot_pt(px, py, 25, 0, pr)
    rrect(sx, sy, 26, 36, 6, (16, 28, 48), rot=pr)
    rrect_stroke(sx, sy, 26, 36, 6, 2.0, (110, 190, 230, 190), rot=pr)
    heart(sx, sy, 8.5, pr, (255, 118, 146))

    # shoulder mission patch
    circle(784, 604, 19, (214, 228, 240))
    circle(784, 604, 15.5, (58, 126, 220))
    sparkle(784, 604, 11.5, (255, 220, 110))

    # ---------------- floating suit tether strap (zero-g motion cue) ---
    strap = bez_pts((654, 772), (604, 804), (562, 770), (560, 734), 26) + \
        quad_pts((560, 734), (556, 710), (534, 720), 12)[1:]
    stroke([(x - 3, y + 4) for x, y in strap], 21, (12, 24, 44, 140))
    stroke(strap, 18, (170, 62, 38))
    stroke(strap, 15, (244, 118, 66))
    ribbon(strap, 4.2, (255, 234, 212, 205), round_ends=True)
    # metal clip buckle at the waving free end
    ellipse(529, 722, 13, 9, (150, 168, 192), rot=-24)
    ellipse(528, 720, 11.5, 7.5, (216, 228, 240), rot=-24)
    ellipse(529, 721, 5.5, 3.2, (96, 116, 142), rot=-24)

    # ---------------- left arm (viewer left, paddling / waving) -------
    puffy([(614, 640), (552, 676), (498, 634)], 58)
    cuff(506, 642, -52, 29, 21, (232, 86, 58))
    paw(474, 610, 37, 32, 128)

    # ---------------- right arm (viewer right, gripping chopsticks) ---
    puffy([(786, 650), (856, 690), (802, 714)], 56)
    cuff(808, 713, 66, 29, 21, (232, 86, 58))
    paw(784, 722, 35, 31, 66)


def draw_helmet_and_head():
    hx, hy = HC

    # soft glass tint + depth (behind the head, over cabin)
    circle(hx, hy, H_GLASS, (150, 210, 255, 16))
    glow(hx - 76, hy - 92, 190, (6, 20, 44), 0.30, power=2.0, levels=12, clip=(hx, hy, H_GLASS))

    # ---------------- ears (behind head top) --------------------------
    def ear(pts, inner, side):
        sh = [(x - 4, y + 5) for x, y in pts]
        poly(sh, (196, 94, 30))
        stroke(sh, 17, (196, 94, 30), closed=True)
        poly(pts, (242, 140, 56))
        stroke(pts, 17, (242, 140, 56), closed=True)
        # highlight along outer edge
        edge = bez_pts(pts[0], (pts[0][0] - 2 + side * 2, pts[0][1] - 50),
                       (pts[2][0] + side * 10, pts[2][1] + 34), pts[2], 14)
        ribbon(edge, 9, (255, 178, 96, 140), round_ends=True)
        poly(inner, (255, 158, 176))
        stroke(inner, 8, (255, 158, 176), closed=True)
        # deeper pink inner shadow
        poly(inner, (238, 126, 150, 150))
        # ear-base fluff
        for k in range(3):
            fx = pts[2][0] + (pts[0][0] - pts[2][0]) * (0.25 + 0.22 * k)
            fy = pts[2][1] + (pts[0][1] - pts[2][1]) * (0.25 + 0.22 * k) - 6
            stroke([(fx, fy + 12), (fx + side * 6, fy - 8)], 6.0, (255, 226, 190))

    ear_left = [(570, 345), (582, 190), (652, 300)]
    ear_right = [(760, 345), (748, 190), (678, 300)]
    ear(ear_left, [(598, 316), (594, 232), (634, 298)], -1)
    ear(ear_right, [(732, 316), (736, 232), (696, 298)], 1)

    # ---------------- head base ---------------------------------------
    ellipse(662, 407, 142, 120, (204, 102, 32))
    ellipse(666, 398, 138, 116, (244, 146, 58))
    ellipse(694, 336, 74, 24, (255, 178, 98, 120), rot=-6)

    # white blaze and fluffy cheeks / muzzle
    ellipse(665, 360, 24, 68, (253, 250, 244))
    ellipse(665, 452, 106, 62, (253, 250, 244))
    circle(604, 446, 46, (253, 250, 244))
    circle(726, 446, 46, (253, 250, 244))
    # soft shading under the cheeks
    ellipse(652, 504, 78, 15, (214, 224, 238, 190))
    ellipse(667, 498, 74, 13, (253, 250, 244, 235))

    # ---------------- face --------------------------------------------
    # eyebrow dots
    ellipse(628, 370, 12, 7.5, (255, 222, 176, 235))
    ellipse(702, 370, 12, 7.5, (255, 222, 176, 235))

    # happy closed arc eyes
    dark = (44, 27, 20)
    stroke(bez_pts((600, 408), (608, 376), (642, 374), (652, 404), 18), 10.5, dark)
    stroke(bez_pts((678, 404), (688, 374), (722, 376), (730, 408), 18), 10.5, dark)
    # tiny eyelash flicks
    stroke([(601, 404), (590, 398)], 5.0, dark)
    stroke([(729, 404), (740, 398)], 5.0, dark)

    # pink blush
    ellipse(592, 450, 23, 13, (255, 126, 150, 118))
    ellipse(738, 450, 23, 13, (255, 126, 150, 118))

    # nose
    ellipse(665, 436, 27, 18, (30, 20, 18))
    ellipse(655, 429, 9, 5, (255, 255, 255, 195), rot=-20)
    ellipse(672, 428, 3, 2, (255, 255, 255, 120), rot=-20)

    # mouth
    ellipse(665, 480, 42, 30, (86, 28, 32))
    ellipse(665, 466, 32, 12, (54, 15, 21))
    # tongue
    ellipse(665, 496, 26, 18, (255, 128, 150))
    ribbon([(665, 488), (665, 510)], 3.4, (222, 82, 112, 220), round_ends=True)
    ellipse(657, 488, 8, 4, (255, 186, 200, 170), rot=-20)
    # philtrum + smiling corner ticks
    ribbon([(665, 452), (665, 466)], 5.0, dark, round_ends=True)
    stroke(bez_pts((622, 470), (612, 464), (604, 458), (596, 460), 10), 4.6, dark)
    stroke(bez_pts((708, 470), (718, 464), (726, 458), (734, 460), 10), 4.6, dark)

    # ---------------- glass overlays ----------------------------------
    circle(hx, hy, H_GLASS, (170, 222, 255, 18))
    ribbon(arc_pts(hx, hy, 168, -158, -122, 14), 15.5, (255, 255, 255, 132), round_ends=True)
    ribbon(arc_pts(hx, hy, 170, -113, -104, 6), 11.0, (255, 255, 255, 108), round_ends=True)
    ribbon(arc_pts(hx, hy, 171, 28, 52, 9), 7.0, (255, 255, 255, 58), round_ends=True)
    ribbon(arc_pts(hx, hy, 150, -136, -128, 5), 6.0, (255, 255, 255, 120), round_ends=True)

    # ---------------- helmet rim ring ---------------------------------
    ring(hx, hy, H_RIM + 8, H_RIM, (32, 46, 66))
    ring(hx, hy, H_RIM + 1, H_GLASS + 1, (204, 216, 230))
    ring(hx, hy, H_RIM + 1, H_RIM - 4, (124, 144, 168))
    ring(hx, hy, H_GLASS + 5, H_GLASS + 1, (112, 132, 156))
    ring(hx, hy, H_RIM - 5, H_RIM - 8.5, (255, 255, 255, 238), a0=-88, a1=6, cap=True)
    ring(hx, hy, H_RIM - 6, H_RIM - 9, (255, 216, 166, 180), a0=-64, a1=-30, cap=True)
    ring(hx, hy, H_RIM - 6, H_RIM - 11, (82, 100, 126, 205), a0=94, a1=192, cap=True)
    # bolts around the rim
    for k in range(8):
        a = math.radians(22.5 + 45 * k)
        bx = hx + (H_RIM - 8.5) * math.cos(a)
        by = hy + (H_RIM - 8.5) * math.sin(a)
        circle(bx + 0.8, by + 1.0, 5.4, (60, 76, 100, 200))
        circle(bx, by, 5.0, (122, 140, 164))
        circle(bx, by, 4.0, (214, 226, 238))
        circle(bx - 1.3, by - 1.3, 1.7, (255, 255, 255, 235))

    # ---------------- collar / neck ring ------------------------------
    ellipse(676, 562, 82, 25, (40, 56, 80), rot=-4)
    ellipse(676, 556, 82, 24, (178, 194, 212), rot=-4)
    ellipse(676, 551, 64, 14, (118, 136, 160), rot=-4)
    ribbon(arc_pts(676, 558, 76, 20, 150, 14), 4.5, (236, 244, 250, 190), round_ends=True)


# ---------------------------------------------------------------------------
# Ramen cup, noodles, chopsticks and steam
# ---------------------------------------------------------------------------
CUP_B = (898.0, 884.0)
CUP_T = (840.0, 780.0)


def _cup_frame():
    ax = (CUP_T[0] - CUP_B[0], CUP_T[1] - CUP_B[1])
    L = math.hypot(ax[0], ax[1])
    ux, uy = ax[0] / L, ax[1] / L
    vx, vy = -uy, ux
    rot_v = math.degrees(math.atan2(vy, vx))
    return L, ux, uy, vx, vy, rot_v


def draw_cup():
    L, ux, uy, vx, vy, rot_v = _cup_frame()
    B = CUP_B
    T = CUP_T

    def P(s, side=0.0):
        return (B[0] + ux * s + vx * side, B[1] + uy * s + vy * side)

    def rad_at(s):
        return 52.0 + (76.0 - 52.0) * (s / L)

    def barc(t):
        # bottom ellipse arc, t=0 left (-v) .. t=pi right (+v)
        return (B[0] + vx * (-math.cos(t) * 52.0) - ux * (math.sin(t) * 52.0 * 0.36),
                B[1] + vy * (-math.cos(t) * 52.0) - uy * (math.sin(t) * 52.0 * 0.36))

    # soft contact glow / warm spill under the cup
    glow(890, 880, 150, (255, 150, 90), 0.16, power=2.2, levels=10)

    # cup body
    body = [P(L, -76)] + [barc(math.pi * i / 12) for i in range(13)] + [P(L, 76)]
    poly(body, (236, 92, 50))
    # shaded right side
    t_mid = math.acos(-28.0 / 52.0)
    shade = [P(L, 76)] + [barc(math.pi - (math.pi - t_mid) * i / 10) for i in range(11)] + [P(L, 28)]
    poly(shade, (190, 64, 36))
    # bright highlight strip on left
    rL, r0 = rad_at(L), rad_at(0.0)
    poly([P(L, -rL * 0.88), P(0, -r0 * 0.82), P(0, -r0 * 0.58), P(L, -rL * 0.60)], (255, 152, 106, 120))
    ribbon([P(L * 0.94, -rL * 0.9), P(L * 0.1, -r0 * 0.84)], 5.0, (255, 190, 150, 150), round_ends=True)

    # label band
    s0, s1 = 0.32 * L, 0.60 * L
    r_0, r_1 = rad_at(s0), rad_at(s1)
    poly([P(s0, -r_0), P(s1, -r_1), P(s1, r_1), P(s0, r_0)], (255, 244, 226))
    poly([P(s0, r_0 * 0.36), P(s1, r_1 * 0.36), P(s1, r_1), P(s0, r_0)], (226, 212, 194, 150))
    ribbon([P(s0, -r_0), P(s0, r_0)], 3.0, (196, 88, 54, 150), round_ends=False)
    ribbon([P(s1, -r_1), P(s1, r_1)], 3.0, (196, 88, 54, 150), round_ends=False)

    # cute paw-print logo on the band
    sc = 0.46 * L
    pc = P(sc, 0)
    brand = (228, 80, 54)
    ellipse(pc[0], pc[1], 10.5, 8.0, brand, rot=rot_v)
    for (ds, dside) in ((8.5, -13.0), (11.5, -4.6), (11.5, 4.6), (8.5, 13.0)):
        tp = P(sc + ds, dside)
        ellipse(tp[0], tp[1], 4.2, 5.0, brand, rot=rot_v)

    # rim and opening
    ellipse(T[0], T[1], 82, 25.5, (255, 212, 186), rot=rot_v)
    ellipse(T[0], T[1], 72, 19.0, (88, 36, 20), rot=rot_v)
    # rim highlight arc (upper-left part)
    hp = P(L * 0.985, -44)
    ellipse(hp[0], hp[1], 16, 4.5, (255, 244, 232, 200), rot=rot_v)


def draw_ramen_heap():
    L, ux, uy, vx, vy, rot_v = _cup_frame()
    T = CUP_T

    def HP(s, side=0.0):
        return (T[0] + ux * s + vx * side, T[1] + uy * s + vy * side)

    # mound of noodles
    c0 = HP(8, 0)
    ellipse(c0[0], c0[1], 68, 25, (168, 108, 32), rot=rot_v)
    c1 = HP(13, 0)
    ellipse(c1[0], c1[1], 63, 21, (226, 160, 48), rot=rot_v)

    # golden wavy strands across the mound
    for (d, ph, col, w) in ((-10, 0.4, (250, 196, 72), 8.5), (-3, 1.8, (255, 216, 108), 9.0),
                            (4, 3.1, (244, 182, 56), 8.5), (11, 4.3, (255, 208, 92), 8.0)):
        a = HP(13 + d - 4, -58)
        b = HP(13 + d + 4, 58)
        pts = wavy(a, b, 5.0, 2.6, ph, 30)
        stroke(pts, w, col)
        ribbon([(x - 1.2, y - 1.6) for x, y in pts], 2.4, (255, 242, 196, 180), round_ends=True)

    # curly loops and curls poking up
    stroke(arc_pts(HP(31, -22)[0], HP(31, -22)[1], 15, 20, 330, 22), 8.5, (252, 198, 74))
    stroke(arc_pts(HP(29, 20)[0], HP(29, 20)[1], 13, 50, 370, 20), 8.5, (246, 186, 60))
    stroke(bez_pts(HP(22, -42), HP(30, -66), HP(56, -66), HP(52, -38), 20), 8.5, (250, 192, 66))
    stroke(bez_pts(HP(18, 44), HP(8, 68), HP(-12, 62), HP(-6, 40), 20), 8.0, (246, 186, 60))
    stroke(bez_pts(HP(4, -52), HP(-8, -74), HP(-24, -64), HP(-16, -42), 16), 8.0, (244, 182, 56))
    # highlights on the curls
    ribbon(arc_pts(HP(31, -22)[0] - 1.5, HP(31, -22)[1] - 2, 15, 200, 300, 8), 2.4, (255, 244, 200, 180), round_ends=True)
    ribbon(bez_pts(HP(23, -43), HP(31, -64), HP(52, -64), HP(50, -40), 14), 2.4, (255, 244, 200, 170), round_ends=True)

    # strands hanging over the near rim
    a = HP(2, 60)
    b = HP(-34, 90)
    pts = wavy(a, b, 6.0, 1.5, 0.4, 24)
    stroke([(x + 2, y + 2.5) for x, y in pts], 10.0, (174, 112, 34))
    stroke(pts, 9.0, (248, 190, 66))
    ribbon([(x - 1.5, y - 1.8) for x, y in pts], 2.4, (255, 242, 196, 180), round_ends=True)
    a = HP(16, 48)
    b = HP(-12, 96)
    stroke(wavy(a, b, 5.0, 1.3, 1.7, 22), 8.0, (240, 176, 52))

    # toppings on the heap: narutomaki + spring onion rings + corn
    nx, ny = HP(24, -36)
    circle(nx + 1, ny + 1.5, 15.5, (172, 110, 34, 180))
    circle(nx, ny, 15.0, (255, 250, 244))
    ribbon(spiral_pts(nx, ny, 11.0, 2.0, 30, 430, n=30), 4.2, (255, 134, 162), round_ends=True)
    ribbon(arc_pts(nx, ny, 12.6, -150, -60, 8), 2.4, (255, 255, 255, 200), round_ends=True)

    for (ds, dside) in ((10, 34), (26, 12)):
        ox, oy = HP(ds, dside)
        ring(ox, oy, 7.2, 3.4, (126, 196, 100))
        ring(ox, oy, 7.6, 6.2, (80, 150, 78, 200))
    for (ds, dside) in ((2, -12), (18, 26)):
        kx, ky = HP(ds, dside)
        circle(kx, ky, 4.2, (255, 212, 92))
        circle(kx - 1.2, ky - 1.2, 1.5, (255, 246, 200, 210))


def noodle_curve(p0, p1, amp, waves, phase, width=11.0, main=(250, 194, 70),
                 shade=(176, 112, 34), hi=(255, 242, 196), n=42, taper=0.0):
    pts = wavy(p0, p1, amp, waves, phase, n=n, taper=taper)
    stroke([(x + 2.6, y + 3.2) for x, y in pts], width + 1.4, shade)
    stroke(pts, width, main)
    ribbon([(x - 2.0, y - 2.4) for x, y in pts], max(2.4, width * 0.30), hi + (205,), round_ends=True)


def noodle_path(pts, width=11.0, main=(250, 194, 70), shade=(176, 112, 34),
                hi=(255, 242, 196)):
    """Draw a wiggly noodle along a given centre polyline."""
    stroke([(x + 2.6, y + 3.2) for x, y in pts], width + 1.4, shade)
    stroke(pts, width, main)
    ribbon([(x - 2.0, y - 2.4) for x, y in pts], max(2.4, width * 0.30), hi + (205,), round_ends=True)


def chopstick(tail, tip):
    sh = (74, 38, 24)
    mn = (150, 82, 44)
    hi = (232, 156, 96, 225)
    stroke([(tail[0] + 2.4, tail[1] + 3.2), (tip[0] + 2.4, tip[1] + 3.2)], 11.6, sh)
    stroke([tail, tip], 10.6, mn)
    # lighter warm highlight stripe along the upper edge
    ribbon([(tail[0] - 2.2, tail[1] - 2.6), (tip[0] - 2.2, tip[1] - 2.2)], 3.2, hi, round_ends=True)
    # decorated gold grip bands near the handle
    for frac in (0.07, 0.15):
        px_ = tail[0] + (tip[0] - tail[0]) * frac
        py_ = tail[1] + (tip[1] - tail[1]) * frac
        circle(px_ + 1.4, py_ + 1.8, 6.2, sh)
        circle(px_, py_, 6.0, (246, 190, 86))
        circle(px_ - 1.4, py_ - 1.6, 2.3, (255, 236, 182, 200))
    # blunt handle ends and narrow tips
    circle(tail[0] + 1.4, tail[1] + 1.8, 5.6, sh)
    circle(tail[0], tail[1], 5.4, (180, 100, 54))
    circle(tail[0] - 1.4, tail[1] - 1.8, 2.6, (120, 62, 34))
    circle(tip[0], tip[1], 3.2, (112, 58, 32))


def draw_ramen_action():
    L, ux, uy, vx, vy, rot_v = _cup_frame()
    T = CUP_T

    def HP(s, side=0.0):
        return (T[0] + ux * s + vx * side, T[1] + uy * s + vy * side)

    tip1 = (735.0, 590.0)
    tip2 = (743.0, 576.0)
    bundle = (739.0, 584.0)

    # --- strands stretching from the cup heap up to the chopstick tips
    # (they follow quad-bezier paths bowed out to the LEFT of the chopsticks,
    #  so the dark wooden sticks stay clearly readable between paw and noodles)
    base1 = quad_pts(tip1, (718, 700), HP(16, -36), 46)
    noodle_path(wavy_on(base1, 11, 1.7, 2.5, 0.25), width=11.5, main=(250, 192, 66))
    base2 = quad_pts(bundle, (732, 692), HP(22, -18), 46)
    noodle_path(wavy_on(base2, 10, 1.3, 3.9, 0.25), width=11.0, main=(255, 206, 86))
    base3 = quad_pts((731.0, 590.0), (712, 706), HP(8, -30), 46)
    noodle_path(wavy_on(base3, 13, 1.6, 2.8, 0.25), width=10.5, main=(246, 182, 54))
    # a loose strand flying off the heap
    loose = wavy(HP(34, 34), (944, 716), 11, 1.5, 0.5, 30)
    stroke([(x + 2, y + 2.5) for x, y in loose], 10.0, (176, 112, 34))
    stroke(loose, 9.0, (250, 194, 70))
    ribbon([(x - 1.4, y - 1.8) for x, y in loose], 2.4, (255, 242, 196, 190), round_ends=True)
    stroke(arc_pts(950, 706, 11, 150, 420, 18), 8.0, (250, 194, 70))

    # --- chopsticks (long, clearly visible between paw and noodle bundle)
    tail1 = (798.0, 752.0)
    tail2 = (812.0, 740.0)
    chopstick(tail1, tip1)
    chopstick(tail2, tip2)

    # --- noodle bundle wrapped round the tips
    stroke(arc_pts(bundle[0], bundle[1], 14, 15, 330, 22), 10.6, (180, 116, 36))
    stroke(arc_pts(bundle[0], bundle[1], 14, 15, 330, 22), 9.2, (252, 198, 74))
    ribbon(arc_pts(bundle[0] - 1, bundle[1] - 2, 14, 95, 230, 10), 2.6, (255, 244, 200, 210), round_ends=True)
    stroke(arc_pts(bundle[0] + 4, bundle[1] - 5, 9, 200, 520, 20), 8.4, (248, 190, 64))
    # little curly tail flying off the bundle to the left
    stroke(bez_pts((730, 579), (715, 565), (701, 567), (703, 581), 16), 8.8, (180, 116, 36))
    stroke(bez_pts((728, 577), (713, 563), (699, 565), (701, 579), 16), 7.6, (250, 192, 66))
    ribbon(bez_pts((722, 570), (712, 562), (703, 564), (700, 572), 10), 2.2, (255, 242, 196, 200), round_ends=True)

    # --- slurp strand from chopstick tips into mouth
    mouth_in = (692.0, 490.0)
    slurp = wavy(bundle, mouth_in, 11.0, 1.9, 0.9, 34, taper=0.15)
    stroke([(x + 2.6, y + 3.2) for x, y in slurp], 14.2, (176, 112, 34))
    stroke(slurp, 13.0, (254, 202, 76))
    ribbon([(x - 2.2, y - 2.6) for x, y in slurp], 4.0, (255, 244, 200, 215), round_ends=True)
    slurp2 = wavy((744.0, 592.0), (700.0, 500.0), 8.0, 2.3, 2.4, 30)
    stroke(slurp2, 9.0, (246, 184, 56))
    ribbon([(x - 1.6, y - 2.0) for x, y in slurp2], 2.6, (255, 242, 196, 190), round_ends=True)
    # tiny noodle curl right at the lips
    stroke(arc_pts(699, 488, 9, 200, 430, 14), 7.5, (252, 196, 72))

    # --- thumb over the chopsticks (grip)
    ellipse(791, 723, 20, 14, (176, 86, 26), rot=-25)
    ellipse(789, 721, 19, 13, (244, 142, 54), rot=-25)
    ellipse(786, 717, 9, 5, (255, 190, 112, 160), rot=-25)


def draw_steam():
    L, ux, uy, vx, vy, rot_v = _cup_frame()
    T = CUP_T

    def HP(s, side=0.0):
        return (T[0] + ux * s + vx * side, T[1] + uy * s + vy * side)

    for (a, b, amp, waves, ph, w, al) in (
            (HP(18, 40), (930, 682), 12, 1.5, 0.3, 11, 105),
            (HP(22, 62), (962, 702), 10, 1.3, 1.4, 9, 86),
            (HP(34, 24), (900, 640), 10, 1.4, 2.2, 9, 90),
            (HP(14, -8), (790, 700), 9, 1.3, 0.9, 9, 62)):
        ribbon(wavy(a, b, amp, waves, ph, 26), w, (240, 248, 255, al), round_ends=True)


# ---------------------------------------------------------------------------
# Floating zero-gravity props
# ---------------------------------------------------------------------------
def draw_props():
    # ---- upside-down floating potted succulent (left middle) ----------
    pcx, pcy, prot = 138.0, 676.0, 155.0

    def LP(lx, ly):
        return rot_pt(pcx, pcy, lx, ly, prot)

    # leaves (drawn first, behind pot rim)
    for (lx, ly, rx, ry, lr, col) in ((0, -26, 11, 24, 0, (98, 186, 114)),
                                      (-15, -16, 10, 19, -36, (72, 152, 94)),
                                      (15, -18, 10, 20, 36, (124, 208, 124))):
        c = LP(lx, ly)
        ellipse(c[0] + 1.5, c[1] + 2, rx, ry, (40, 92, 66, 170), rot=prot + lr)
        ellipse(c[0], c[1], rx, ry, col, rot=prot + lr)
        h = LP(lx - 2.5, ly - 4)
        ellipse(h[0], h[1], rx * 0.4, ry * 0.5, (200, 240, 190, 110), rot=prot + lr)
    # pot (trapezoid, wide at rim ly=0, narrow at base ly=58)
    pot = [LP(-27, 0), LP(-20, 58), LP(20, 58), LP(27, 0)]
    poly([(x + 2, y + 3) for x, y in pot], (158, 88, 52))
    poly(pot, (214, 128, 82))
    poly([LP(8, 0), LP(6, 58), LP(20, 58), LP(27, 0)], (180, 98, 60, 170))
    r0 = LP(-30, 0)
    r1 = LP(30, 0)
    ribbon([r0, r1], 13.0, (232, 148, 98))
    ribbon([(r0[0] + 1, r0[1] + 3), (r1[0] + 1, r1[1] + 3)], 3.0, (255, 196, 150, 150))
    # soil
    sc = LP(0, 2)
    ellipse(sc[0], sc[1], 24, 9, (88, 56, 40), rot=prot)
    # pebbles drifting near the rim
    for (lx, ly, rr, col) in ((-34, -14, 4.2, (104, 72, 56)), (36, -8, 3.4, (128, 90, 66)), (-8, -22, 3.0, (86, 58, 46))):
        pp = LP(lx, ly)
        circle(pp[0] + 1, pp[1] + 1.5, rr + 0.8, (3, 10, 22, 90))
        circle(pp[0], pp[1], rr, col)

    # ---- fish-shaped soy sauce packet (lower left) --------------------
    fcx, fcy, frot = 134.0, 792.0, -22.0

    def FP(lx, ly):
        return rot_pt(fcx, fcy, lx, ly, frot)

    # tail fins
    for sgn in (-1, 1):
        tp = [FP(-28, 0), FP(-52, sgn * 17), FP(-44, sgn * 2)]
        poly([(x + 1.5, y + 2) for x, y in tp], (158, 46, 34))
        poly(tp, (224, 78, 54))
    ellipse(fcx + 2, fcy + 3, 37, 23, (158, 46, 34), rot=frot)
    ellipse(fcx, fcy, 37, 23, (240, 98, 66), rot=frot)
    ellipse(fcx - 6, fcy - 6, 24, 9, (255, 168, 134, 130), rot=frot)
    # gill curve + eye
    g0 = FP(10, -17)
    g1 = FP(2, 0)
    g2 = FP(10, 17)
    ribbon(quad_pts(g0, g1, g2, 14), 4.0, (255, 214, 190, 200), round_ends=True)
    ex_, ey_ = FP(20, -5)
    circle(ex_, ey_, 6.2, (255, 250, 244))
    circle(ex_ + 1.2, ey_ + 0.2, 3.0, (34, 24, 24))
    circle(ex_ + 0.2, ey_ - 1.0, 1.1, (255, 255, 255, 220))
    # belly highlight
    b0 = FP(-20, 12)
    b1 = FP(8, 14)
    ribbon([b0, b1], 3.0, (255, 190, 160, 140), round_ends=True)

    # ---- floating spoon (lower left) ----------------------------------
    scx, scy, srot = 158.0, 906.0, 26.0

    def SP(lx, ly):
        return rot_pt(scx, scy, lx, ly, srot)

    h0 = SP(0, 26)
    h1 = SP(0, 96)
    stroke([(h0[0] + 3, h0[1] + 4), (h1[0] + 3, h1[1] + 4)], 15.0, (96, 114, 140))
    stroke([h0, h1], 12.0, (204, 218, 232))
    ribbon([(SP(-2.5, 34)[0], SP(-2.5, 34)[1]), (SP(-2.5, 88)[0], SP(-2.5, 88)[1])], 2.6, (255, 255, 255, 190), round_ends=True)
    ellipse(scx + 2, scy + 4, 27, 36, (96, 114, 140), rot=srot)
    ellipse(scx, scy, 27, 36, (208, 222, 236), rot=srot)
    ic = SP(1, 1)
    ellipse(ic[0], ic[1], 18, 26, (152, 172, 196), rot=srot)
    ellipse(SP(-3, -6)[0], SP(-3, -6)[1], 12, 17, (176, 194, 216, 170), rot=srot)
    ribbon(arc_pts(scx, scy, 22, 195, 255, 8), 4.0, (255, 255, 255, 200), round_ends=True)

    # ---- floating half boiled egg (right of cup) ----------------------
    ecx, ecy, erot = 958.0, 642.0, -24.0
    ellipse(ecx + 3, ecy + 4, 34, 26, (130, 150, 178, 190), rot=erot)
    ellipse(ecx, ecy, 34, 26, (255, 250, 240), rot=erot)
    ellipse(ecx - 8, ecy - 8, 20, 10, (255, 255, 255, 170), rot=erot)
    yc = rot_pt(ecx, ecy, 5, -3, erot)
    ellipse(yc[0], yc[1], 16, 13.5, (255, 190, 56), rot=erot)
    ellipse(yc[0] - 4, yc[1] - 4, 6.5, 4.2, (255, 232, 150, 200), rot=erot - 20)

    # ---- floating narutomaki slice ------------------------------------
    ncx, ncy = 918.0, 588.0
    circle(ncx + 2, ncy + 3, 23.5, (130, 150, 178, 180))
    circle(ncx, ncy, 22.5, (255, 250, 244))
    ribbon(spiral_pts(ncx, ncy, 16, 2.5, 20, 480, n=40), 5.6, (255, 134, 162), round_ends=True)
    ribbon(arc_pts(ncx, ncy, 19, -150, -70, 9), 2.6, (255, 255, 255, 200), round_ends=True)

    # ---- floating green onion rings -----------------------------------
    for (ox, oy, rr, rot) in ((756, 804, 10, 20), (952, 768, 9, -30), (912, 936, 9.5, 45), (686, 606, 7.5, 0)):
        ellipse(ox + 2, oy + 3, rr, rr * 0.55, (4, 12, 26, 110), rot=rot)
        ellipse(ox, oy, rr, rr * 0.55, (124, 198, 102), rot=rot)
        ellipse(ox, oy, rr * 0.78, rr * 0.36, (64, 128, 70), rot=rot)
        hy = rot_pt(ox, oy, -rr * 0.3, -rr * 0.28, rot)
        ellipse(hy[0], hy[1], rr * 0.36, rr * 0.13, (214, 246, 180, 200), rot=rot)

    # ---- flying broth droplets ----------------------------------------
    for (dx, dy, dr) in ((776, 652, 6.8), (986, 830, 7.5), (940, 756, 5.2), (742, 770, 4.6),
                         (744, 542, 4.8), (772, 518, 3.8), (598, 596, 4.8), (824, 930, 4.0),
                         (966, 590, 4.4)):
        circle(dx + 1.2, dy + 1.6, dr + 0.4, (150, 70, 24, 130))
        circle(dx, dy, dr, (244, 132, 50))
        circle(dx, dy, dr * 0.72, (255, 168, 84, 150))
        hx, hy = dx - dr * 0.34, dy - dr * 0.36
        circle(hx, hy, max(1.0, dr * 0.28), (255, 244, 220, 225))

    # ---- tiny hearts + sparkles ---------------------------------------
    heart(898, 292, 16.0, 13, (255, 108, 142))
    heart(928, 262, 10.0, 22, (255, 142, 168))
    heart(650, 118, 8.0, -10, (255, 150, 176, 220))

    for (sx, sy, sr, col) in ((520, 112, 14, (255, 242, 186)), (836, 180, 10, (255, 255, 255, 225)),
                              (960, 472, 9, (255, 238, 180)), (486, 512, 8, (255, 250, 220, 220)),
                              (64, 592, 9, (238, 246, 255, 210)), (1004, 250, 8, (255, 240, 190, 220))):
        sparkle(sx, sy, sr * 1.9, col[:3] + (int(col[3] * 0.22),) if len(col) == 4 else col + (55,))
        sparkle(sx, sy, sr, col)


# ---------------------------------------------------------------------------
# Downsample + PNG encode (standard library only)
# ---------------------------------------------------------------------------
def downsample_plane(plane):
    out_w = DESIGN
    out_h = DESIGN
    out = bytearray(out_w * out_h)
    w2 = W
    for y in range(out_h):
        r0 = plane[(2 * y) * w2:(2 * y + 1) * w2]
        r1 = plane[(2 * y + 1) * w2:(2 * y + 2) * w2]
        out[y * out_w:(y + 1) * out_w] = bytes(
            (a + b + c + d + 2) >> 2
            for a, b, c, d in zip(r0[0::2], r0[1::2], r1[0::2], r1[1::2])
        )
    return out


def encode_png(r, g, b, w=DESIGN, h=DESIGN):
    raw = bytearray()
    stride = w * 3
    for y in range(h):
        raw.append(0)
        row = bytearray(stride)
        o = y * w
        row[0::3] = r[o:o + w]
        row[1::3] = g[o:o + w]
        row[2::3] = b[o:o + w]
        raw += row

    def chunk(tag, data):
        return (struct.pack('>I', len(data)) + tag + data +
                struct.pack('>I', zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) +
            chunk(b'IDAT', zlib.compress(bytes(raw), 9)) + chunk(b'IEND', b''))


def draw_scene():
    draw_background()
    draw_wall_shadow()
    draw_window()
    draw_corgi()
    draw_helmet_and_head()
    draw_cup()
    draw_ramen_heap()
    draw_steam()
    draw_props()
    draw_ramen_action()


def main():
    t0 = time.time()
    draw_scene()
    t1 = time.time()
    r = downsample_plane(R)
    g = downsample_plane(G)
    b = downsample_plane(B)
    png = encode_png(r, g, b)
    out_dir = os.environ.get('MAKEFUN_OUTPUT_DIR')
    if not out_dir:
        out_dir = '/output'
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, 'entry.png')
    with open(out_path, 'wb') as f:
        f.write(png)
    t2 = time.time()
    print('wrote %s  (%d bytes, %dx%d)' % (out_path, len(png), DESIGN, DESIGN))
    print('draw %.2fs  finish %.2fs  total %.2fs' % (t1 - t0, t2 - t1, t2 - t0))


if __name__ == '__main__':
    main()
