#!/usr/bin/env python3
"""/market-research: set up a run, merge the agents' files, build the report.

Usage:
  market.py init  <run> "<Market>" <YYYY-MM-DD> [--geo "<geography>"] [--years "<time frame>"]
                  [--include "<in scope>"] [--exclude "<out of scope>"] [--q "<question>"]...
  market.py merge <run>                 writes market.json and raw/digest.md
  market.py build <run> [--open]        link check, HTML report and PDF

Standard library only (Python 3.8+).
"""
import argparse
import html
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_links  # noqa: E402

AGENTS = ["size", "segments", "buyers", "players", "entrants", "pricing", "forces", "deals"]
STATUSES = {"verified", "single_source", "estimate", "conflict", "not_found"}


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #

def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60] or "market"


def title_slug(s):
    return "-".join(w[:1].upper() + w[1:] for w in re.split(r"[^A-Za-z0-9]+", s) if w)[:70] or "Market"


def load_json(p):
    """Read an agent file, repairing common slips (code fences, trailing commas)."""
    try:
        t = Path(p).read_text(encoding="utf-8")
    except Exception:
        return None
    t = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", t.strip())
    for attempt in (t, re.sub(r",\s*([}\]])", r"\1", t)):
        try:
            return json.loads(attempt)
        except Exception:
            continue
    m = re.search(r"\{.*\}", t, re.S)
    if m:
        try:
            return json.loads(re.sub(r",\s*([}\]])", r"\1", m.group(0)))
        except Exception:
            pass
    print(f"PROBLEM: could not read {Path(p).name}")
    return None


def is_fact(o):
    return isinstance(o, dict) and "status" in o and ("value" in o or o.get("status") == "not_found")


def norm_fact(o):
    if not is_fact(o):
        return o
    if o.get("status") not in STATUSES:
        o["status"] = "single_source" if o.get("sources") else "not_found"
    o["sources"] = [s for s in (o.get("sources") or []) if isinstance(s, dict) and s.get("url")]
    for s in o["sources"]:
        t = str(s.get("tier", "")).upper().replace("T", "")
        s["tier"] = int(t) if t.isdigit() else 3
    if o["status"] not in ("not_found", "estimate") and not o["sources"]:
        o["status"] = "not_found" if o.get("value") in (None, "") else "estimate"
    if o.get("value") in (None, "") and o["status"] != "not_found":
        o["status"] = "not_found"
    return o


def host(u):
    try:
        h = urlsplit(u).netloc.lower()
        return h[4:] if h.startswith("www.") else h
    except Exception:
        return ""


def corroborate(o):
    """Source rule: verified = 2 sources from different sites (not both Tier 3), or one Tier-1 source."""
    if not is_fact(o) or o["status"] in ("not_found", "estimate", "conflict"):
        return
    hosts = {host(s["url"]) for s in o["sources"]}
    tiers = [s.get("tier", 3) for s in o["sources"]]
    if len(hosts) >= 2 and min(tiers) <= 2:
        o["status"] = "verified"
    elif any(t == 1 for t in tiers) and len(hosts) == 1 and o["status"] == "verified":
        pass  # an official source for a self-description stays verified
    elif o["status"] == "verified" and len(hosts) < 2 and not any(t == 1 for t in tiers):
        o["status"] = "single_source"


def walk_facts(o, path="", out=None):
    out = [] if out is None else out
    if is_fact(o):
        out.append((path, o))
        return out
    if isinstance(o, dict):
        for k, v in o.items():
            walk_facts(v, f"{path}.{k}" if path else k, out)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            walk_facts(v, f"{path}[{i}]", out)
    return out


def get_path(d, path):
    cur = d
    for part in re.findall(r"[^.\[\]]+|\[\d+\]", path):
        if part.startswith("["):
            i = int(part[1:-1])
            if not isinstance(cur, list) or i >= len(cur):
                return None, None, None
            parent, key, cur = cur, i, cur[i]
        else:
            if not isinstance(cur, dict) or part not in cur:
                return None, None, None
            parent, key, cur = cur, part, cur[part]
    return parent, key, cur


def num(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    if isinstance(v, str):
        m = re.match(r"^\s*\$?\s*([\d.,]+)\s*([kmbt]|thousand|million|billion|trillion)?", v.lower())
        if m:
            try:
                n = float(m.group(1).replace(",", ""))
            except ValueError:
                return None
            mult = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "billion": 1e9,
                    "t": 1e12, "trillion": 1e12}.get(m.group(2) or "", 1)
            return n * mult
    return None


def fmt_usd(v):
    n = num(v)
    if n is None:
        return str(v) if v not in (None, "") else "Not found"
    for lim, suf in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(n) >= lim:
            x = n / lim
            return f"${x:.1f}{suf}".replace(".0" + suf, suf) if x < 100 else f"${x:.0f}{suf}"
    return f"${n:,.0f}"


# --------------------------------------------------------------------------- #
# init
# --------------------------------------------------------------------------- #

def cmd_init(a):
    run = Path(a.run).resolve()
    raw = run / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    if (run / "market.json").exists():
        (run / "market.json").rename(run / f"market-previous-{int(time.time())}.json")
    req = {"market": a.market, "date": a.date, "geography": a.geo or "Global", "time_frame": a.years or "",
           "include": a.include or "", "exclude": a.exclude or "", "questions": a.q, "started": time.time()}
    (raw / "request.json").write_text(json.dumps(req, ensure_ascii=False, indent=1), encoding="utf-8")
    y = int(a.date[:4])
    tf = a.years or f"{y - 5}–{y + 5} (past 5 years and 5-year forecast)"
    print(f"RUN={run}")
    print("Agent prompt header:")
    print(f"Market: {a.market}\nScope: geography {a.geo or 'Global'}; time frame {tf}"
          + (f"; in scope: {a.include}" if a.include else "") + (f"; out of scope: {a.exclude}" if a.exclude else "")
          + f"\nResearch date: {a.date}\nInvestment window: the 24 months before {a.date}"
          + (f"\nMust answer: {json.dumps(a.q, ensure_ascii=False)}" if a.q else ""))


# --------------------------------------------------------------------------- #
# merge
# --------------------------------------------------------------------------- #

def cmd_merge(a):
    run = Path(a.run).resolve()
    raw = run / "raw"
    req = json.loads((raw / "request.json").read_text(encoding="utf-8"))
    parts = {k: load_json(raw / f"{k}.json") or {} for k in AGENTS}
    missing = [k for k in AGENTS if not parts[k]]

    s, d = parts["size"], parts["deals"]
    M = {"meta": {"market": req["market"], "date": req["date"], "geography": req["geography"],
                  "time_frame": req.get("time_frame", ""), "questions": req.get("questions", []),
                  "missing_agents": missing, "started": req.get("started")},
         "definition": s.get("definition") or {},
         "size": s.get("size") or {},
         "growth": s.get("growth") or {},
         "segments": (parts["segments"].get("segments") or {}),
         "buyers": (parts["buyers"].get("buyers") or {}),
         "players": [],
         "pricing": parts["pricing"].get("pricing") or {},
         "drivers": parts["forces"].get("drivers") or [],
         "barriers": parts["forces"].get("barriers") or [],
         "regulation": parts["forces"].get("regulation") or [],
         "investment": d.get("investment") or {},
         "gaps": d.get("gaps") or [],
         "new_findings": []}

    seen = set()
    for src in (parts["players"], parts["entrants"]):
        for p in src.get("players") or []:
            if not isinstance(p, dict) or not p.get("name"):
                continue
            key = re.sub(r"[^a-z0-9]", "", p["name"].lower())
            if key in seen:
                continue
            seen.add(key)
            p["tier"] = p.get("tier") if p.get("tier") in ("leader", "challenger", "niche", "new_entrant") else "niche"
            M["players"].append(p)

    # dedupe funding rounds
    inv = M["investment"]
    rounds, keys = [], set()
    for r in inv.get("funding_rounds") or []:
        k = (re.sub(r"[^a-z0-9]", "", str(r.get("company", "")).lower()), str(r.get("round", "")).lower()[:8])
        if k in keys:
            continue
        keys.add(k)
        rounds.append(r)
    inv["funding_rounds"] = sorted(rounds, key=lambda r: str(r.get("date", "")), reverse=True)
    inv["acquisitions"] = sorted(inv.get("acquisitions") or [], key=lambda r: str(r.get("date", "")), reverse=True)

    # normalise facts
    for _, f in walk_facts(M):
        norm_fact(f)

    # verifier corrections
    ver = load_json(raw / "verification.json") if (raw / "verification.json").exists() else None
    applied = refused = 0
    if ver:
        for c in ver.get("corrections") or []:
            parent, key, cur = get_path(M, c.get("field_path", ""))
            act = c.get("action")
            if parent is None or not is_fact(cur):
                refused += 1
                continue
            if act == "confirmed":
                add = [x for x in (c.get("sources") or []) if isinstance(x, dict) and x.get("url")]
                have = {x["url"] for x in cur["sources"]}
                cur["sources"] += [x for x in add if x["url"] not in have][:2]
                norm_fact(cur)
                if len({host(x["url"]) for x in cur["sources"]}) >= 2:
                    cur["status"] = "verified"
            elif act == "removed":
                parent[key] = {"value": None, "status": "not_found", "sources": [], "note": c.get("detail", "")}
            elif act == "downgraded":
                if cur["status"] == "verified":
                    cur["status"] = "single_source"
                if c.get("detail"):
                    cur["note"] = c["detail"]
            elif act in ("corrected", "conflict_flagged") and is_fact(c.get("new")):
                new = norm_fact(c["new"])
                if act == "conflict_flagged":
                    new["status"] = "conflict"
                new.setdefault("note", c.get("detail", ""))
                parent[key] = new
            else:
                refused += 1
                continue
            applied += 1
        for nf in ver.get("new_findings") or []:
            if isinstance(nf, dict) and is_fact(nf.get("fact")):
                norm_fact(nf["fact"])
                M["new_findings"].append(nf)
        M["meta"]["verifier_summary"] = ver.get("summary", "")
    M["meta"]["corrections"] = {"applied": applied, "refused": refused}

    an = load_json(newest(raw, "analysis")) if newest(raw, "analysis").exists() else None
    if an:
        M["analysis"] = an.get("analysis", an)

    for _, f in walk_facts(M):
        corroborate(f)

    # size cross-check
    sz = M["size"]
    td = num((sz.get("top_down") or {}).get("result_usd"))
    bu = num((sz.get("bottom_up") or {}).get("result_usd"))
    tam = num((sz.get("tam") or {}).get("value"))
    ests = [num(e.get("size_usd")) for e in sz.get("analyst_estimates") or [] if num(e.get("size_usd"))]
    chk = {"top_down": td, "bottom_up": bu, "tam": tam,
           "analyst_low": min(ests) if ests else None, "analyst_high": max(ests) if ests else None,
           "analyst_median": statistics.median(ests) if ests else None, "analyst_count": len(ests)}
    if td and bu:
        r = max(td, bu) / min(td, bu)
        chk["ratio"] = round(r, 2)
        chk["agree"] = r <= 1.5
    M["size_check"] = chk

    stats(M)
    (run / "market.json").write_text(json.dumps(M, ensure_ascii=False, indent=1), encoding="utf-8")
    write_digest(M, raw / "digest.md")
    st = M["meta"]["stats"]
    print(f"Merged: {st['facts']} facts · {st['sourced_pct']}% sourced · {st['verified_pct']}% verified · "
          f"{len(M['players'])} players · {len(inv.get('funding_rounds') or [])} rounds · {len(M['gaps'])} gaps"
          + (f" · corrections applied {applied}, refused {refused}" if ver else ""))
    if missing:
        print("MISSING AGENTS: " + ", ".join(missing))


