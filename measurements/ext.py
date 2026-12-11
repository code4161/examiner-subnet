import re,json,os,time,subprocess,random,glob
UA="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"; B="https://data.epo.org/publication-server/rest/v1.2"
def get(url,out):
    if not os.path.exists(out):
        r=subprocess.run(["curl","-s","-A",UA,"-o",out,"-w","%{http_code}",url],capture_output=True,text=True); time.sleep(3)
        if r.stdout!="200":
            if os.path.exists(out): os.remove(out)
            return None
    t=open(out,encoding="utf-8",errors="replace").read()
    return t if t.lstrip().startswith("<?xml") else None
norm=lambda s: re.sub(r'[A-Z]\d?$','',s)
def cites(x):
    m=re.search(r'<srep-citations>(.*?)</srep-citations>',x,re.S)
    s=set(re.findall(r'patcit dnum="([^"]+)"',m.group(1))) if m else set()
    m=re.search(r'<B560>(.*?)</B560>',x,re.S)
    if m: s|={c+n for c,n in re.findall(r'<country>(\w+)</country><doc-number>(\w+)</doc-number>',m.group(1))}
    return {norm(c) for c in s}
rows=json.load(open("sample.json"))
for r in rows:
    x=open(f"raw/docs/{r['num']}NWA3.xml").read(); a3=cites(x)
    a2=get(f"{B}/patents/{r['num']}NWA2/document.xml",f"raw/docs/{r['num']}NWA2.xml")
    r['claim1_in_A2']=bool(a2 and re.search(r'<claim id="c-en-0001" num="0001">|<claim id="c-\w\w-0001"',a2))
    r['a2_has_srep']=bool(a2 and '<srep-citations' in a2)
    pc=set(); found=[]
    for p in r['parents']:
        for k in ["A1","A3","A4","B1","B2"]:
            t=get(f"{B}/patents/EP{p}NW{k}/document.xml",f"raw/docs/EP{p}NW{k}.xml")
            if t and cites(t): pc|=cites(t); found.append(f"EP{p}{k}")
    r['parent_docs']=found; r['overlap2']=len(a3&pc); r['a3_patn']=len(a3)
    print(r['num'],r['claim1_in_A2'],found,len(a3),len(a3&pc),flush=True)
json.dump(rows,open("sample.json","w"),indent=1)
# divisional share among A2 vs A1, random 2026 weeks
random.seed(1); ws=sorted(glob.glob("raw/weeks/2026*.html"))
res={"A2":[0,0],"A1":[0,0]}
for k,n in [("A2",40),("A1",20)]:
    pool=[]
    for f in ws: pool+= re.findall(rf'(EP\d+)NW{k}"',open(f).read())
    for num in random.sample(pool,n):
        t=get(f"{B}/patents/{num}NW{k}/document.xml",f"raw/docs/{num}NW{k}.xml")
        if t: res[k][0]+=1; res[k][1]+=('<B620' in t)
print("divisional share (checked, divisional):",res)
