import re, json, time, subprocess, sys, os
UA="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"
B="https://data.epo.org/publication-server/rest/v1.2"
def get(url, out):
    if not os.path.exists(out) or os.path.getsize(out)==0:
        subprocess.run(["curl","-s","-L","-A",UA,"-o",out,url]); time.sleep(3)
    return open(out,encoding="utf-8",errors="replace").read()
weeks=sys.argv[1].split(","); per=int(sys.argv[2])
rows=[]
for w in weeks:
    lst=re.findall(r'(EP\d+)NWA3', open(f"raw/weeks/{w}.html").read())
    step=max(1,len(lst)//per)
    for num in lst[::step][:per]:
        x=get(f"{B}/patents/{num}NWA3/document.xml", f"raw/docs/{num}NWA3.xml")
        d=lambda tag: (re.search(rf'<{tag}>.*?<date>(\d+)</date>', x, re.S) or [None,None])[1]
        pri=re.findall(r'<B320><date>(\d+)</date>', x)
        ipc=(re.search(r'classification-ipcr sequence="1"><text>(\S+)', x) or [None,""])[1]
        cits=re.findall(r'<citation id="sr-cit\d+">(.*?)</citation>', x, re.S)
        cats=[]; pat=npl=0
        for c in cits:
            cat=(re.search(r'<category>(.*?)</category>', c) or [None,"?"])[1]
            cats.append(cat)
            if c.lstrip().startswith('<patcit'): pat+=1
            else: npl+=1
        rows.append(dict(num=num, week=w, a2=d("B430"), a3=d("B405"), filing=d("B220"), prio=min(pri) if pri else None,
            divisional=('<B620' in x), ipc=ipc, n=len(cits), cats=cats, pat=pat, npl=npl,
            X=sum('X' in c for c in cats), Y=sum('Y' in c for c in cats), A=sum(set(c.split(','))=={'A'} or c.startswith('A') for c in cats)))
        print(json.dumps(rows[-1]), flush=True)
json.dump(rows, open("sample.json","w"), indent=1)