def stats(M):
    facts = walk_facts({k: v for k, v in M.items() if k not in ("meta", "analysis")})
    found = [f for _, f in facts if f["status"] != "not_found"]
    n = len(found) or 1
    M["meta"]["stats"] = {"facts": len(found), "not_found": len(facts) - len(found),
                          "sourced_pct": round(100 * sum(1 for f in found if f["sources"]) / n),
                          "verified_pct": round(100 * sum(1 for f in found if f["status"] == "verified") / n),
                          "conflicts": sum(1 for f in found if f["status"] == "conflict")}


def short(v, n=90):
    t = json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v
    return t if len(t) <= n else t[:n - 1] + "…"


def newest(raw, stem):
    """Newest raw/<stem>*.json (agents cannot overwrite, so re-saves get new names)."""
    c = sorted(Path(raw).glob(f"{stem}*.json"), key=lambda f: f.stat().st_mtime)
    return c[-1] if c else Path(raw) / f"{stem}.json"


def write_digest(M, p):
    L = [f"# Digest: {M['meta']['market']} ({M['meta']['geography']}), researched {M['meta']['date']}", "",
         "Format: path | value | status | first source", ""]
    for path, f in walk_facts({k: v for k, v in M.items() if k not in ("meta", "analysis", "size_check")}):
        if f["status"] == "not_found":
            continue
        src = f["sources"][0] if f["sources"] else {}
        L.append(f"- {path} | {short(f.get('value'))} | {f['status']} | "
                 + (f"{src.get('publisher', '')} T{src.get('tier', 3)} {src.get('url', '')}" if src else "no source"))
    sz = M["size"]
    L += ["", "## Analyst estimates"]
    for e in sz.get("analyst_estimates") or []:
        L.append(f"- {e.get('publisher')}: {fmt_usd(e.get('size_usd'))} ({e.get('year')}) → {fmt_usd(e.get('forecast_usd'))} "
                 f"({e.get('forecast_year')}), CAGR {e.get('cagr_pct')}%, {e.get('geography', '')}; {e.get('url', '')}")
    c = M["size_check"]
    L += ["", "## Size check", f"- top-down {fmt_usd(c.get('top_down'))}, bottom-up {fmt_usd(c.get('bottom_up'))}, "
          f"TAM {fmt_usd(c.get('tam'))}, analysts {fmt_usd(c.get('analyst_low'))}–{fmt_usd(c.get('analyst_high'))} "
          f"(median {fmt_usd(c.get('analyst_median'))}, n={c.get('analyst_count')})"]
    for k in ("top_down", "bottom_up"):
        for st in (sz.get(k) or {}).get("steps") or []:
            L.append(f"  - {k}: {st.get('label')}: {st.get('value')} ({st.get('basis', '')})")
    L += ["", "## Players"]
    for i, pl in enumerate(M["players"]):
        L.append(f"- players[{i}] {pl.get('name')} ({pl.get('tier')}): {pl.get('focus', '')}")
    raw = Path(p).parent
    for k in ("features", "news"):
        fp = newest(raw, k)
        if not fp.exists():
            continue
        try:
            X = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:
            continue
        if k == "features":
            L += ["", "## Feature-comparison companies (name | big or small | what it offers | owner)"]
            L += [f"- {c.get('name')} | {c.get('size_class')} | {short(c.get('what'))} | {short(c.get('owner'))}" for c in X.get("companies") or []]
            L += ["", "## Product trends"] + [f"- {x.get('date', '')} {short(x.get('text'), 160)}" for x in X.get("trends") or []]
        else:
            L += ["", "## Recent news"] + [f"- {x.get('date', '')} {x.get('headline', '')}" for x in X.get("items") or []]
    seg = M.get("segments") or {}
    L += ["", "## Segments (name: share)"]
    for sk, sv in seg.items():
        items = sv.get("items") if isinstance(sv, dict) else sv
        if isinstance(items, list):
            L.append(f"- {sk}: " + "; ".join(f"{x.get('name')}: {short((x.get('share_pct') or {}).get('value')) if isinstance(x.get('share_pct'), dict) else ''}" for x in items if isinstance(x, dict)))
    L += ["", "## Gaps"]
    for g in M["gaps"]:
        L.append(f"- {g.get('gap')} ({g.get('kind')})")
    if M["meta"].get("questions"):
        L += ["", "## User questions"] + [f"- {q}" for q in M["meta"]["questions"]]
    p.write_text("\n".join(L), encoding="utf-8")


# --------------------------------------------------------------------------- #
# build
# --------------------------------------------------------------------------- #

class Cites:
    def __init__(self):
        self.list, self.idx = [], {}

    def add(self, s):
        u = s.get("url")
        if not u:
            return None
        if u not in self.idx:
            self.list.append(s)
            self.idx[u] = len(self.list)
        return self.idx[u]


E = html.escape
STATUS_LABEL = {"single_source": "one source", "estimate": "our estimate", "conflict": "sources disagree"}


def cite_html(C, sources):
    nums = sorted({n for n in (C.add(s) for s in sources or []) if n})
    return "".join(f'<a class="cite" href="#src-{n}">{n}</a>' for n in nums)


def fact_tail(C, f):
    """Superscript source numbers and a small status label."""
    if not is_fact(f):
        return ""
    out = cite_html(C, f.get("sources"))
    mark = {"verified": ("●", "Verified: two independent sources"), "single_source": ("◐", "One source"),
            "estimate": ("○", "Our estimate"), "conflict": ("◆", "Sources disagree")}.get(f["status"])
    if mark:
        out += f'<span class="sd sd-{f["status"]}" title="{mark[1]}">{mark[0]}</span>'
    return out


def fv(f, money=False, pct=False):
    if not is_fact(f) or f["status"] == "not_found" or f.get("value") in (None, ""):
        return '<span class="nf">Not found</span>'
    v = f["value"]
    if money:
        return E(fmt_usd(v))
    if pct and num(v) is not None:
        return E(f"{num(v):g}%")
    if isinstance(v, list):
        return E(", ".join(str(x) for x in v))
    if isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) >= 10000:
        return E(f"{v:,.0f}")
    return E(str(v))


def note(f):
    if is_fact(f) and f.get("note") and f["status"] != "not_found":
        return f'<div class="note">{E(f["note"])}</div>'
    return ""


def section(sid, title, body):
    if not body.strip():
        return ""
    return f'<section id="{sid}"><h2>{E(title)}</h2>{body}</section>'


def bullets(items):
    items = [i for i in items if i]
    return "<ul class='pts'>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>" if items else ""


def bars(rows, fmt=lambda v: f"{v:g}%", cap=None):
    """rows = [(label, value, tail_html)] → horizontal bar list."""
    vals = [v for _, v, _ in rows if v is not None]
    if not vals:
        return ""
    top = cap or max(vals) or 1
    out = []
    for label, v, tail in rows:
        w = 0 if v is None else max(1.5, 100 * v / top)
        val = '<span class="nf">Not found</span>' if v is None else E(fmt(v))
        out.append(f'<div class="bar"><div class="bl">{E(label)}</div><div class="bt"><i style="width:{w:.1f}%"></i></div>'
                   f'<div class="bv">{val}{tail}</div></div>')
    return '<div class="bars">' + "".join(out) + "</div>"


def growth_svg(points):
    """points = [(year, usd, is_forecast)] → simple column chart."""
    pts = sorted({p[0]: p for p in points if p[0] and p[1]}.values())
    if len(pts) < 2:
        return ""
    W, H, pad = 720, 220, 30
    mx = max(p[1] for p in pts)
    bw = (W - 2 * pad) / len(pts)
    g = []
    for i, (y, v, fc) in enumerate(pts):
        h = (H - 60) * v / mx
        x = pad + i * bw + bw * 0.18
        cls = "fc" if fc else "hi"
        g.append(f'<rect class="{cls}" x="{x:.1f}" y="{H - 30 - h:.1f}" width="{bw * 0.64:.1f}" height="{h:.1f}"/>'
                 f'<text class="v" x="{x + bw * 0.32:.1f}" y="{H - 36 - h:.1f}">{E(fmt_usd(v))}</text>'
                 f'<text class="y" x="{x + bw * 0.32:.1f}" y="{H - 12}">{y}</text>')
    return (f'<figure class="chart"><svg viewBox="0 0 {W} {H}" role="img" aria-label="Market size by year">'
            + "".join(g) + '</svg><figcaption><i class="k hi"></i>reported <i class="k fc"></i>forecast</figcaption></figure>')


