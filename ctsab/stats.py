"""Standard-library statistics for the paired design."""
from __future__ import annotations

import math
import random
from fractions import Fraction

# ------------------------------------------------------------------ Student t

def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for the incomplete beta (Lentz's method)."""
    tiny, eps = 1e-300, 3e-16
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 400):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lbt) * _betacf(b, a, 1 - x) / b


def t_cdf(t: float, df: float) -> float:
    x = df / (df + t * t)
    p = 0.5 * betainc(df / 2, 0.5, x)
    return 1 - p if t > 0 else p


def t_quantile(p: float, df: float) -> float:
    lo, hi = -1e3, 1e3
    for _ in range(200):
        mid = (lo + hi) / 2
        if t_cdf(mid, df) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


# ------------------------------------------------------------------ paired mean

def mean(xs):
    return sum(xs) / len(xs)


def sd(xs):
    m = mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def paired_t_ci(d: list[float], level: float = 0.95) -> dict:
    n = len(d)
    if n < 2:
        return {"n": n, "mean": (d[0] if d else None), "lo": None, "hi": None}
    m, s = mean(d), sd(d)
    tq = t_quantile(1 - (1 - level) / 2, n - 1)
    half = tq * s / math.sqrt(n)
    return {"n": n, "mean": m, "sd": s, "t": tq, "lo": m - half, "hi": m + half}


# ------------------------------------------------------------------ sign-flip

def _grid(d: list[float], k: int = 12) -> list[int] | None:
    out = []
    for x in d:
        y = abs(x) * k
        if abs(y - round(y)) > 1e-9:
            return None
        out.append(int(round(y)))
    return out


def sign_flip_p(d: list[float], mc: int = 200_000, seed: int = 0) -> dict:
    """Two-sided P(|sum of sign-flipped d| >= |observed sum|) under H0 of symmetry."""
    n = len(d)
    if n == 0:
        return {"p": None, "method": "none"}
    obs = abs(sum(d))
    g = _grid(d)
    if g is not None:
        # Exact by dynamic programming over integer sums.
        dist = {0: 1}
        for v in g:
            nxt: dict[int, int] = {}
            for s, c in dist.items():
                nxt[s + v] = nxt.get(s + v, 0) + c
                nxt[s - v] = nxt.get(s - v, 0) + c
            dist = nxt
        o = int(round(obs * 12))
        hits = sum(c for s, c in dist.items() if abs(s) >= o)
        return {"p": hits / 2 ** n, "method": "exact (dynamic programming)"}
    if n <= 18:
        hits = 0
        for mask in range(2 ** n):
            s = sum(-x if (mask >> i) & 1 else x for i, x in enumerate(d))
            if abs(s) >= obs - 1e-12:
                hits += 1
        return {"p": hits / 2 ** n, "method": "exact (enumeration)"}
    rng = random.Random(seed)
    hits = 0
    for _ in range(mc):
        s = sum(x if rng.random() < 0.5 else -x for x in d)
        if abs(s) >= obs - 1e-12:
            hits += 1
    return {"p": (hits + 1) / (mc + 1), "method": f"Monte Carlo {mc} flips, seed {seed}"}


# ------------------------------------------------------------------ multiplicity

def holm(pvals: dict[str, float | None]) -> dict[str, float | None]:
    items = sorted([(p, k) for k, p in pvals.items() if p is not None])
    m = len(items)
    out: dict[str, float | None] = {k: None for k in pvals}
    running = 0.0
    for i, (p, k) in enumerate(items):
        running = max(running, min(1.0, (m - i) * p))
        out[k] = running
    return out


# ------------------------------------------------------------------ proportions

def wilson(k: int, n: int, z: float = 1.959963984540054) -> tuple[float | None, float | None]:
    if n == 0:
        return None, None
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, centre - half), min(1.0, centre + half)


def binom_upper_tail(k: int, n: int, p: float = 0.5) -> float:
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k, n + 1))


def newcombe_paired(a: int, b: int, c: int, d: int) -> dict:
    """Newcombe (1998) method 10: CI for p1 - p2 with paired binary data.

    a: both resolved, b: ON only, c: OFF only, d: neither.
    """
    n = a + b + c + d
    if n == 0:
        return {"diff": None, "lo": None, "hi": None}
    p1, p2 = (a + b) / n, (a + c) / n
    l1, u1 = wilson(a + b, n)
    l2, u2 = wilson(a + c, n)
    e, f, g, h = a + b, c + d, a + c, b + d
    den = e * f * g * h
    phi = (a * d - b * c) / math.sqrt(den) if den > 0 else 0.0
    D = p1 - p2
    dl = math.sqrt(max(0.0, (p1 - l1) ** 2 - 2 * phi * (p1 - l1) * (u2 - p2) + (u2 - p2) ** 2))
    du = math.sqrt(max(0.0, (u1 - p1) ** 2 - 2 * phi * (u1 - p1) * (p2 - l2) + (p2 - l2) ** 2))
    return {"diff": D, "lo": max(-1.0, D - dl), "hi": min(1.0, D + du), "phi": phi}


def mcnemar_exact(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(0, k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


# ------------------------------------------------------------------ agreement

def cohen_kappa(x: list, y: list) -> float | None:
    pairs = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
    n = len(pairs)
    if n == 0:
        return None
    cats = sorted({a for a, _ in pairs} | {b for _, b in pairs}, key=str)
    po = sum(a == b for a, b in pairs) / n
    pe = sum((sum(a == k for a, _ in pairs) / n) * (sum(b == k for _, b in pairs) / n) for k in cats)
    return None if pe == 1 else (po - pe) / (1 - pe)


def weighted_kappa(x: list, y: list, lo: int = 0, hi: int = 10) -> float | None:
    pairs = [(int(a), int(b)) for a, b in zip(x, y) if a is not None and b is not None]
    n = len(pairs)
    if n == 0:
        return None
    k = hi - lo + 1
    w = lambda i, j: ((i - j) ** 2) / ((k - 1) ** 2)  # noqa: E731
    rx = [sum(a - lo == i for a, _ in pairs) / n for i in range(k)]
    ry = [sum(b - lo == i for _, b in pairs) / n for i in range(k)]
    obs = sum(w(a - lo, b - lo) for a, b in pairs) / n
    exp = sum(w(i, j) * rx[i] * ry[j] for i in range(k) for j in range(k))
    return None if exp == 0 else 1 - obs / exp


def as_fraction_str(x: float) -> str:
    return str(Fraction(x).limit_denominator(24))
