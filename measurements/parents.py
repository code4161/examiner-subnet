import re, json, time, subprocess, os
UA="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"
B="https://data.epo.org/publication-server/rest/v1.2"
def get(url,out):
    if not os.path.exists(out):
        r=subprocess.run(["curl","-s","-A",UA,"-o",out,"-w","%{http_code}",url],capture_output=True,text=True); time.sleep(3)
        if r.stdout!="200": os.remove(out) if os.path.exists(out) else None; return None
    t=open(out,encoding="utf-8",errors="replace").read()
    return t if t.lstrip().startswith("<?xml") else None
def srep(x):
    m=re.search(r'<srep-citations>(.*?)</srep-citations>',x,re.S)
    return set(re.findall(r'patcit dnum="([^"]+)"', m.group(1))) if m else set()
def norm(s): return re.sub(r'[A-Z]\d?$','',s)
rows=json.load(open("sample.json"))
for r in rows:
    x=open(f"raw/docs/{r['num']}NWA3.xml").read()
    a3=srep(x); par=re.findall(r'<pnum>(\d+)</pnum>',x)
    pc=set(); found=[]
    for p in par:
        for k in ["A1","A3"]:
            t=get(f"{B}/patents/EP{p}NW{k}/document.xml", f"raw/docs/EP{p}NW{k}.xml")
            if t and srep(t): pc|=srep(t); found.append(f"EP{p}{k}")
    a3n={norm(c) for c in a3}; pcn={norm(c) for c in pc}
    r.update(parents=par, parent_sr=found, a3_pat=len(a3n), overlap=len(a3n&pcn))
    print(r['num'],par,found,len(a3n),len(a3n&pcn),flush=True)
json.dump(rows,open("sample.json","w"),indent=1)
