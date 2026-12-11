"""Does a stronger search hit more of the examiner's X/Y citations than a weak one?

Settled non-divisional cases from nondiv.json (the examiner's A3 is known). For each case the A2's
claim 1 and the earliest priority date go to two arms of the claude CLI with web search:
  weak   one search, numbers read off the results page
  strong an agent with up to 12 searches and page reads
Each arm returns up to 10 publication numbers dated before priority. A hit is a number whose
kind-free form equals an examiner X or Y citation. Runs that touch the target's own number are
flagged as leaked and reported apart, because the A3 is public now.

Usage: python3 -I spread.py N   (N cases, default 10). Writes spread.json, prints the summary."""
import json, os, re, subprocess, sys, time

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"
B = "https://data.epo.org/publication-server/rest/v1.2"
MODEL = os.environ.get("SPREAD_MODEL", "sonnet")


def get(url, out):
    if not os.path.exists(out) or os.path.getsize(out) == 0:
        subprocess.run(["curl", "-s", "-L", "-A", UA, "-o", out, url]); time.sleep(3)
    return open(out, encoding="utf-8", errors="replace").read()


def norm(p):
    """Kind-free key. EPO writes a US application as US + year + 6 digits (US2021123146); USPTO
    and search engines write year + 7 (US20210123146A1). Both become the 7-digit form."""
    p = re.sub(r"[A-Z]\d?$", "", p.strip().upper().replace(" ", "").replace("-", "").replace("/", ""))
    m = re.fullmatch(r"US((?:19|20)\d\d)(\d{6})", p)
    return f"US{m.group(1)}0{m.group(2)}" if m else p


def claim1(num):
    x = get(f"{B}/patents/{num}NWA2/document.xml", f"raw/docs/{num}NWA2.xml")
    m = re.search(r'<claim id="c-en-0001"[^>]*>(.*?)</claim>', x, re.S) or re.search(r'<claim [^>]*num="0001"[^>]*>(.*?)</claim>', x, re.S)
    if not m:
        return None, None
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(1))).strip()
    pri = re.findall(r"<B320><date>(\d+)</date>", x)
    return text, (min(pri) if pri else None)


PROMPT = {
    "weak": ("Run exactly ONE web search for prior art against the patent claim below, then answer from that one "
             "results page only. Do not fetch any page."),
    "strong": ("Search the web for prior art against the patent claim below. Use up to 12 searches and read pages "
               "as needed. Look for documents that disclose every feature of the claim, or most of them."),
}
TAIL = ("\n\nRules: return only documents published before {pri}. Never look up, open or cite {num} or any page "
        "about it or its family. Answer with JSON only: {{\"numbers\": [up to 10 patent publication numbers such as "
        "US2019182740A1 or EP3799455A1, best first]}}.\n\nClaim 1 of {num}:\n{claim}")


def run(arm, num, pri, claim):
    tools = "WebSearch" if arm == "weak" else "WebSearch,WebFetch"
    cmd = ["claude", "-p", PROMPT[arm] + TAIL.format(pri=pri, num=num, claim=claim[:3000]), "--model", MODEL,
           "--allowedTools", tools, "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
           "--output-format", "stream-json", "--verbose"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    out = p.stdout
    tool_text = " ".join(l for l in out.splitlines() if '"tool_use"' in l)
    leaked = bool(re.search(re.escape(num[2:]), tool_text))
    final = ""
    for line in out.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "result":
            final = ev.get("result") or ""
    m = re.search(r"\{.*\}", final, re.S)
    nums = []
    if m:
        try:
            nums = json.loads(m.group(0)).get("numbers", [])[:10]
        except ValueError:
            pass
    return dict(numbers=nums, leaked=leaked, searches=tool_text.count('"WebSearch"'), ok=p.returncode == 0)


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    cases = [r for r in json.load(open("nondiv.json")) if r["X"] + r["Y"] > 0 and r["dnums"]]
    done = json.load(open("spread.json")) if os.path.exists("spread.json") else []
    have = {d["num"] for d in done}
    for r in cases:
        if len(done) >= n:
            break
        if r["num"] in have:
            continue
        claim, pri = claim1(r["num"])
        if not claim or not pri:
            continue
        x3 = open(f"raw/docs/{r['num']}NWA3.xml", encoding="utf-8", errors="replace").read()
        gold = set()
        for c in re.findall(r'<citation id="sr-cit\d+">(.*?)</citation>', x3, re.S):
            cat = (re.search(r"<category>(.*?)</category>", c) or [None, ""])[1]
            if "X" in cat or "Y" in cat:
                gold |= {norm(d) for d in re.findall(r'dnum="([^"]+)"', c)}
        if not gold:
            continue
        row = dict(num=r["num"], pri=pri, gold=sorted(gold))
        for arm in ("weak", "strong"):
            res = run(arm, r["num"], pri, claim)
            res["hits"] = sorted(gold & {norm(x) for x in res["numbers"]})
            row[arm] = res
        done.append(row); json.dump(done, open("spread.json", "w"), indent=1)
        print(json.dumps({k: row[k] for k in ("num",)} | {a: (len(row[a]["hits"]), len(row[a]["numbers"]), row[a]["leaked"]) for a in ("weak", "strong")}), flush=True)
    clean = [d for d in done if not d["weak"]["leaked"] and not d["strong"]["leaked"]]
    for label, rows in (("all", done), ("no leak", clean)):
        if not rows:
            continue
        g = sum(len(d["gold"]) for d in rows)
        w = sum(len(d["weak"]["hits"]) for d in rows); s = sum(len(d["strong"]["hits"]) for d in rows)
        wc = sum(1 for d in rows if d["weak"]["hits"]); sc = sum(1 for d in rows if d["strong"]["hits"])
        print(f"{label}: cases {len(rows)}, examiner X/Y numbers {g}; weak hits {w} ({wc} cases); strong hits {s} ({sc} cases)")


if __name__ == "__main__":
    main()
