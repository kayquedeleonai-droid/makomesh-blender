# Mako Mesh — Sheet Rig: find the separate drawings on a model sheet
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Mako Sheet Rig: find the separate drawings (front, side, top...) on a model sheet.

Pure numpy (no scipy: Blender ships numpy only). Steps:
1. background colour from the border pixels (median), its noise from their spread;
2. foreground = pixels far from the background (or opaque on a transparent sheet);
3. dilate, then cut the sheet along empty rows/columns (recursive X-Y cut of the projection profiles);
4. inside every cell, connected boxes (run-length union-find), small ones (labels, dirt) dropped;
5. boxes are tight on the drawing, in full-resolution pixels, origin at the bottom-left (Blender's pixel order).

guess_views() names the boxes from the layout: the tallest row is Front / Side / Back left to right; a much lower
box in that row, or a box above/below Front, is Top (Bottom when there's already a Top).
"""

import numpy as np

MAX_WORK = 640          # detection runs on a copy at most this big


def image_array(image):
    """RGBA float array (h, w, 4), row 0 = bottom (Blender's order)."""
    w, h = image.size
    if w == 0 or h == 0:
        return None
    a = np.empty(w * h * 4, dtype=np.float32)
    image.pixels.foreach_get(a)
    return a.reshape(h, w, 4)


def _downsample(arr, max_side=MAX_WORK):
    h, w = arr.shape[:2]
    f = max(1, int(np.ceil(max(h, w) / max_side)))
    if f == 1:
        return arr, 1
    hh, ww = h // f, w // f
    a = arr[:hh * f, :ww * f].reshape(hh, f, ww, f, arr.shape[2]).mean(axis=(1, 3))
    return a, f


def background(arr):
    """(colour rgb, noise, transparent) estimated from a 2 % border."""
    h, w = arr.shape[:2]
    m = max(1, int(round(min(h, w) * 0.02)))
    border = np.concatenate([arr[:m].reshape(-1, 4), arr[-m:].reshape(-1, 4),
                             arr[:, :m].reshape(-1, 4), arr[:, -m:].reshape(-1, 4)])
    transparent = float(np.median(border[:, 3])) < 0.1
    col = np.median(border[:, :3], axis=0)
    dev = np.abs(border[:, :3] - col).max(axis=1)
    noise = float(np.percentile(dev, 98))
    return col, noise, transparent


def foreground(arr, threshold=None):
    col, noise, transparent = background(arr)
    if transparent:
        return arr[:, :, 3] > 0.15
    d = np.abs(arr[:, :, :3] - col).max(axis=2)
    if arr.shape[2] > 3:
        d = np.where(arr[:, :, 3] < 0.1, 0.0, d)
    t = threshold if threshold is not None else max(0.08, min(0.35, noise * 1.5 + 0.05))
    return d > t


def dilate(mask, r):
    """Square dilation by r pixels (separable max via cumulative sums)."""
    if r <= 0:
        return mask
    m = mask.astype(np.int32)
    for axis in (0, 1):
        c = np.cumsum(m, axis=axis)
        c = np.concatenate([np.zeros_like(c.take([0], axis=axis)), c], axis=axis)
        n = m.shape[axis]
        hi = np.minimum(np.arange(n) + r + 1, n)
        lo = np.maximum(np.arange(n) - r, 0)
        m = (c.take(hi, axis=axis) - c.take(lo, axis=axis)) > 0
        m = m.astype(np.int32)
    return m > 0


def _runs(profile, gap):
    """[(start, end)] of the non-empty stretches of a 1-D profile, split at empty gaps >= gap."""
    on = profile > 0
    out, start, empty = [], None, 0
    for i, v in enumerate(on):
        if v:
            if start is None:
                start = i
            empty = 0
            last = i
        elif start is not None:
            empty += 1
            if empty >= gap:
                out.append((start, last + 1))
                start = None
    if start is not None:
        out.append((start, last + 1))
    return out


def xy_cut(mask, gap, x0=0, y0=0, depth=0, axis=1):
    """Cells [(x0, y0, x1, y1)] from recursive cuts along empty columns / rows."""
    if not mask.any():
        return []
    runs = _runs(mask.sum(axis=0 if axis == 1 else 1), gap)
    if len(runs) <= 1 and depth > 0:
        # no cut on this axis: try the other one once
        runs2 = _runs(mask.sum(axis=1 if axis == 1 else 0), gap)
        if len(runs2) <= 1:
            ys = np.nonzero(mask.any(axis=1))[0]
            xs = np.nonzero(mask.any(axis=0))[0]
            return [(x0 + xs[0], y0 + ys[0], x0 + xs[-1] + 1, y0 + ys[-1] + 1)]
        axis = 1 - axis
        runs = runs2
    if depth > 8:
        ys = np.nonzero(mask.any(axis=1))[0]
        xs = np.nonzero(mask.any(axis=0))[0]
        return [(x0 + xs[0], y0 + ys[0], x0 + xs[-1] + 1, y0 + ys[-1] + 1)]
    out = []
    for a, b in runs:
        if axis == 1:
            out += xy_cut(mask[:, a:b], gap, x0 + a, y0, depth + 1, 0)
        else:
            out += xy_cut(mask[a:b, :], gap, x0, y0 + a, depth + 1, 1)
    return out


def components(mask):
    """Bounding boxes [(x0, y0, x1, y1, area)] of the 8-connected parts, by run-length union-find."""
    h, w = mask.shape
    parent = []

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    prev = []      # runs of the previous row: (x0, x1, label)
    runs_all = []
    for y in range(h):
        row = mask[y]
        if not row.any():
            prev = []
            continue
        d = np.diff(np.concatenate([[0], row.astype(np.int8), [0]]))
        starts = np.nonzero(d == 1)[0]
        ends = np.nonzero(d == -1)[0]
        cur = []
        j = 0
        for s, e in zip(starts, ends):
            lab = None
            while j < len(prev) and prev[j][1] < s:      # 8-connected: a previous run touches if ps <= e, pe >= s
                j += 1
            k = j
            while k < len(prev) and prev[k][0] <= e:
                if prev[k][1] >= s:
                    r = find(prev[k][2])
                    if lab is None:
                        lab = r
                    elif r != lab:
                        parent[r] = lab
                k += 1
            if lab is None:
                lab = len(parent)
                parent.append(lab)
            cur.append((s, e, lab))
            runs_all.append((y, s, e, lab))
        prev = cur
    boxes = {}
    for y, s, e, lab in runs_all:
        r = find(lab)
        b = boxes.get(r)
        if b is None:
            boxes[r] = [s, y, e, y + 1, e - s]
        else:
            b[0] = min(b[0], s); b[1] = min(b[1], y); b[2] = max(b[2], e); b[3] = max(b[3], y + 1); b[4] += e - s
    return [tuple(b) for b in boxes.values()]


def _overlap(a, b):
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def detect_boxes(arr, min_frac=0.04, threshold=None):
    """Tight boxes [(x0, y0, x1, y1)] (full-res px, bottom-left origin) of the drawings on the sheet."""
    if arr is None:
        return []
    full_h, full_w = arr.shape[:2]
    small, f = _downsample(arr)
    fg = foreground(small, threshold)
    if not fg.any():
        return []
    h, w = fg.shape
    r = max(1, int(round(max(h, w) * 0.006)))         # close small breaks in thin line art
    dil = dilate(fg, r)
    gap = max(2, int(round(max(h, w) * 0.012)))
    boxes = []
    for cx0, cy0, cx1, cy1 in xy_cut(dil, gap):
        cell = dil[cy0:cy1, cx0:cx1]
        for bx0, by0, bx1, by1, area in components(cell):
            boxes.append([cx0 + bx0, cy0 + by0, cx0 + bx1, cy0 + by1, area])
    # merge overlapping boxes (a part inside another drawing's box belongs to it)
    merged = True
    while merged:
        merged = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                if _overlap(boxes[i], boxes[j]):
                    a, b = boxes[i], boxes[j]
                    boxes[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]), a[4] + b[4]]
                    del boxes[j]
                    merged = True
                    break
            if merged:
                break
    if not boxes:
        return []
    big = max((b[2] - b[0]) * (b[3] - b[1]) for b in boxes)
    boxes = [b for b in boxes if (b[2] - b[0]) * (b[3] - b[1]) >= big * min_frac]
    out = []
    bg = background(arr)                         # border only: cheap at full resolution
    for b in boxes:
        # back to the un-dilated drawing, then to full resolution, tightened on the full-res mask
        x0, y0, x1, y1 = b[0], b[1], b[2], b[3]
        sub = fg[y0:y1, x0:x1]
        ys = np.nonzero(sub.any(axis=1))[0]
        xs = np.nonzero(sub.any(axis=0))[0]
        if len(xs) == 0:
            continue
        x0, x1 = x0 + xs[0], x0 + xs[-1] + 1
        y0, y1 = y0 + ys[0], y0 + ys[-1] + 1
        X0, Y0 = max(0, (x0 - 1) * f), max(0, (y0 - 1) * f)
        X1, Y1 = min(full_w, (x1 + 1) * f), min(full_h, (y1 + 1) * f)
        if f > 1:
            fm = _denoise(foreground(arr[Y0:Y1, X0:X1], threshold)) if threshold is not None else \
                _fg_like(arr, X0, Y0, X1, Y1, bg)
            ys = np.nonzero(fm.any(axis=1))[0]
            xs = np.nonzero(fm.any(axis=0))[0]
            if len(xs):
                X0, X1, Y0, Y1 = X0 + xs[0], X0 + xs[-1] + 1, Y0 + ys[0], Y0 + ys[-1] + 1
        out.append((int(X0), int(Y0), int(X1), int(Y1)))
    out.sort(key=lambda b: (b[0], b[1]))
    return out


def _fg_like(arr, X0, Y0, X1, Y1, bg):
    """Full-res foreground of a crop, with the background (colour, noise, transparent) of the whole sheet."""
    col, noise, transparent = bg
    sub = arr[Y0:Y1, X0:X1]
    if transparent:
        return sub[:, :, 3] > 0.15
    d = np.abs(sub[:, :, :3] - col).max(axis=2)
    return _denoise(d > max(0.08, min(0.35, noise * 1.5 + 0.05)))


def _denoise(m):
    """Drop isolated speckles: keep a pixel when at least 4 of its 3x3 neighbourhood are on."""
    if m.shape[0] < 3 or m.shape[1] < 3:
        return m
    a = np.pad(m.astype(np.int16), 1)
    n = sum(a[1 + dy:a.shape[0] - 1 + dy, 1 + dx:a.shape[1] - 1 + dx] for dy in (-1, 0, 1) for dx in (-1, 0, 1))
    return m & (n >= 4)


def guess_views(boxes, filename=""):
    """A view name for every box, from the layout (and the file name when there's a single box)."""
    n = len(boxes)
    if n == 0:
        return []
    if n == 1:
        from .refs import guess_view
        return [guess_view(filename) if filename else 'FRONT']
    hts = [b[3] - b[1] for b in boxes]
    tall = max(range(n), key=lambda i: hts[i])

    def vov(a, b):        # vertical overlap fraction (of the shorter)
        lo, hi = max(a[1], b[1]), min(a[3], b[3])
        return max(0, hi - lo) / max(1, min(a[3] - a[1], b[3] - b[1]))

    row = sorted([i for i in range(n) if vov(boxes[i], boxes[tall]) > 0.5], key=lambda i: boxes[i][0])
    names = [None] * n
    order = iter(['FRONT', 'RIGHT', 'BACK', 'LEFT'])
    used = set()
    for i in row:
        if hts[i] < 0.7 * hts[tall] and 'TOP' not in used:
            names[i] = 'TOP'
            used.add('TOP')
            continue
        v = next(order, None)
        if v is None:
            v = 'TOP' if 'TOP' not in used else 'BOTTOM'
        names[i] = v
        used.add(v)
    for i in range(n):
        if names[i] is None:
            names[i] = 'TOP' if 'TOP' not in used else ('BOTTOM' if 'BOTTOM' not in used else 'TOP')
            used.add(names[i])
    return names
