"""X/Y rate of the examiner's report on NON-divisional EP A2s (2026 A3 publications).
Walks 2026 weekly lists at even steps, keeps A3s without a B620 parent, stops at the target count."""
import re, json, time, subprocess, sys, os, glob
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"
B = "https://data.epo.org/publication-server/rest/v1.2"
def get(url, out):
    if not os.path.exists(out) or os.path.getsize(out) == 0:
        subprocess.run(["curl", "-s", "-L", "-A", UA, "-o", out, url]); time.sleep(3)
    return open(out, encoding="utf-8", errors="replace").read()
target = int(sys.argv[1]) if len(sys.argv) > 1 else 60
weeks = sorted(f.split("/")[-1][:8] for f in glob.glob("raw/weeks/2026*.html"))
cands = []
for w in weeks:
    lst = re.findall(r'(EP\d+)NWA3"', open(f"raw/weeks/{w}.html").read())
    cands += [(w, n) for n in lst[::max(1, len(lst) // 6)][:6]]
rows, seen_div = [], 0
for w, num in cands:
    if len(rows) >= target: break
    x = get(f"{B}/patents/{num}NWA3/document.xml", f"raw/docs/{num}NWA3.xml")
    if "<B620" in x: seen_div += 1; continue
    if "<B405>" not in x: continue
    cits = re.findall(r'<citation id="sr-cit\d+">(.*?)</citation>', x, re.S)
    cats = [(re.search(r'<category>(.*?)</category>', c) or [None, "?"])[1] for c in cits]
    dnums = [m for c in cits for m in re.findall(r'dnum="([^"]+)"', c)]
    r = dict(num=num, week=w, n=len(cits), X=sum("X" in c for c in cats), Y=sum("Y" in c for c in cats),
             npl=sum(1 for c in cits if not c.lstrip().startswith("<patcit")), cats=cats, dnums=dnums)
    rows.append(r); print(json.dumps(r), flush=True)
json.dump(rows, open("nondiv.json", "w"), indent=1)
xy = sum(1 for r in rows if r["X"] + r["Y"] > 0); x1 = sum(1 for r in rows if r["X"] > 0)
print(f"non-divisional {len(rows)} (divisionals skipped {seen_div}); cases with X or Y {xy} ({xy/len(rows):.2f}); with X {x1} ({x1/len(rows):.2f}); citations {sum(r['n'] for r in rows)}; X {sum(r['X'] for r in rows)}; Y {sum(r['Y'] for r in rows)}; NPL {sum(r['npl'] for r in rows)}")
