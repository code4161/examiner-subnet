import re,glob,collections,statistics,datetime
weeks=sorted(glob.glob("raw/weeks/*.html")); W={}
for f in weeks:
    d=f.split('/')[-1][:8]; W[d]=collections.Counter(re.sub(r'^EP\d+','',m) for m in re.findall(r'patents/(EP\d+[A-Z0-9]+)"',open(f).read()))
a2w={}; a3w={}
for f in weeks:
    d=f.split('/')[-1][:8]; t=open(f).read()
    for n in re.findall(r'(EP\d+)NWA2"',t): a2w[n]=d
    for n in re.findall(r'(EP\d+)NWA3"',t): a3w[n]=d
print("weeks",len(W),min(W),max(W))
by_m=collections.defaultdict(collections.Counter)
for d,c in W.items(): by_m[d[:6]].update({k:v for k,v in c.items()})
print("month  A1  A2  A3  A2share(A1+A2)")
for m in sorted(by_m): c=by_m[m]; print(m,c['NWA1'],c['NWA2'],c['NWA3'],round(c['NWA2']/(c['NWA1']+c['NWA2']),3))
for y in ["2025","2026"]:
    ws=[c for d,c in W.items() if d.startswith(y)]
    a1=sum(c['NWA1'] for c in ws); a2=sum(c['NWA2'] for c in ws); a3=sum(c['NWA3'] for c in ws)
    print(y,len(ws),"weeks A1",a1,"A2",a2,"A3",a3,"A2/wk",round(a2/len(ws),1),"share",round(a2/(a1+a2),3))
D=lambda s: datetime.date(int(s[:4]),int(s[4:6]),int(s[6:]))
# delay for A2 published in 2025 H1 (cohort with >=17 months follow-up)
for lo,hi in [("20250101","20250630"),("20250701","20251231")]:
    coh=[n for n,d in a2w.items() if lo<=d<=hi]
    dl=[(D(a3w[n])-D(a2w[n])).days for n in coh if n in a3w and a3w[n]>a2w[n]]
    q=statistics.quantiles(dl,n=10) if len(dl)>9 else []
    print(f"A2 cohort {lo}-{hi}: {len(coh)} A2s, {len(dl)} got A3 in window ({round(len(dl)/len(coh),3)}), median days {statistics.median(dl)}, p10 {q[0]:.0f} p90 {q[-1]:.0f}, share<=90d {round(sum(x<=90 for x in dl)/len(dl),3)}")