def coverage(v):
    """Short coverage label: '6', '16 source types', '20+ networks', or a count of named items."""
    v = str(v or "").strip()
    lv = v.lower()
    if not v or lv.startswith(("unknown", "not ", "networks not")):
        return "–"
    head = re.split(r"[:;(]", v)[0].strip()
    if re.match(r"\d", head):
        head = re.split(r",| incl| including", head)[0].strip()
        return head if len(head) <= 24 else head[:23] + "…"
    items = [x for x in re.split(r",| plus | and ", re.sub(r"\(.*?\)", "", v)) if x.strip()]
    return f"{len(items)} named" if len(items) > 1 else (head if len(head) <= 24 else head[:23] + "…")


def build_html(M, pdf_name):
    C = Cites()
    m = M["meta"]
    sz, gr, inv = M["size"], M["growth"], M["investment"]
    an = M.get("analysis") or {}
    P = M["players"]
    FE = M.get("features") or {}
    NEWS = (M.get("news") or {}).get("items") or []
    acqs = inv.get("acquisitions") or []
    cos = [c for c in FE.get("companies") or [] if c.get("name")]

    def key(n):
        k = re.sub(r"[^a-z0-9]", "", str(n).lower().split("(")[0])
        return k[:-2] if k.endswith("ai") and len(k) > 5 else k

    # one company list: players + feature-comparison companies, split big vs small
    pmap = {key(p["name"]): p for p in P}
    fmap = {key(c["name"]): c for c in cos}
    allk = list(dict.fromkeys(list(fmap) + list(pmap)))

    def is_big(k):
        c = fmap.get(k)
        if c and c.get("size_class"):
            return c["size_class"] == "big"
        p = pmap.get(k) or {}
        own = str((p.get("ownership") or {}).get("value", "") if isinstance(p.get("ownership"), dict) else p.get("ownership", "")).lower()
        return any(w in own for w in ("public", "acquired", "adobe", "owned by"))
    big = [k for k in allk if is_big(k)]
    small = [k for k in allk if not is_big(k)]
    keycomp = [p for p in P if p["tier"] in ("leader", "challenger")]

    def name_cell(nm, dom):
        ico = f'<img class="clogo" src="https://www.google.com/s2/favicons?domain={E(dom)}&sz=64" alt="">' if dom else ""
        lk = f'<a href="https://{E(dom)}">{E(nm)}</a>' if dom else E(nm)
        return f'<span class="cname">{ico}<b>{lk}</b></span>'
    # ---- at a glance
    tiles = [
        ("Market size (TAM)", fv(sz.get("tam"), money=True), fact_tail(C, sz.get("tam")), sz.get("tam_basis", "")),
        ("Forecast growth", fv(gr.get("forecast_cagr")), fact_tail(C, gr.get("forecast_cagr")), (gr.get("forecast_cagr") or {}).get("note", "")),
        ("Past growth", fv(gr.get("historic_cagr")), fact_tail(C, gr.get("historic_cagr")), (gr.get("historic_cagr") or {}).get("note", "")),
        ("Serviceable market (SAM)", fv(sz.get("sam"), money=True), fact_tail(C, sz.get("sam")), sz.get("sam_basis", "")),
        ("Big companies", str(len(big)), "", "established vendors and suites"),
        ("Small companies", str(len(small)), "", "specialists and new entrants"),
        ("Key competitors", str(len(keycomp)), "", ", ".join(p["name"].split(" (")[0] for p in keycomp[:4])),
        ("Acquisitions", str(len(acqs)), "", "last 24 months"),
    ]
    glance = '<div class="stats">' + "".join(
        f'<div class="stat"><div class="sk">{E(l)}</div><div class="v">{v}{t}</div>'
        + (f'<div class="n">{E(n)}</div>' if n else "") + "</div>" for l, v, t, n in tiles) + "</div>"

    S = []
    # ---- overview
    kf = an.get("key_findings") or []
    body = ""
    if an.get("intro_60s"):
        def _ip(x):
            if isinstance(x, dict):
                pts = x.get("points") or ([x["text"]] if x.get("text") else [])
                return (f'<li><b>{E(str(x.get("label", "")))}</b><ul>' + "".join(f"<li>{E(str(q))}</li>" for q in pts) + "</ul></li>")
            return f"<li>{E(str(x))}</li>"
        body += '<div class="intro"><h3 class="eb">This market in 60 seconds</h3><ul class="il">' + "".join(_ip(x) for x in an["intro_60s"]) + "</ul></div>"
    body += '<div class="block"><h3 class="eb">At a glance</h3>' + glance + "</div>"
    if kf:
        body += '<div class="sumcard verdict"><h3>Key findings</h3>' + bullets([E(x) for x in kf]) + "</div>"
    ans = an.get("answers") or []
    if ans:
        body += "".join(f'<div class="answer"><h3>{E(x.get("question", ""))}</h3>' + bullets([E(b) for b in x.get("answer") or []])
                        + f'<div class="srcline">{cite_html(C, x.get("sources"))}</div></div>' for x in ans)
    S.append(section("overview", "Overview", body))

    # ---- market map
    mm = an.get("market_map") or []
    if mm:
        doms = {key(x.get("name", "")): x.get("domain") for x in list(P) + cos if x.get("domain")}
        body = '<div class="mmap">' + "".join(
            f'<div class="mcat"><h3>{E(str(g.get("category", "")))} <span class="cnt">{len(g.get("vendors") or [])}</span></h3>'
            f'<p class="muted">{E(str(g.get("what", "")))}</p><ul class="mv">'
            + "".join(f'<li>{name_cell(v, doms.get(key(v)))}</li>' for v in g.get("vendors") or []) + "</ul></div>"
            for g in mm) + "</div>"
        S.append(section("map", "Market map", body))

    # ---- where it is going
    body = ""
    pts = [(h.get("year"), num(h.get("size_usd")), False) for h in gr.get("history") or []] + \
          [(h.get("year"), num(h.get("size_usd")), True) for h in gr.get("forecast") or []]
    ch = growth_svg(pts)
    rows = ""
    for k, lab in (("forecast_cagr", "Forecast growth"), ("historic_cagr", "Past 3–5 years")):
        f = gr.get(k)
        if is_fact(f):
            rows += f'<dt>{lab}</dt><dd><b>{fv(f)}</b>{fact_tail(C, f)}{note(f)}' + "".join(
                f'<div class="note">Also: {E(str(x.get("value")))} {cite_html(C, [x.get("source") or {}])}</div>' for x in f.get("alternatives") or []) + "</dd>"
    srcs = [{"url": h.get("url"), "publisher": h.get("publisher", ""), "tier": 3} for h in (gr.get("history") or []) + (gr.get("forecast") or []) if h.get("url")]
    body += '<div class="card block"><h3>Growth</h3>' + ch + (f'<dl class="facts">{rows}</dl>' if rows else "") + \
            (f'<div class="srcline">Chart sources {cite_html(C, srcs)}</div>' if srcs else "") + "</div>"
    tr = FE.get("trends") or []
    if tr:
        body += '<h3 class="subh">Where the products are heading</h3><div class="tgrid">' + "".join(
            f'<div class="trend change"><div class="tmeta"><span class="tag t-change">Product trend</span>{E(str(x.get("date", "")))}</div>'
            f'<div>{E(str(x.get("text", "")))}{cite_html(C, [x.get("source") or {}])}</div></div>' for x in tr) + "</div>"
    hz = {"now": "now", "1-3y": "in 1–3 years", "3y+": "3+ years"}
    if M["drivers"]:
        body += '<h3 class="subh">What is pushing growth</h3><div class="tgrid">' + "".join(
            f'<div class="trend tailwind"><div class="tmeta"><span class="tag t-tailwind">Driver</span>{E(str(x.get("category", "")))} · {E(hz.get(x.get("horizon"), str(x.get("horizon", ""))))}</div>'
            f'<h4>{E(str(x.get("title", "")))}</h4><div>{E(str(x.get("detail", "")))}{fact_tail(C, x.get("fact"))}</div></div>' for x in M["drivers"]) + "</div>"
    if acqs:
        body += '<h3 class="subh">Consolidation: big companies buying specialists</h3><div class="tscroll"><table><tr><th>Date</th><th>Buyer</th><th>Bought</th><th>Value</th></tr>' + "".join(
            f'<tr><td class="n">{E(str(r.get("date", ""))[:7])}</td><td>{E(str(r.get("acquirer", "")))}</td><td>{E(str(r.get("target", "")))}</td>'
            f'<td class="n">{E(fmt_usd(r.get("value_usd"))) if r.get("value_usd") else "<span class=nf>Not disclosed</span>"}{fact_tail(C, r.get("fact"))}</td></tr>'
            for r in acqs) + "</table></div>"
    S.append(section("direction", "Where it's going", body))

    # ---- recent news
    if NEWS:
        catl = {"product": "Product", "acquisition": "Acquisition", "platform": "AI platforms", "regulation": "Regulation", "study": "Study", "other": "Other"}
        items = sorted(NEWS, key=lambda x: str(x.get("date", "")), reverse=True)
        body = '<ol class="news">' + "".join(
            f'<li><div class="nd">{E(str(x.get("date", "")))}</div><div><div class="nh"><b>{E(str(x.get("headline", "")))}</b>'
            f'<span class="tag c-{E(str(x.get("category", "other")))}">{E(catl.get(x.get("category"), "Other"))}</span></div>'
            f'<div class="muted">{E(str(x.get("what", "")))}{cite_html(C, [x.get("source") or {}])}</div></div></li>' for x in items) + "</ol>"
        S.append(section("news", "Recent news", body))

    # ---- players
    def pv(p, k, money=False):
        f = p.get(k)
        return (fv(f, money=money) + fact_tail(C, f)) if is_fact(f) and f["status"] != "not_found" else ""

    tierl = {"leader": "Leader", "challenger": "Challenger", "niche": "Niche", "new_entrant": "New entrant"}

    def clean(v):
        v = str(v or "").strip()
        lv = v.lower()
        return "" if lv in ("unknown", "not found", "n/a", "none") or lv.startswith(("not stated", "unknown", "not shown", "not listed")) else v

    def row(k):
        p, c = dict(pmap.get(k) or {}), fmap.get(k) or {}
        for fk in ("founded", "hq"):
            if is_fact(p.get(fk)) and not clean(p[fk].get("value")):
                p[fk] = None
        nm = p.get("name") or c.get("name")
        dom = p.get("domain") or c.get("domain")
        what = p.get("focus") or c.get("what") or ""
        tier = f'<span class="pill k-{p["tier"]}">{tierl.get(p["tier"], "")}</span>' if p.get("tier") else ""
        fh = " · ".join(x for x in (pv(p, "founded") or E(clean(c.get("founded"))), pv(p, "hq") or E(clean(c.get("hq")))) if x) or '<span class="nf">Not found</span>'
        own = pv(p, "ownership") or E(clean(c.get("owner")))
        size = " · ".join(x for x in (pv(p, "revenue_usd", True) and "revenue " + pv(p, "revenue_usd", True),
                                       pv(p, "market_cap_usd", True) and "value " + pv(p, "market_cap_usd", True),
                                       pv(p, "funding_usd", True) and "raised " + pv(p, "funding_usd", True),
                                       pv(p, "headcount") and pv(p, "headcount") + " staff") if x) or '<span class="nf">Not found</span>'
        price = E(str(c.get("entry_price") or "").replace("unknown", "").strip(" ·")) or '<span class="nf">Not public</span>'
        src = cite_html(C, [c["source"]]) if c.get("source") else ""
        return (f'<tr><td>{name_cell(nm, dom)} {tier}</td><td>{E(str(what))}{src}</td><td>{fh}</td><td>{own or "–"}</td>'
                f'<td>{size}</td><td>{price}</td></tr>')
    head = "<tr><th>Company</th><th>What it offers</th><th>Founded · HQ</th><th>Owner</th><th>Size</th><th>Entry price</th></tr>"
    body = ""
    if keycomp:
        body += '<h3 class="subh">Key competitors</h3><div class="grid3">' + "".join(
            f'<div class="card comp"><div class="ch">{name_cell(p["name"], p.get("domain"))}<span class="pill k-{p["tier"]}">{tierl[p["tier"]]}</span></div>'
            f'<div>{E(str(p.get("focus", "")))}</div><div class="note">{E(str(p.get("why_in_tier", "")))}</div></div>' for p in keycomp) + "</div>"
    if big:
        body += f'<h3 class="subh">Big companies <span class="cnt">{len(big)}</span></h3><div class="tscroll"><table class="pl">{head}' + "".join(row(k) for k in big) + "</table></div>"
    if small:
        body += f'<h3 class="subh">Small companies and new entrants <span class="cnt">{len(small)}</span></h3><div class="tscroll"><table class="pl">{head}' + "".join(row(k) for k in small) + "</table></div>"
    S.append(section("players", "Players", body))

    # ---- product features
    caps = FE.get("capabilities") or []

    def eng(v):
        return coverage(v)
    if caps and cos:
        sym = {"yes": ('<span class="fy" title="Yes">●</span>'), "partial": '<span class="fp" title="Partial">◐</span>',
               "no": '<span class="fn" title="No">○</span>'}
        body = '<div class="tlegend muted"><span><span class="fy">●</span>yes</span><span><span class="fp">◐</span>partial</span><span><span class="fn">○</span>no</span><span><span class="fu">?</span> not shown on the vendor\'s pages</span></div>'
        body += '<div class="tscroll"><table class="fm"><thead><tr><th>Company</th><th>Coverage</th>' + "".join(
            f'<th title="{E(str(c.get("what", "")))}">{E(str(c.get("label", c.get("key", ""))))}</th>' for c in caps) + "</tr></thead>"
        for grp, ks in (("Big companies", big), ("Small companies", small)):
            rows = [fmap[k] for k in ks if k in fmap]
            if not rows:
                continue
            body += f'<tr class="grp"><td colspan="{len(caps) + 2}">{grp}</td></tr>'
            for c in rows:
                sc = c.get("scores") or {}
                body += (f'<tr><td>{name_cell(c["name"], c.get("domain"))}{cite_html(C, [c["source"]]) if c.get("source") else ""}</td>'
                         f'<td class="muted" title="{E(str(c.get("engines") or ""))}">{E(eng(c.get("engines")))}</td>'
                         + "".join(f'<td class="fc">{sym.get(str(sc.get(cp.get("key"), "")).lower(), "<span class=fu>?</span>")}</td>' for cp in caps) + "</tr>")
        body += "</table></div>"
        body += '<h3 class="subh">What the features mean</h3><dl class="facts">' + "".join(
            f'<dt>{E(str(c.get("label", "")))}</dt><dd>{E(str(c.get("what", "")))}</dd>' for c in caps) + "</dl>"
        S.append(section("features", "Product features", body))

    # ---- pricing
    pr = M["pricing"]
    body = ""
    if pr.get("ranges"):
        body += '<div class="tscroll"><table><tr><th>Segment</th><th>Range</th><th>Unit</th><th>Examples</th></tr>' + "".join(
            f'<tr><td>{E(str(r.get("segment", "")))}</td><td class="n"><b>{E(fmt_usd(r.get("low_usd")))}–{E(fmt_usd(r.get("high_usd")))}</b>{fact_tail(C, r.get("fact"))}</td>'
            f'<td class="muted">{E(str(r.get("unit", "")))}</td><td class="muted">{E(", ".join(r.get("examples") or []))}</td></tr>'
            for r in pr["ranges"]) + "</table></div>"
    two = ""
    if pr.get("models"):
        two += '<div class="card block"><h3>Pricing models</h3>' + bullets([
            f'<b>{E(str(x.get("model", "")))}</b>: {E(str(x.get("how_it_works", "")))}'
            + (f' <span class="muted">Used by {E(", ".join(x.get("used_by") or []))}</span>' if x.get("used_by") else "")
            + fact_tail(C, x.get("fact")) for x in pr["models"]]) + "</div>"
    if pr.get("signals"):
        two += '<div class="card block"><h3>Recent pricing changes</h3>' + bullets([E(str(x.get("what", ""))) + fact_tail(C, x.get("fact")) for x in pr["signals"]]) + "</div>"
    if two:
        body += f'<div class="grid2">{two}</div>'
    S.append(section("pricing", "Pricing", body))

    # ---- size
    body = ""
    rows = ""
    for k, lab in (("tam", "TAM: total market"), ("sam", "SAM: serviceable market"), ("som", "SOM: reachable market")):
        f = sz.get(k)
        if is_fact(f):
            rows += (f'<dt>{lab}</dt><dd><b>{fv(f, money=True)}</b>{fact_tail(C, f)}'
                     f'<div class="note">{E(sz.get(k + "_basis", "") or "")}{(" · " + E(f["method"])) if f.get("method") else ""}</div>'
                     + "".join(f'<div class="note">Also: {E(fmt_usd(x.get("value")))} {cite_html(C, [x.get("source") or {}])}</div>'
                               for x in f.get("alternatives") or []) + "</dd>")
    c = M["size_check"]
    chk = []
    if c.get("top_down") and c.get("bottom_up"):
        chk.append(f"Top-down {fmt_usd(c['top_down'])} and bottom-up {fmt_usd(c['bottom_up'])} differ by {c['ratio']}x"
                   + (" (within 1.5x)." if c.get("agree") else "."))
    if c.get("analyst_count", 0) >= 2:
        chk.append(f"{c['analyst_count']} analyst figures range from {fmt_usd(c['analyst_low'])} to {fmt_usd(c['analyst_high'])}"
                   f" (median {fmt_usd(c['analyst_median'])}).")
    chk += an.get("size_check") or []
    left = (f'<div class="card block"><h3>TAM, SAM and SOM</h3><dl class="facts">{rows}</dl></div>' if rows else "")
    right = (f'<div class="card block"><h3>Cross-check</h3>{bullets([E(x) for x in chk])}</div>' if chk else "")
    if left or right:
        body += f'<div class="grid2">{left}{right}</div>'
    ests = [e for e in sz.get("analyst_estimates") or [] if num(e.get("size_usd"))]
    if ests:
        body += '<div class="card block"><h3>Analyst figures</h3>' + bars(
            [(f'{e.get("publisher", "")} ({e.get("year", "")})', num(e["size_usd"]),
              cite_html(C, [{"url": e.get("url"), "publisher": e.get("publisher"), "tier": e.get("tier", 3)}]))
             for e in sorted(ests, key=lambda e: -num(e["size_usd"]))], fmt=fmt_usd) + "</div>"
        body += '<div class="tscroll"><table><tr><th>Publisher</th><th>Base</th><th>Forecast</th><th>CAGR</th><th>Geography and definition</th></tr>' + "".join(
            f'<tr><td>{E(str(e.get("publisher", "")))}</td><td class="n">{E(fmt_usd(e.get("size_usd")))} ({E(str(e.get("year", "")))})</td>'
            f'<td class="n">{E(fmt_usd(e.get("forecast_usd")))} ({E(str(e.get("forecast_year", "")))})</td>'
            f'<td class="n">{E(str(e.get("cagr_pct", "")))}{"%" if e.get("cagr_pct") not in (None, "") else ""}</td>'
            f'<td class="muted">{E(str(e.get("geography", "")))}{" · " if e.get("definition_used") else ""}{E(str(e.get("definition_used", "")))}</td></tr>'
            for e in ests) + "</table></div>"
    for k, lab in (("top_down", "Top-down estimate"), ("bottom_up", "Bottom-up estimate")):
        b = sz.get(k) or {}
        if b.get("steps"):
            body += f'<div class="block"><h3>{lab}</h3><ol class="steps">' + "".join(
                f'<li><span class="sl">{E(str(st.get("label", "")))}</span><span class="sv">{E(str(st.get("value", "")))}</span>'
                f'<span class="sb">{E(str(st.get("basis", "")))}'
                + (cite_html(C, [{"url": st["source_url"], "publisher": host(st["source_url"]), "tier": 3}]) if st.get("source_url") else "")
                + "</span></li>" for st in b["steps"]) + \
                f'<li class="result"><span class="sl">Result</span><span class="sv">{E(fmt_usd(b.get("result_usd")))}</span></li></ol></div>'
    df = M["definition"]
    if df:
        drows = [("In scope", "; ".join(df.get("in_scope") or [])), ("Out of scope", "; ".join(df.get("out_of_scope") or [])),
                 ("Geography", df.get("geography")), ("Time frame", df.get("time_frame")),
                 ("Also called", ", ".join(df.get("category_names") or [])), ("Value chain", df.get("value_chain"))]
        body += '<div class="card block"><h3>Definition</h3><dl class="facts">' + "".join(
            f"<dt>{E(k)}</dt><dd>{E(str(v))}</dd>" for k, v in drows if v) + f'</dl><div class="srcline">{fact_tail(C, df.get("fact"))}</div></div>'
    S.append(section("size", "Market size", body))

    # ---- customers: segments + buyers
    seg = M["segments"]
    sb = ""
    for k, lab in (("by_customer_size", "By customer size"), ("by_industry", "By industry"),
                   ("by_region", "By region"), ("by_use_case", "By use case")):
        b = seg.get(k) or {}
        items = b.get("items") if isinstance(b, dict) else b
        if not items:
            continue
        rows = [(x.get("name", "") + (" · fastest growing" if x.get("fastest_growing") else ""),
                 num((x.get("share_pct") or {}).get("value")) if is_fact(x.get("share_pct")) and x["share_pct"]["status"] != "not_found" else None,
                 fact_tail(C, x.get("share_pct"))) for x in items]
        bl = bars(rows, cap=100) if any(r[1] is not None for r in rows) else bullets([E(r[0]) + r[2] for r in rows])
        sb += f"<div class='card block'><h3>{lab}</h3>{bl}" + (f"<div class='note'>{E(b['note'])}</div>" if isinstance(b, dict) and b.get("note") else "") + "</div>"
    body = f'<h3 class="subh">Segments</h3><div class="grid2">{sb}</div>' if sb else ""
    by = M["buyers"]
    bb = ""
    if by.get("job_titles"):
        role = {"economic_buyer": "Holds the budget", "decision_maker": "Decides", "influencer": "Influences", "user": "Uses"}
        bb += '<div class="tscroll"><table><tr><th>Job title</th><th>Role</th><th>Where</th></tr>' + "".join(
            f'<tr><td>{E(str(j.get("title", "")))}{fact_tail(C, j.get("fact"))}</td><td>{E(role.get(j.get("role"), str(j.get("role", ""))))}</td>'
            f'<td class="muted">{E(str(j.get("segment", "") or ""))}</td></tr>' for j in by["job_titles"]) + "</table></div>"
    kv = "".join(f'<dt>{lab}</dt><dd><b>{fv(f)}</b>{fact_tail(C, f)}{note(f)}</dd>'
                 for lab, f in ((lab, by.get(k)) for k, lab in (("budget_owner", "Budget owner"), ("sales_cycle", "Sales cycle"), ("deal_size", "Typical deal size"))) if is_fact(f))
    if kv:
        bb += f'<dl class="facts">{kv}</dl>'
    two = ""
    if by.get("pain_points"):
        two += '<div class="card block"><h3>Main pain points</h3>' + bullets([
            f'<b>{E(str(x.get("pain", "")))}</b>' + (f' <span class="muted">{fv(x.get("fact"))}</span>' if is_fact(x.get("fact")) and x["fact"].get("value") != x.get("pain") else "")
            + fact_tail(C, x.get("fact")) for x in by["pain_points"]]) + "</div>"
    if by.get("selection_criteria"):
        two += '<div class="card block"><h3>What buyers compare</h3>' + bullets([E(str(x.get("criterion", ""))) + fact_tail(C, x.get("fact")) for x in by["selection_criteria"]]) + "</div>"
    if by.get("buying_process"):
        two += '<div class="card block"><h3>Buying process</h3><ol class="plain">' + "".join(
            f'<li>{E(str(x.get("step", "")))}{fact_tail(C, x.get("fact"))}</li>' for x in by["buying_process"]) + "</ol></div>"
    if bb or two:
        body += '<h3 class="subh">Buyers</h3>' + bb + (f'<div class="grid2">{two}</div>' if two else "")
    S.append(section("customers", "Customers", body))

    # ---- barriers and regulation
    ap = {"entry": "slows new vendors", "adoption": "slows buyers", "both": "slows vendors and buyers"}
    body = ""
    if M["barriers"]:
        body += '<div class="tgrid">' + "".join(
            f'<div class="trend headwind"><div class="tmeta"><span class="tag t-headwind">Barrier</span>{E(str(x.get("category", "")))} · {E(ap.get(x.get("applies_to"), ""))}</div>'
            f'<h4>{E(str(x.get("title", "")))}</h4><div>{E(str(x.get("detail", "")))}{fact_tail(C, x.get("fact"))}</div></div>' for x in M["barriers"]) + "</div>"
    if M["regulation"]:
        body += '<h3 class="subh">Regulation</h3><div class="card">' + bullets([
            f'<b>{E(str(x.get("rule", "")))}</b> <span class="muted">{E(str(x.get("in_force", "")))}</span>: {E(str(x.get("effect", "")))}{fact_tail(C, x.get("fact"))}'
            for x in M["regulation"]]) + "</div>"
    S.append(section("barriers", "Barriers and regulation", body))

    # ---- gaps + open
    body = ""
    if M["gaps"]:
        body += '<div class="grid2">' + "".join(
            f'<div class="card block"><h3>{E(str(g.get("gap", "")))} <span class="tag t-change">{E(str(g.get("kind", "")).replace("_", " "))}</span></h3>'
            + bullets([fv(ev) + fact_tail(C, ev) for ev in g.get("evidence") or [] if is_fact(ev) and ev["status"] != "not_found"]) + "</div>"
            for g in M["gaps"]) + "</div>"
    if M["new_findings"]:
        body += '<div class="card block"><h3>Found by the fact-check</h3>' + bullets([E(str(x.get("detail", ""))) + fact_tail(C, x.get("fact")) for x in M["new_findings"]]) + "</div>"
    if an.get("open_questions"):
        body += '<div class="card block"><h3>Still open</h3>' + bullets([E(x) for x in an["open_questions"]]) + "</div>"
    S.append(section("gaps", "Gaps and open questions", body))

    if an.get("glossary"):
        S.append(section("glossary", "Glossary", '<dl class="facts gl">' + "".join(
            f'<dt>{E(str(g.get("term", "")))}</dt><dd>{E(str(g.get("meaning", "")))}</dd>' for g in an["glossary"]) + "</dl>"))

    st = m.get("stats", {})
    icons = {"overview": '<rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/>',
             "direction": '<polyline points="3 17 9 11 13 15 21 7"/><polyline points="14 7 21 7 21 14"/>',
             "news": '<path d="M4 4h13v16H6a2 2 0 0 1-2-2z"/><path d="M17 8h3v10a2 2 0 0 1-2 2"/><line x1="8" y1="8" x2="13" y2="8"/><line x1="8" y1="12" x2="13" y2="12"/>',
             "players": '<circle cx="9" cy="8" r="3"/><path d="M3 20c0-3 3-5 6-5s6 2 6 5"/><circle cx="17" cy="9" r="2.5"/><path d="M15 15c3 0 6 1.5 6 5"/>',
             "features": '<polyline points="4 12 9 17 20 6"/>',
             "pricing": '<path d="M20 12l-8 8-9-9V3h8z"/><circle cx="7.5" cy="7.5" r="1.5"/>',
             "size": '<circle cx="12" cy="12" r="9"/><path d="M12 3v9h9"/>',
             "customers": '<path d="M3 21v-2a4 4 0 0 1 4-4h10a4 4 0 0 1 4 4v2"/><circle cx="12" cy="7" r="4"/>',
             "barriers": '<path d="M12 3l9 16H3z"/><line x1="12" y1="10" x2="12" y2="14"/>',
             "gaps": '<circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16" y2="16"/>',
             "map": '<polygon points="3 6 9 3 15 6 21 3 21 18 15 21 9 18 3 21"/><line x1="9" y1="3" x2="9" y2="18"/><line x1="15" y1="6" x2="15" y2="21"/>',
             "glossary": '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20V3H6.5A2.5 2.5 0 0 0 4 5.5z"/><path d="M4 19.5V21h16"/>',
             "sources": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>'}
    nav = [("overview", "Overview"), ("map", "Market map"), ("players", "Players"), ("features", "Features"), ("direction", "Where it's going"), ("news", "News"),
           ("pricing", "Pricing"), ("size", "Size"), ("customers", "Customers"), ("barriers", "Barriers"), ("gaps", "Gaps"), ("glossary", "Glossary"), ("sources", "Sources")]
    order = [i for i, _ in nav]
    S.sort(key=lambda s: order.index(re.match(r'<section id="([^"]+)"', s).group(1)) if re.match(r'<section id="([^"]+)"', s) and re.match(r'<section id="([^"]+)"', s).group(1) in order else len(order))
    body_html = "".join(S)
    navh = "".join(f'<a href="#{i}"><svg viewBox="0 0 24 24">{icons[i]}</svg>{l}</a>' for i, l in nav if f'id="{i}"' in body_html or i == "sources")
    tier_lab = {1: "Official", 2: "Press or analyst", 3: "Other"}
    srcs = "".join(
        f'<li id="src-{i}"><a href="{E(s["url"])}">{E(str(s.get("publisher") or host(s["url"])))}</a>'
        f'<span class="muted"> · {E(host(s["url"]))} · {tier_lab.get(s.get("tier", 3), "Other")}'
        + (f' · {E(str(s.get("date")))}' if s.get("date") else "") + "</span></li>"
        for i, s in enumerate(C.list, 1))
    missing = m.get("missing_agents") or []
    footer = (f'<p class="muted small">{st.get("facts", 0)} facts · {st.get("sourced_pct", 0)}% sourced · {st.get("verified_pct", 0)}% verified '
              f'(two independent sources or an official one) · {st.get("conflicts", 0)} conflicts · {st.get("not_found", 0)} fields not found.'
              + (f' Parts missing: {E(", ".join(missing))}.' if missing else "")
              + ' Figures without a label have two or more independent sources. Facts only: no ratings or advice.</p>')

    scope = " · ".join(x for x in (m.get("geography"), m.get("time_frame")) if x)
    figs = []
    for lab, f, money in (("Market size", sz.get("tam"), True), ("Forecast growth", gr.get("forecast_cagr"), False)):
        if is_fact(f) and f.get("value") not in (None, "") and f["status"] != "not_found":
            figs.append(f"{lab}: {fmt_usd(f['value']) if money else f['value']}")
    lines = [f"{m['market']}: market research ({m.get('geography', '')}, {m['date']})", ""]
    if kf:
        lines += ["Key findings:"] + ["• " + x for x in kf[:4]] + [""]
    if figs:
        lines += [" · ".join(figs), ""]
    lines.append(f"Full report: {pdf_name} (attached)")
    share_json = json.dumps({"base": pdf_name[:-4], "lines": lines}, ensure_ascii=False).replace("</", "<\\/")
    return TEMPLATE.format(
        title=E(m["market"]), market=E(m["market"]), scope=E(scope), date=E(m["date"]), pdf=E(pdf_name), docx=E(pdf_name[:-4] + ".docx"),
        nsrc=len(C.list), nav=navh, body=body_html, share=share_json,
        sources=f'<section id="sources"><h2>Sources</h2><div class="card"><ol class="srcs">{srcs}</ol>{footer}</div></section>')


TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}: market research</title>
<style>
/* look: "band" from the company deep-research report: warm page, white panel, black header block, gold accent, grey At a glance band, hairlines, no boxes */
:root{{--bg:#f6f5f1;--surface:#fff;--sunk:#f2f2f2;--div:#dcdcdc;--fg:#1b1b19;--muted:#6d6a63;--line:#e7e4dc;--accent:#9a7a2c;--accent-soft:#f4ecd8;--bad:#b3261e;--fc:#e3cf97;
 --f:-apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,Helvetica,Arial,sans-serif;--fm:ui-monospace,Menlo,monospace}}
