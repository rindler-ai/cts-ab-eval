#!/usr/bin/env python3
"""Power for the confirmation (pool 2), with the signed analysis's own interval and classifier
(ctsab.stats.paired_t_ci, ctsab.analysis.classify, DELTA +20). Model as PREREG section 2: task difficulty logit
~ N(mu, sd) with mu set so OFF's mean rate is the given base; the variant adds a constant on the logit scale chosen so
its mean rate is base + effect; each run an independent Bernoulli. Assumptions, not measurements.
   CTS_AB_HARNESS=<harness> python3 -I confirm/power.py"""
import math, os, random, statistics, sys
sys.path.insert(0, os.environ.get('CTS_AB_HARNESS') or sys.exit('set CTS_AB_HARNESS to the harness checkout'))
from ctsab import stats
from ctsab.analysis import classify, estimate

def sig(x): return 1 / (1 + math.exp(-x))

def mean_rate(mu, sd, shift, rng_pts):
    return statistics.fmean(sig(mu + shift + sd * z) for z in rng_pts)

def solve(target, sd, pts, shift=0.0, lo=-12, hi=12):
    for _ in range(60):
        mid = (lo + hi) / 2
        if mean_rate(mid if shift == 0 else shift, sd, 0 if shift == 0 else mid, pts) < target: lo = mid
        else: hi = mid
    return (lo + hi) / 2

def sim(n, reps, base, effect, sd, R, seed):
    rng = random.Random(seed)
    pts = [rng.gauss(0, 1) for _ in range(20000)]
    mu = solve(base, sd, pts)
    shift = 0.0 if effect == 0 else solve(base + effect, sd, pts, shift=mu)
    out = {'YES': 0, 'HARM': 0, 'NO LARGE BENEFIT': 0, 'INCONCLUSIVE': 0}; hw = []
    for _ in range(R):
        d = []
        for _ in range(n):
            z = rng.gauss(0, 1)
            p0, p1 = sig(mu + sd * z), sig(mu + shift + sd * z)
            on = [rng.random() < p1 for _ in range(reps)]; off = [rng.random() < p0 for _ in range(reps)]
            d.append(statistics.fmean(on) - statistics.fmean(off))
        e = estimate(d)
        if e['lo'] is not None:
            hw.append((e['hi'] - e['lo']) / 2)
        out[classify(e)] += 1
    return {k: round(100 * v / R) for k, v in out.items()}, round(statistics.median(hw), 1)

if __name__ == '__main__':
    R = 1000
    print(f'base OFF 40 pct; R={R} per cell; class share and median CI half-width (points)')
    for sd in (1.5, 3.0):
        for n in (40, 50, 60):
            for reps in (1, 2):
                row = []
                for eff in (0.0, 0.20, 0.30):
                    cls, hw = sim(n, reps, 0.40, eff, sd, R, seed=hash((sd, n, reps, eff)) & 0xffff)
                    row.append(f"eff+{int(eff*100)}: YES {cls['YES']}% NLB {cls['NO LARGE BENEFIT']}% hw {hw}")
                print(f'sd {sd} n {n} x{reps} | ' + ' | '.join(row), flush=True)
