"""When is the examiner's report public? For every cached A3, the A2 date (B430), the date the report
was mailed to the applicant (date-search-report-mailed) and the A3 date (B405). Prints the gaps and,
for each A2 age at which a one-day round opens, the share of questions still clean (report not yet
mailed at the close) and the share clean and settled within 14, 21, 28 and 60 days.
Run from this folder after the other probes have filled raw/docs."""
import datetime as dt
import glob
import re
import statistics as st


def d(s):
    return dt.date(int(s[:4]), int(s[4:6]), int(s[6:8]))


rows = []
for f in glob.glob("raw/docs/*NWA3.xml"):
    t = open(f, encoding="utf-8", errors="replace").read()
    a3 = re.search(r"<B405>\s*<date>(\d{8})", t)
    a2 = re.search(r"<B430>\s*<date>(\d{8})", t)
    m = re.search(r"<date-search-report-mailed>\s*<date>(\d{8})", t)
    if a3 and a2 and m:
        rows.append(((d(m.group(1)) - d(a2.group(1))).days, (d(a3.group(1)) - d(a2.group(1))).days))
n = len(rows)
q = lambda x: (min(x), st.quantiles(x, n=10)[0], st.median(x), st.quantiles(x, n=10)[-1], max(x))
print("cases", n)
print("A2 to mailed (min, p10, median, p90, max)", q([m for m, _ in rows]))
print("mailed to A3", q([a - m for m, a in rows]))
print("A2 to A3", q([a for _, a in rows]))
print("age  clean%  settled within 14, 21, 28, 60 days (% of all)")
for age in range(0, 80, 5):
    clean = [(m, a) for m, a in rows if m > age + 1]
    print(f"{age:3d}  {100 * len(clean) / n:5.1f}", *(f"{100 * sum(1 for m, a in clean if a <= age + h) / n:5.1f}" for h in (14, 21, 28, 60)))