@media (prefers-color-scheme:dark){{:root{{--bg:#121211;--surface:#1c1b19;--sunk:#262626;--div:#3a3a3a;--fg:#ecebe6;--muted:#a29e95;--line:#302e2a;--accent:#e2c16f;--accent-soft:#33291a;--bad:#f07a70;--fc:#8a6f2e;color-scheme:dark}}}}
*{{box-sizing:border-box}}
html{{scroll-padding-top:60px}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.55 var(--f)}}
a{{color:var(--accent)}}
.wrap{{max-width:1180px;margin:0 auto}}
h1,h2,h3,h4{{margin:0;font-family:var(--f)}}
.muted{{color:var(--muted)}} .small{{font-size:12.5px}} .nf{{color:var(--muted);font-weight:400}}
.note{{font-size:12.5px;color:var(--muted);font-weight:400;margin-top:2px;line-height:1.4}}
/* header: black block */
header.top .wrap{{background:#111110;color:#fff;margin-top:40px;padding:34px 40px 24px;display:flex;justify-content:space-between;gap:24px;align-items:flex-end;flex-wrap:wrap}}
.eyebrow{{font-size:10.5px;letter-spacing:.1em;text-transform:uppercase;color:rgba(255,255,255,.6);font-weight:600}}
h1{{font-size:34px;font-weight:700;letter-spacing:-.02em;line-height:1.12;margin:10px 0 6px}}
.sub{{color:rgba(255,255,255,.78);font-size:16px}} .toprow{{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 16px}} .meta{{color:rgba(255,255,255,.55);font-size:12px}}
.hdr-r{{display:flex;flex-direction:column;align-items:flex-end;gap:14px}}
.btn{{display:inline-flex;align-items:center;gap:8px;padding:10px 18px;border-radius:6px;background:#fff;color:#111110;font-weight:650;font-size:14px;text-decoration:none}}
.btn:hover{{opacity:.88}} .dls{{display:flex;gap:10px;flex-wrap:wrap}} .btn.ghost{{background:transparent;color:#fff;border:1px solid rgba(255,255,255,.55)}} .btn svg{{width:14px;height:14px;stroke:currentColor;fill:none;stroke-width:2.2;stroke-linecap:round;stroke-linejoin:round}}
.share{{display:flex;flex-wrap:wrap;gap:4px 16px;justify-content:flex-end;align-items:baseline;font-size:13px}} .share .shk{{margin-right:4px;color:rgba(255,255,255,.5);font-size:10.5px;letter-spacing:.1em;text-transform:uppercase;font-weight:600}} .sbtn{{background:none;border:0;padding:0;color:#e2c16f;font:500 13px var(--f);cursor:pointer}} .sbtn:hover{{text-decoration:underline}} .share-note{{color:#e2c16f;font-size:12.5px;text-align:right;max-width:440px;min-height:0}} .share-note:empty{{display:none}} .legend{{display:flex;gap:4px 14px;flex-wrap:wrap;justify-content:flex-end;font-size:12px;color:rgba(255,255,255,.66)}}
.legend .sd{{margin:0 4px 0 0;color:#fff}} .legend .sd.sd-verified{{color:#e2c16f}} .legend .sd.sd-conflict{{color:#f07a70}}
/* tabs */
nav.tabs{{position:sticky;top:0;z-index:9;background:var(--bg)}}
nav.tabs .wrap{{background:var(--surface);padding:0 16px;border-bottom:1px solid var(--line);display:flex;gap:2px;overflow-x:auto;scrollbar-width:none}}
nav.tabs a{{flex:none;display:inline-flex;align-items:center;gap:5px;padding:14px 6px 12px;text-decoration:none;color:var(--muted);font-weight:500;font-size:13.5px;border-bottom:2px solid transparent}}
nav.tabs a:hover,nav.tabs a.on{{color:var(--fg);border-bottom-color:var(--accent)}}
nav.tabs svg{{width:15px;height:15px;stroke:currentColor;fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round;opacity:.8}}
main .wrap{{background:var(--surface);padding:10px 40px 64px;margin-bottom:40px}}
/* sections */
section{{padding-top:34px;display:grid;gap:16px;scroll-margin-top:60px}}
section+section{{margin-top:22px;border-top:1px solid var(--line)}}
section>h2{{font-size:24px;font-weight:700;letter-spacing:-.01em}}
h3{{font-size:15px;font-weight:700;text-transform:uppercase;letter-spacing:.09em;line-height:1.3}}
h3.eb{{font-size:11px;color:var(--muted);font-weight:600;letter-spacing:.1em}}
h4{{font-size:15px;font-weight:650;line-height:1.35}}
.subh{{margin-top:12px}} .cnt{{color:var(--muted);font-weight:500;letter-spacing:0}}
.block,.card{{display:grid;gap:10px;min-width:0;align-content:start}}
.grid2{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:18px 48px}}
.grid3{{display:grid;grid-template-columns:repeat(3,1fr);gap:0 40px}}
/* at a glance: one grey band, 4 columns, thin dividers */
.stats{{display:grid;grid-template-columns:repeat(4,1fr);background:var(--sunk);gap:18px 0;padding:20px 0}}
.stat{{padding:0 22px;border-left:1px solid var(--div);min-width:0}}
.stat:nth-child(4n+1){{border-left:0}}
.stat .sk{{font-size:12.5px;color:var(--muted)}}
.stat .v{{font-size:24px;font-weight:700;letter-spacing:-.02em;line-height:1.2;margin-top:3px;font-variant-numeric:tabular-nums}}
.stat .v .nf{{font-size:20px;opacity:.7}}
.stat .n{{font-size:12.5px;color:var(--muted);line-height:1.4;margin-top:3px}}
/* 60-second intro */
.intro{{border-left:3px solid var(--accent);padding:2px 0 2px 18px;display:grid;gap:8px}}
.intro p{{margin:0;font-size:17px;line-height:1.6;max-width:80ch}} ul.il{{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr));gap:14px 40px}} ul.il>li>b{{display:block;font-size:12px;letter-spacing:.09em;text-transform:uppercase;color:var(--accent);margin-bottom:4px}} ul.il ul{{margin:0;padding-left:16px;list-style:disc}} ul.il ul li{{font-size:15px;line-height:1.5;padding:2px 0}} ul.il ul li::marker{{color:var(--accent)}}
/* market map: category columns on hairlines, no boxes */
.mmap{{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,250px),1fr));gap:28px 36px}}
.mcat{{border-top:2px solid var(--fg);padding-top:12px;display:grid;gap:8px;align-content:start}}
.mcat p{{margin:0;font-size:13.5px;line-height:1.45}}
ul.mv{{list-style:none;margin:0;padding:0}} ul.mv li{{padding:7px 0;border-bottom:1px solid var(--line);font-size:14px}}
dl.facts.gl dt{{color:var(--fg);font-weight:600;font-size:14px}}
/* bullets: gold dots on hairlines */
ul.pts{{list-style:none;padding:0;margin:0}}
ul.pts li{{position:relative;padding:9px 0 9px 18px;border-bottom:1px solid var(--line)}}
ul.pts li::before{{content:"";position:absolute;left:2px;top:17px;width:6px;height:6px;border-radius:50%;background:var(--accent)}}
.sumcard{{display:grid;gap:6px}}
.sumcard h3{{color:var(--fg)}}
.answer{{display:grid;gap:6px;border-left:3px solid var(--accent);padding:2px 0 2px 16px}}
ol.plain{{margin:0;padding-left:20px}} ol.plain li{{padding:7px 0;border-bottom:1px solid var(--line)}}
/* sources and trust marks */
.cite{{font:500 10px var(--fm);vertical-align:super;margin-left:3px;text-decoration:none;color:var(--muted)}}
.cite:hover{{color:var(--accent)}}
.sd{{display:inline-block;margin-left:5px;font-size:11px;font-weight:600;cursor:help;vertical-align:1px}}
.sd-verified{{color:var(--accent)}} .sd-single_source{{color:var(--muted)}} .sd-estimate{{color:var(--muted)}} .sd-conflict{{color:var(--bad)}}
dl.facts{{display:grid;grid-template-columns:minmax(120px,190px) 1fr;margin:0;border-top:1px solid var(--line)}}
dl.facts dt,dl.facts dd{{padding:9px 0;border-bottom:1px solid var(--line);margin:0;min-width:0}}
dl.facts dt{{color:var(--muted);font-size:13.5px;padding-right:12px}}
/* tables: no boxes, a dark rule under the header, hairlines between rows */
.tscroll{{overflow-x:auto}}
table{{border-collapse:collapse;width:100%;font-size:13.5px}}
th,td{{text-align:left;padding:9px 12px 9px 0;border-bottom:1px solid var(--line);vertical-align:top}}
th{{font-size:11px;font-weight:600;letter-spacing:.07em;text-transform:uppercase;color:var(--muted);border-bottom:1px solid var(--fg)}}
td.n{{font-variant-numeric:tabular-nums;white-space:nowrap}}
table.pl{{table-layout:fixed;min-width:900px}} table.pl th:nth-child(1){{width:18%}} table.pl th:nth-child(2){{width:25%}} table.pl th:nth-child(3){{width:15%}} table.pl th:nth-child(4){{width:14%}} table.pl th:nth-child(5){{width:13%}} table.pl th:nth-child(6){{width:15%}} table.pl td{{overflow-wrap:break-word}}
tr.grp td{{font-size:11px;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:var(--fg);padding-top:20px;border-bottom:1px solid var(--fg)}}
table.fm th:first-child{{min-width:190px}} table.fm th{{white-space:normal;min-width:80px;vertical-align:bottom;padding-right:8px}} table.fm td.fc{{text-align:center;font-size:15px}} table.fm th:nth-child(n+3){{text-align:center}}
.fy{{color:var(--accent)}} .fp{{color:var(--accent)}} .fn{{color:var(--muted)}} .fu{{color:var(--muted);opacity:.6;font-size:12px}}
.tlegend{{display:flex;gap:18px;flex-wrap:wrap;font-size:13px}} .tlegend .fy,.tlegend .fn{{margin-right:4px}}
.cname{{display:inline-flex;align-items:center;gap:8px}} .cname a{{color:var(--fg);text-decoration:none}}
.clogo{{width:18px;height:18px;border-radius:4px;object-fit:contain;background:#fff;flex:none}}
/* labels: plain small caps text, no coloured chips */
.pill,.tag{{font-size:10.5px;font-weight:700;letter-spacing:.07em;text-transform:uppercase;color:var(--muted);white-space:nowrap}}
.pill{{margin-left:6px}} .k-leader{{color:var(--accent)}}
.c-acquisition,.c-regulation{{color:var(--fg)}} .t-tailwind{{color:var(--accent)}} .t-headwind{{color:var(--bad)}} .t-change{{color:var(--fg)}}
.card.comp{{padding:14px 0;border-bottom:1px solid var(--line);gap:6px}}
.ch{{display:flex;justify-content:space-between;gap:8px;align-items:baseline}}
/* trends, drivers, barriers: hairline list in two columns */
.tgrid{{display:grid;grid-template-columns:1fr 1fr;gap:0 48px}}
.trend{{display:grid;gap:5px;padding:13px 0;border-bottom:1px solid var(--line);align-content:start}}
.tmeta{{display:flex;gap:4px 10px;flex-wrap:wrap;align-items:baseline;font-size:12.5px;color:var(--muted)}}
/* news timeline */
ol.news{{list-style:none;margin:0 0 0 8px;padding:0 0 0 28px;position:relative}}
ol.news::before{{content:"";position:absolute;left:6px;top:10px;bottom:10px;width:2px;background:var(--line)}}
ol.news li{{position:relative;display:grid;grid-template-columns:104px 1fr;gap:16px;padding:12px 0;border-bottom:1px solid var(--line)}}
ol.news li::before{{content:"";position:absolute;left:-27px;top:17px;width:12px;height:12px;border-radius:50%;background:var(--surface);border:2px solid var(--accent)}}
.nd{{font-size:13px;font-weight:600;color:var(--muted);padding-top:1px}} .nh{{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap;margin-bottom:2px}}
/* bars and chart */
.bars{{display:grid}}
.bar{{display:grid;grid-template-columns:minmax(120px,34%) 1fr 130px;gap:12px;align-items:center;padding:6px 0;font-size:13.5px;border-bottom:1px solid var(--line)}}
.bt{{background:var(--sunk);height:8px}} .bt i{{display:block;height:8px;background:var(--accent)}}
.bv{{font-weight:600;font-variant-numeric:tabular-nums}}
ol.steps{{list-style:none;margin:0;padding:0;counter-reset:st;border-top:1px solid var(--fg)}}
ol.steps li{{counter-increment:st;display:grid;grid-template-columns:32px 1fr auto;gap:2px 12px;padding:11px 0;border-bottom:1px solid var(--line);align-items:baseline}}
ol.steps li::before{{content:counter(st);grid-row:span 2;font:600 12px var(--fm);color:var(--muted)}}
ol.steps .sl{{font-weight:500}} ol.steps .sv{{font-weight:700;font-size:16px;text-align:right}} ol.steps .sb{{grid-column:2/4;font-size:13px;color:var(--muted)}}
ol.steps li.result{{border-bottom:1px solid var(--fg)}} ol.steps li.result .sv{{color:var(--accent);font-size:19px}}
.chart{{margin:0}} .chart svg{{width:100%;height:auto;max-height:230px}}
.chart rect.hi{{fill:var(--accent)}} .chart rect.fc{{fill:var(--fc)}}
.chart text{{font-size:11px;fill:var(--muted);text-anchor:middle;font-family:var(--f)}} .chart text.v{{fill:var(--fg);font-weight:600}}
figcaption{{font-size:12px;color:var(--muted)}} .k{{display:inline-block;width:10px;height:10px;margin:0 4px 0 10px;vertical-align:-1px}}
.k.hi{{background:var(--accent)}} .k.fc{{background:var(--fc)}}
.srcline{{font-size:12px;color:var(--muted)}}
ol.srcs{{font-size:13px;padding-left:28px;margin:0 0 14px;columns:2;column-gap:40px}} ol.srcs li{{padding:2px 0;break-inside:avoid}}
@media screen and (max-width:760px){{header.top .wrap{{margin-top:0;padding:24px 18px 16px}} main .wrap{{padding:6px 18px 48px}} nav.tabs .wrap{{padding:0 8px}}
 .hdr-r{{align-items:flex-start}} .legend,.share{{justify-content:flex-start}} .share-note{{text-align:left}} h1{{font-size:28px}}
 .stats{{grid-template-columns:1fr 1fr}} .stat:nth-child(odd){{border-left:0}} .stat:nth-child(even){{border-left:1px solid var(--div)}}
 .grid3,.tgrid{{grid-template-columns:1fr}} dl.facts{{grid-template-columns:1fr}} dl.facts dt{{border-bottom:0;padding-bottom:0}}
 .bar{{grid-template-columns:1fr 100px}} .bar .bt{{grid-column:1/3;grid-row:2}} ol.news li{{grid-template-columns:1fr;gap:2px}} ol.srcs{{columns:1}}}}
@media print{{@page{{size:A4;margin:12mm}} body{{background:#fff;font-size:11px}} nav.tabs,.btn,.share,.share-note{{display:none}}
 header.top .wrap{{margin:0;padding:22px 24px 16px}} main .wrap{{padding:0;margin:0}} .wrap{{max-width:none}}
 header.top .wrap,.stats,.bt,.bt i,.chart rect{{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
 table{{font-size:10px}} th{{font-size:8px}} th,td{{padding:6px 8px 6px 0}} .stat .v{{font-size:19px}} h1{{font-size:28px}} section>h2{{font-size:19px}} h3{{font-size:12px}}
 section{{break-inside:auto}} h2,h3{{break-after:avoid;page-break-after:avoid}} tr,.trend,.card.comp,.bar,li,.stat{{break-inside:avoid}} .tscroll{{overflow:visible}}
 thead{{display:table-header-group}}
 table.pl{{min-width:0}} table.fm{{font-size:9px;table-layout:fixed}} table.fm th{{min-width:0;font-size:7.5px;letter-spacing:0;padding:5px 3px;overflow-wrap:anywhere}} table.fm td{{padding:5px 3px}} table.fm td.fc{{font-size:12px}}
 table.fm th:first-child{{width:15%}} table.fm th:nth-child(2){{width:7%}} .clogo{{width:14px;height:14px}}}}
</style></head><body>
<header class="top"><div class="wrap"><div><div class="toprow"><span class="eyebrow">Market research</span><span class="meta">Researched {date} · {nsrc} sources · facts only, no ratings or advice</span></div><h1>{market}</h1><div class="sub">{scope}</div></div>
<div class="hdr-r"><div class="dls"><a class="btn" href="{pdf}"><svg viewBox="0 0 24 24"><path d="M12 4v11M7 10l5 5 5-5M5 19h14"/></svg>Download PDF</a><a class="btn ghost" href="{docx}"><svg viewBox="0 0 24 24"><path d="M12 4v11M7 10l5 5 5-5M5 19h14"/></svg>Download Word</a></div>
<div class="share" role="group" aria-label="Send this report"><span class="shk">Send</span><button class="sbtn" data-share="mail">Email</button><button class="sbtn" data-share="chat">Slack / Teams</button><button class="sbtn" data-share="wa">WhatsApp</button><button class="sbtn" data-share="files">Save files</button></div><div class="share-note" aria-live="polite"></div>
<div class="legend"><span><span class="sd sd-verified">●</span>Verified</span><span><span class="sd">◐</span>One source</span><span><span class="sd">○</span>Our estimate</span><span><span class="sd sd-conflict">◆</span>Sources disagree</span></div></div></div></header>
<nav class="tabs"><div class="wrap">{nav}</div></nav>
<main><div class="wrap">
{body}
{sources}
</div></main>
<script type="application/json" id="share-data">{share}</script>
<!--EMBED-->
<script>
// send this report: email (files + Gmail draft), Slack/Teams (copy), WhatsApp, save files
(()=>{{const SD=JSON.parse(document.getElementById('share-data').textContent);
const b64file=(id,name,type)=>{{const el=document.getElementById(id);if(!el)return null;const bin=atob(el.textContent.trim()),u=new Uint8Array(bin.length);for(let i=0;i<bin.length;i++)u[i]=bin.charCodeAt(i);return new File([u],name,{{type}})}};
const files=()=>[new File(['<!doctype html>\\n'+document.documentElement.outerHTML],SD.base+'.html',{{type:'text/html'}}),b64file('pdf-b64',SD.base+'.pdf','application/pdf'),b64file('docx-b64',SD.base+'.docx','application/vnd.openxmlformats-officedocument.wordprocessingml.document')].filter(Boolean);
const save=fs=>fs.forEach((f,i)=>setTimeout(()=>{{const a=document.createElement('a');a.href=URL.createObjectURL(f);a.download=f.name;document.body.appendChild(a);a.click();setTimeout(()=>{{URL.revokeObjectURL(a.href);a.remove()}},4000)}},i*400));
const text=()=>SD.lines.concat(location.protocol.startsWith('http')?[location.href.split('#')[0]]:[]).join('\\n');
document.addEventListener('click',async e=>{{const b=e.target.closest('[data-share]');if(!b)return;
const note=document.querySelector('.share-note'),say=(t,ms)=>{{note.textContent=t;clearTimeout(say.t);say.t=setTimeout(()=>note.textContent='',ms||7000)}};
const txt=text(),subj=SD.lines[0];
if(b.dataset.share==='mail'){{const fs=files();if(navigator.canShare&&navigator.canShare({{files:fs}})){{try{{await navigator.share({{files:fs,title:subj,text:txt}});return}}catch(err){{if(err&&err.name==='AbortError')return}}}}
 save(fs);window.open('https://mail.google.com/mail/?view=cm&fs=1&su='+encodeURIComponent(subj)+'&body='+encodeURIComponent(txt+'\\n\\nAttached: '+fs.map(f=>f.name).join(', ')),'_blank','noopener');
 say('Saved the report files to Downloads and opened a Gmail draft: attach them and send.',10000)}}
else if(b.dataset.share==='files'){{const fs=files();save(fs);say('Saved '+fs.map(f=>f.name).join(', ')+' to Downloads.')}}
else if(b.dataset.share==='wa'){{window.open('https://wa.me/?text='+encodeURIComponent(txt),'_blank','noopener')}}
else if(b.dataset.share==='chat'){{const old=()=>{{const ta=document.createElement('textarea');ta.value=txt;ta.style.position='fixed';ta.style.opacity='0';document.body.appendChild(ta);ta.select();let ok=false;try{{ok=document.execCommand('copy')}}catch(_){{}}ta.remove();return ok}};
 let ok=old();if(!ok){{try{{await Promise.race([navigator.clipboard.writeText(txt),new Promise((_,r)=>setTimeout(r,1500))]);ok=true}}catch(_){{}}}}
 say(ok?'Copied. Paste it into Slack, Teams or any chat.':'Copy failed: select and copy the key findings instead.')}}
}})}})();
</script>
<script>
// highlight the tab of the section in view
(()=>{{const L=[...document.querySelectorAll('nav.tabs a')];const S=L.map(a=>document.querySelector(a.getAttribute('href'))).filter(Boolean);
addEventListener('scroll',()=>{{let i=0;S.forEach((s,j)=>{{if(s.getBoundingClientRect().top<120)i=j}});L.forEach((a,j)=>a.classList.toggle('on',j===i))}},{{passive:true}})}})();
</script></body></html>"""


def find_browser():
    env = os.environ.get("REPORT_BROWSER")
    cands = [env] if env else []
    cands += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
              "/Applications/Chromium.app/Contents/MacOS/Chromium",
              "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"]
    for c in cands:
        if c and Path(c).exists():
            return c
    for exe in ("google-chrome", "chromium", "microsoft-edge", "chrome"):
        p = shutil.which(exe)
        if p:
            return p
    return None


def cmd_build(a):
    run = Path(a.run).resolve()
    M = json.loads((run / "market.json").read_text(encoding="utf-8"))
    check_links.apply(M, run)
    # analyst estimates and chart points carry bare urls: check those too, drop dead ones
    cache_p = run / "raw" / "links.json"
    cache = json.loads(cache_p.read_text()) if cache_p.exists() else {}
    extra = [e for e in (M["size"].get("analyst_estimates") or []) + (M["growth"].get("history") or []) + (M["growth"].get("forecast") or [])
             if isinstance(e, dict) and e.get("url")]
    todo = sorted({e["url"] for e in extra if e["url"] not in cache})
    for u in todo:
        cache[u] = check_links.check(u)
    if todo:
        cache_p.write_text(json.dumps(cache, indent=1))
    dead = {u for u, s in cache.items() if s == "dead"}
    M["size"]["analyst_estimates"] = [e for e in M["size"].get("analyst_estimates") or [] if e.get("url") not in dead]
    for k in ("history", "forecast"):
        M["growth"][k] = [e for e in M["growth"].get(k) or [] if e.get("url") not in dead]
    for g in M["gaps"]:
        g["evidence"] = [ev for ev in g.get("evidence") or [] if is_fact(ev) and ev["status"] != "not_found"]
    M["gaps"] = [g for g in M["gaps"] if g["evidence"]]
    # optional extra research: product features and recent news
    for k in ("features", "news"):
        fp = newest(run / "raw", k)  # newest re-save wins (agents cannot overwrite)
        if fp.exists():
            try:
                M[k] = json.loads(fp.read_text(encoding="utf-8"))
            except Exception as e:
                print(f"PROBLEM: raw/{k}.json unreadable ({e})")
    nurls = sorted({(x.get("source") or {}).get("url") for x in (M.get("news") or {}).get("items") or []} - {None, ""} - set(cache))
    for u in nurls:
        cache[u] = check_links.check(u)
    if nurls:
        cache_p.write_text(json.dumps(cache, indent=1))
    if M.get("news"):
        M["news"]["items"] = [x for x in M["news"].get("items") or [] if cache.get((x.get("source") or {}).get("url")) != "dead"]
    stats(M)
    (run / "market.json").write_text(json.dumps(M, ensure_ascii=False, indent=1), encoding="utf-8")

    base = f"{title_slug(M['meta']['market'])}-Market-Research-{M['meta']['date']}"
    hp, pp = run / f"{base}.html", run / f"{base}.pdf"
    hp.write_text(build_html(M, pp.name), encoding="utf-8")
    dp = run / f"{base}.docx"
    try:  # never block the report on the Word export
        import market_docx
        market_docx.build_market(M, str(dp))
        print(f"Word: {dp}")
    except Exception as e:
        print(f"PROBLEM: Word export failed ({e})")
    st = M["meta"]["stats"]
    mins = (time.time() - M["meta"]["started"]) / 60 if M["meta"].get("started") else None
    print(f"Facts: {st['facts']} · {st['sourced_pct']}% sourced · {st['verified_pct']}% verified · {st['conflicts']} conflicts"
          + (f" · {mins:.1f} min" if mins else ""))
    print(f"Report: {hp}")
    br = find_browser()
    if br:
        subprocess.run([br, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", "--virtual-time-budget=8000",
                        f"--print-to-pdf={pp}", hp.as_uri()], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)
        print(f"PDF: {pp}" if pp.exists() else "PROBLEM: PDF not written")
    else:
        print("PDF: skipped (no Chrome, Edge, Chromium or Brave found)")
    # AI-phrase check on everything the reader sees (the Word file holds the same text as the page)
    lint = Path(__file__).resolve().parent / "ai_sentence_lint.py"
    if lint.exists() and dp.exists():
        names = {str(x.get("name", "")).split(" (")[0].lower() for x in (M.get("players") or []) + ((M.get("features") or {}).get("companies") or [])}
        names |= {str(e.get("publisher", "")).lower() for e in (M["size"].get("analyst_estimates") or [])}
        out = subprocess.run([sys.executable, str(lint), str(dp)], capture_output=True, text=True).stdout
        hits = [l for l in out.splitlines() if "] " in l and ".docx:" in l]
        real = [l for l in hits if not (("[ai-word] " in l) and any(l.split("[ai-word] ", 1)[1].strip().lower() in n for n in names if n))]
        for l in real:
            print("PROBLEM: AI phrase: " + l.split(".docx:", 1)[1])
        print(f"AI-phrase check: {len(real)} to fix" + (f" ({len(hits) - len(real)} company or publisher names ignored)" if len(hits) > len(real) else ""))
    # embed the PDF and Word file so "Email" and "Save files" can hand them over from the page itself
    import base64
    emb = "".join(f'<script type="application/octet-stream" id="{i}">{base64.b64encode(f.read_bytes()).decode()}</script>'
                  for i, f in (("pdf-b64", pp), ("docx-b64", dp)) if f.exists())
    if emb:
        hp.write_text(hp.read_text(encoding="utf-8").replace("<!--EMBED-->", emb, 1), encoding="utf-8")
    if a.open:
        webbrowser.open(hp.as_uri())


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init")
    i.add_argument("run"); i.add_argument("market"); i.add_argument("date")
    i.add_argument("--geo"); i.add_argument("--years"); i.add_argument("--include"); i.add_argument("--exclude")
    i.add_argument("--q", action="append", default=[])
    m = sub.add_parser("merge"); m.add_argument("run")
    b = sub.add_parser("build"); b.add_argument("run"); b.add_argument("--open", action="store_true")
    a = ap.parse_args()
    {"init": cmd_init, "merge": cmd_merge, "build": cmd_build}[a.cmd](a)


if __name__ == "__main__":
    main()
