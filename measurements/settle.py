"""How many open EP A2s (no A3 yet) get their search report before a date.
Empirical A2->A3 delays from the 2025 cohorts, conditioned on each open A2's current age."""
import re, glob, datetime, sys
D = lambda s: datetime.date(int(s[:4]), int(s[4:6]), int(s[6:8]))
a2, a3 = {}, {}
for f in sorted(glob.glob("raw/weeks/*.html")):
    d = f.split("/")[-1][:8]; t = open(f).read()
    for n in re.findall(r'(EP\d+)NWA2"', t): a2[n] = d
    for n in re.findall(r'(EP\d+)NWA3"', t): a3[n] = d
last = max(f.split("/")[-1][:8] for f in glob.glob("raw/weeks/*.html"))
today = D(sys.argv[1]) if len(sys.argv) > 1 else D(last)
until = D(sys.argv[2]) if len(sys.argv) > 2 else datetime.date(2027, 1, 9)
# reference cohort: 2025 A2s, follow-up to the last list; delays censored at the window end
ref = [n for n, d in a2.items() if d.startswith("2025")]
delays = [(D(a3[n]) - D(a2[n])).days for n in ref if n in a3 and a3[n] > a2[n]]
n_ref = len(ref)
def surv(x):  # share of the reference cohort still without A3 after x days
    return 1 - sum(1 for v in delays if v <= x) / n_ref
open_ = [n for n, d in a2.items() if d >= "20260601" and n not in a3]
exp = 0.0; rows = {}
for n in open_:
    age = (D(last) - D(a2[n])).days
    horizon = (until - D(last)).days
    s0, s1 = surv(age), surv(age + horizon)
    p = (s0 - s1) / s0 if s0 > 0 else 0.0
    exp += p
    m = a2[n][:6]; r = rows.setdefault(m, [0, 0.0]); r[0] += 1; r[1] += p
print(f"last weekly list {last}; settle-by {until}; reference 2025 A2s {n_ref}, with A3 {len(delays)}")
print("A2 month  open(no A3)  expected A3 by settle-by  share")
for m in sorted(rows):
    c, e = rows[m]; print(f"{m}      {c:5d}        {e:7.1f}            {e/c:.2f}")
print(f"total open {len(open_)}, expected to settle {exp:.0f}")
