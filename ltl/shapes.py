"""Upraszczanie kształtu trasy (Douglas-Peucker) dla mapy w przeglądarce."""
from __future__ import annotations

import numpy as np


def simplify_shape(shape, tol_m: float = 25.0) -> list:
    """Douglas-Peucker: linia trasy z silnika ma setki tysięcy punktów, a mapa potrzebuje tysięcy.
    Zachowuje kształt z dokładnością `tol_m` metrów (na ekranie niewidoczne)."""
    pts = np.asarray(shape, float)
    n = len(pts)
    if n < 200:
        return [list(p) for p in pts]
    xy = np.column_stack([pts[:, 1] * np.cos(np.radians(pts[:, 0].mean())), pts[:, 0]]) * 111_320.0
    keep = np.zeros(n, bool)
    keep[[0, n - 1]] = True
    stack = [(0, n - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        seg, rest = xy[b] - xy[a], xy[a + 1:b] - xy[a]
        length = float(np.hypot(*seg))
        dist = np.abs(seg[0] * rest[:, 1] - seg[1] * rest[:, 0]) / length if length > 0 else np.hypot(rest[:, 0], rest[:, 1])
        i = int(np.argmax(dist))
        if dist[i] > tol_m:
            m = a + 1 + i
            keep[m] = True
            stack += [(a, m), (m, b)]
    return [list(p) for p in pts[keep]]
