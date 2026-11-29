#!/usr/bin/env python3
"""Merge the deep-research agent files into dossier.json, and write a compact digest.

Usage:
    python3 merge_raw.py <run folder> [--skill-version X.Y.Z]

Reads  <run>/raw/{request,scope,profiler,funding,product,traction,news,market,deals,competitors,features,moat,ecosystem,social}.json
       and, when present, raw/verification.json (corrections) and raw/analysis.json (analysis layer).
Writes <run>/dossier.json and <run>/raw/digest.md (key facts with their paths, for dr-verifier and dr-analyst).
Prints every correction it could NOT apply, plus new findings and duplicates.
"""
import json
import re
import sys
from datetime import date
from pathlib import Path

TOKEN = re.compile(r"([^.\[\]]+)|\[(\d+)\]")


def load(p):
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"BROKEN JSON: {p.name} ({e}); skipped")
        return {}


def resolve(root, path):
    toks = [(m.group(1), m.group(2)) for m in TOKEN.finditer(path)]
    cur = root
    for i, (name, idx) in enumerate(toks):
        last = i == len(toks) - 1
        key = name if name is not None else int(idx)
        try:
            if last:
                if isinstance(cur, dict) and key in cur or isinstance(cur, list) and isinstance(key, int) and key < len(cur):
                    return cur, key
                if isinstance(cur, dict):  # a new key on an existing object
                    return cur, key
                return None
            cur = cur[key]
        except (KeyError, IndexError, TypeError):
            return None
    return None


def find(root, path):
    for cand in (path, "company." + path, "market." + path):
        r = resolve(root, cand)
        if r:
            return cand, r
    return path, None


def is_fact(o):
    return isinstance(o, dict) and "status" in o and ("value" in o or o.get("status") == "not_found")


def norm_source(s, today):
    if isinstance(s, str):
        s = {"url": s}
    if not isinstance(s, dict):
        return None
    s.setdefault("publisher", re.sub(r"^https?://(www\.)?([^/]+).*", r"\2", s.get("url", "")))
    if not s.get("title") or s.get("title") == s.get("publisher"):
        path = re.sub(r"^https?://(www\.)?", "", s.get("url", "")).split("?")[0].rstrip("/")
        s["title"] = path if len(path) <= 90 else path[:89] + "…"
    s.setdefault("type", "web")
    s.setdefault("accessed", today)
    if s.get("date") and not s.get("published"):
        s["published"] = s["date"]
    m = re.search(r"[123]", str(s.get("tier") or ""))  # agents write 1, "1", "T1" or "Tier 1"
    s["tier"] = int(m.group(0)) if m else 2
    return s


SLD = {"co", "com", "org", "net", "ac", "gov", "edu"}


def site(url):
    """Registrable domain of a URL (example.co.uk, linkedin.com), for telling independent sources apart."""
    host = re.sub(r"^https?://", "", str(url or "")).split("/")[0].split(":")[0].lower()
    parts = [p for p in host.split(".") if p and p != "www"]
    if len(parts) >= 3 and parts[-2] in SLD and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


# Facts a company's own page cannot verify on its own: numbers it has a reason to inflate, and outside views.
SELF_CLAIM_EXCLUDED = re.compile(
    r"funding|round|valuation|investor|cap_table|revenue|arr|mrr|growth|retention|churn|traction|"
    r"headcount|employees|customer_count|customers|market\.|tam|sam|som|deals|copy_risk|red_flags|news|social", re.I)


def corroborate(d, skip_paths):
    """Apply the source rule the agents state but rarely apply themselves:
    verified = two independent sources (different sites, not both Tier 3), or one Tier-1 page of the
    subject itself for what it says about itself (never for funding, traction, headcount or market numbers).
    Facts the verifier downgraded or flagged are left alone. Returns the number of facts promoted."""
    own = site(d.get("company", {}).get("website"))
    promoted = 0

    def walk(o, path, subject):
        nonlocal promoted
        if isinstance(o, dict):
            if is_fact(o):
                srcs = [s for s in o.get("sources") or [] if isinstance(s, dict) and s.get("url")]
                if o.get("status") == "single_source" and path not in skip_paths and not o.get("alternatives"):
                    sites = {site(s["url"]) for s in srcs}
                    why = None
                    if len(sites) >= 2 and any(s.get("tier") in (1, 2) for s in srcs):
                        why = "two independent sources agree"
                    elif subject and not SELF_CLAIM_EXCLUDED.search(path) and any(
                            s.get("tier") == 1 and site(s["url"]) == subject for s in srcs):
                        why = "the subject's own page, about itself"
                    if why:
                        o["status"] = "verified"
                        promoted += 1
                        d["verification_log"].append({"field_path": path, "action": "confirmed",
                                                      "detail": f"Build rule: {why}."})
            for k, v in o.items():
                if k in ("analysis", "social", "verification_log", "sources", "meta"):
                    continue
                sub = subject
                if path == "" and k == "competitors":
                    sub = None
                walk(v, f"{path}.{k}" if path else k, sub)
        elif isinstance(o, list):
            for i, v in enumerate(o):
                sub = subject
                if path == "competitors" and isinstance(v, dict):
                    sub = site((v.get("profile") or {}).get("website") if isinstance((v.get("profile") or {}).get("website"), str)
                               else ((v.get("profile") or {}).get("website") or {}).get("value")) or None
                walk(v, f"{path}[{i}]", sub)

    walk(d, "", own)
    return promoted


def normalise(o, today):
    """Fill the source fields the template expects, and fix small agent slips, everywhere in the tree."""
    if isinstance(o, dict):
        for k in ("sources", "why_competitor_sources", "company_sources"):
            if isinstance(o.get(k), list):
                o[k] = [x for x in (norm_source(s, today) for s in o[k]) if x]
        if is_fact(o):
            o.setdefault("sources", [])
            if o.get("value") is None and o.get("status") != "not_found":
                alts = [a for a in o.get("alternatives") or [] if isinstance(a, dict) and a.get("value") is not None]
                if alts:
                    o["value"] = alts[0]["value"]
                    if alts[0].get("source") and not o["sources"]:
                        o["sources"] = [alts[0]["source"]]
                    o["alternatives"] = alts[1:]
                    if not o["alternatives"]:
                        o["status"] = "single_source"
                else:
                    o["status"] = "not_found"
            if o.get("status") == "not_found":
                o["value"] = None
            elif o.get("status") == "estimate" and not o.get("method"):
                o["method"] = o.get("note") or "Calculated from the sources listed"
            elif o.get("status") == "conflict" and not o.get("alternatives"):
                o["status"] = "single_source" if o["sources"] else "estimate"
                if o["status"] == "estimate":
                    o["method"] = o.get("note") or "Sources disagree; best value kept"
            elif o.get("status") in ("verified", "single_source", "conflict") and not o["sources"]:
                o["status"] = "estimate"
                o["method"] = o.get("method") or o.get("note") or "No source given by the research agent"
            for a in o.get("alternatives") or []:
                if isinstance(a, dict) and a.get("source"):
                    a["source"] = norm_source(a["source"], today)
        for k, v in o.items():
            if k != "social":  # the unofficial tab uses plain labels ("Reddit", "G2"), not source objects
                normalise(v, today)
    elif isinstance(o, list):
        for v in o:
            normalise(v, today)


def fmt(v):
    if v is None:
        return "—"
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, int) and abs(v) >= 1_000_000:
        return f"${v / 1e9:.2f}B" if abs(v) >= 1e9 else f"${v / 1e6:.1f}M"
    s = json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)
    return s[:220]


def digest(d, brief):
    """Short, path-labelled view of the key facts (no full sources), so the verifier and analyst read little."""
    out = [f"# Digest: {d['company'].get('name')} ({d['company'].get('website')})",
           f"Research date: {d['meta']['research_date']} · Audience: {brief.get('audience', 'vc')}",
           f"Key questions: {json.dumps(brief.get('key_questions') or [], ensure_ascii=False)}", ""]

    def line(path, f):
        if not is_fact(f):
            return
        src = (f.get("sources") or [{}])[0]
        alt = f" | alternatives: {fmt([a.get('value') for a in f.get('alternatives') or []])}" if f.get("alternatives") else ""
        out.append(f"- `{path}` = {fmt(f.get('value'))} [{f.get('status')}; {src.get('publisher', '')} T{src.get('tier', '?')} {src.get('url', '')}]{alt}")

    def walk(o, path, depth=0):
        if is_fact(o):
            line(path, o)
            return
        if depth > 4:
            return
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("sources", "logo_data", "why_competitor_sources"):
                    continue
                if isinstance(v, (str, int, float)) and k in ("name", "round", "headline", "date", "partner", "kind", "threat_level",
                                                              "differentiation_vs_target", "why_competitor", "title", "so_what",
                                                              "target", "acquirer_or_investor", "value_usd", "evidence", "outcome",
                                                              "use_case", "role", "rationale", "why_it_matters", "flag", "severity",
                                                              "signal", "tier", "type", "point", "player", "what_they_have",
                                                              "overlap", "implication", "company", "multiple", "valuation_usd",
                                                              "revenue_usd", "arr_usd", "category_leader"):
                    out.append(f"- `{path}.{k}` = {fmt(v)}")
                else:
                    walk(v, f"{path}.{k}", depth + 1)
        elif isinstance(o, list):
            for i, v in enumerate(o[:12]):
                walk(v, f"{path}[{i}]", depth + 1)

    for sec in ("company", "competition", "market"):
        out += [f"## {sec}"]
        walk(d.get(sec, {}), sec)
        out.append("")
    out.append("## competitors")
    for i, c in enumerate(d.get("competitors", [])[:8]):
        p = c.get("profile", {})
        out.append(f"- `competitors[{i}]` {p.get('name')} ({c.get('kind')}, threat {c.get('threat_level')}): "
                   f"raised {fmt((p.get('total_funding_usd') or {}).get('value'))}; pricing {fmt((p.get('pricing') or {}).get('value'))}; "
                   f"differs: {c.get('differentiation_vs_target', '')}")
        for k in ("founded_year", "hq", "total_funding_usd", "last_round", "pricing"):
            line(f"competitors[{i}].profile.{k}", p.get(k))
    fm = d.get("feature_matrix") or {}
    if fm.get("capabilities"):
        out.append(f"- feature matrix: {len(fm['capabilities'])} capabilities x {fm.get('companies')}")
    s = d.get("social") or {}
    if s:
        out += ["", "## what people say (unofficial, not verified)", f"- overall: {s.get('overall_sentiment')}"]
        out += [f"- {b}" for b in s.get("summary", [])[:4]]
    return "\n".join(out) + "\n"


def main():
    folder = Path(sys.argv[1])
    ver = sys.argv[sys.argv.index("--skill-version") + 1] if "--skill-version" in sys.argv else ""
    raw = folder / "raw"
    R = {n: load(raw / f"{n}.json") for n in ("request", "scope", "profiler", "funding", "product", "traction", "news", "market",
                                              "deals", "competitors", "features", "moat", "ecosystem", "social", "verification", "analysis")}
    brief, scope, eco, verif = (R["request"] or load(raw / "brief.json")), R["scope"], R["ecosystem"], R["verification"]
    today = scope.get("research_date") or date.today().isoformat()
    missing = [n for n in ("profiler", "funding", "product", "traction", "news", "market", "deals", "competitors", "features",
                           "moat", "ecosystem") if not R[n]]

    company = {"name": scope.get("name"), "website": "https://" + scope.get("domain", "") if scope.get("domain") else ""}
    for n in ("profiler", "funding", "product", "traction", "news"):
        company.update({k: v for k, v in (R[n].get("company") or {}).items() if v not in (None, "", [])})
    company["name"] = company.get("name") or scope.get("name")
    if eco:
        company["top_clients"] = eco.get("top_clients", [])
        company["partnerships"] = eco.get("partnerships", [])
        if eco.get("proven_use_cases"):
            company["proven_use_cases"] = eco["proven_use_cases"]
        if eco.get("concentration_note"):
            company["concentration_note"] = eco["concentration_note"]
        have = {(m.get("iso2") or "").upper() for m in company.get("markets_served", []) or []}
        for cc in eco.get("client_countries", []) or []:
            iso = (cc.get("iso2") or "").upper()
            if iso and iso not in have:
                srcs = []
                for cl in eco.get("top_clients", []) or []:
                    if cl.get("name") in set(cc.get("clients", [])):
                        srcs += (cl.get("fact") or {}).get("sources", []) or []
                company.setdefault("markets_served", []).append({
                    "country_or_region": cc.get("country"), "iso2": iso,
                    "fact": {"value": f"Named clients: {', '.join(cc.get('clients', [])[:5])}",
                             "status": "single_source" if srcs else "estimate",
                             **({} if srcs else {"method": "Inferred from the client list"}),
                             "note": "From client locations", "sources": srcs[:2]}})
                have.add(iso)

    market = dict(R["market"].get("market") or {})
    market.update({k: v for k, v in (R["deals"].get("market") or {}).items() if v})
    comp = R["competitors"]
    if comp.get("positioning_axes"):
        market["positioning_axes"] = comp["positioning_axes"]
    if comp.get("target_position"):
        market["target_position"] = comp["target_position"]

    d = {
        "meta": {
            "company_slug": re.sub(r"-\d{4}-\d{2}-\d{2}$", "", folder.name),
            "research_date": today,
            "skill_version": ver,
            "connectors_used": ["web (free)"],
            "requested_by_lens": "both",
            "audience": brief.get("audience", "vc"),
            "mode": "company",
            "subject": scope.get("name"),
            "objective": brief.get("objective", ""),
            "requester_context": brief.get("requester_context", ""),
            "key_questions": brief.get("key_questions", []),
            "depth": "full",
            "unofficial": bool(R["social"]),
            "scope_notes": "",
            "overall_confidence": verif.get("overall_confidence"),
        },
        "company": company,
        "market": market,
        "competitors": comp.get("competitors", []),
        "feature_matrix": R["features"].get("feature_matrix") or comp.get("feature_matrix", {}),
        "analysis": R["analysis"].get("analysis", R["analysis"]) if R["analysis"] else {},
        **({"competition": R["moat"]["competition"]} if R["moat"].get("competition") else {}),
        **({"social": R["social"]["social"]} if R["social"].get("social") else {}),
        "sources": [],
        "verification_log": [],
    }
    normalise(d, today)

    # sources the analyst cites take the publisher and tier the research agents recorded for the same URL
    known = {}
    def collect(o):
        if isinstance(o, dict):
            for s in o.get("sources") or []:
                if isinstance(s, dict) and s.get("url") and s.get("tier"):
                    known.setdefault(s["url"], s)
            for k, v in o.items():
                if k != "analysis":
                    collect(v)
        elif isinstance(o, list):
            for v in o:
                collect(v)
    collect(d)
    def retier(o):
        if isinstance(o, dict):
            for s in o.get("sources") or []:
                if isinstance(s, dict) and s.get("url") in known:
                    for k in ("tier", "publisher", "title", "type", "published"):
                        if known[s["url"]].get(k):
                            s[k] = known[s["url"]][k]
            for v in o.values():
                retier(v)
        elif isinstance(o, list):
            for v in o:
                retier(v)
    retier(d.get("analysis"))

    for h in (company.get("traction") or {}).get("revenue_history") or []:  # agents sometimes leave "2026-08," style dates
        if isinstance(h, dict) and h.get("date"):
            m = re.search(r"\d{4}(-\d{1,2})?", str(h["date"]))
            if m:
                h["date"] = m.group(0)
    # funding rounds oldest first (the templates read the last one as the latest round)
    def rdate(r):
        v = r.get("date")
        v = v.get("value") if isinstance(v, dict) else v
        return str(v or "")
    if company.get("funding_rounds"):
        company["funding_rounds"] = sorted(company["funding_rounds"], key=rdate)

    # --- duplicates
    def norm(s):
        s = re.sub(r"\(.*?\)", "", str(s or "")).lower()
        return re.sub(r"[^a-z0-9]+", "", s.replace(" ai", "").replace(".ai", "").replace(" inc", ""))
    dupes = []

    def dedupe(items, keyf, label):
        seen, out = set(), []
        for it in items or []:
            k = keyf(it)
            if k and k in seen:
                dupes.append(f"{label}: '{k}' appeared twice; kept the first")
                continue
            seen.add(k)
            out.append(it)
        return out
    tgt = norm(company.get("name"))
    d["competitors"] = [c for c in dedupe(d["competitors"], lambda c: norm((c.get("profile") or {}).get("name")), "competitor")
                        if norm((c.get("profile") or {}).get("name")) != tgt]
    company["top_clients"] = dedupe(company.get("top_clients"), lambda c: norm(c.get("name")), "client")
    company["partnerships"] = dedupe(company.get("partnerships"), lambda p: norm(p.get("partner")), "partner")
    market["comparable_deals"] = dedupe(market.get("comparable_deals"),
                                        lambda x: norm(x.get("target")) + str(x.get("date", ""))[:7], "deal")

    # --- verifier corrections (paths refer to the merged dossier, as shown in the digest)
    manual = []
    flagged = set()
    for c in verif.get("corrections", []):
        path, r = find(d, c.get("field_path", ""))
        d["verification_log"].append({"field_path": path, "action": c.get("action"), "detail": c.get("detail", "")})
        new = c.get("new")
        if not r:
            if not (c.get("action") == "confirmed" and not new):
                manual.append(("unresolved path", c))
            continue
        parent, key = r
        cur = parent[key] if isinstance(parent, list) or key in parent else None
        if c.get("action") in ("downgraded", "conflict_flagged"):
            flagged.add(path)
        if isinstance(cur, dict) and not is_fact(cur) and is_fact(new):
            # a fact aimed at a whole record (e.g. "competitors[0]") would wipe that record out
            manual.append(("path points at a whole record, not a fact", c))
            continue
        if c.get("action") == "confirmed" and not new:
            if is_fact(cur) and cur.get("status") == "single_source" and c.get("sources"):
                cur["sources"] = (cur.get("sources") or []) + [x for x in (norm_source(s, today) for s in c["sources"]) if x][:1]
                cur["status"] = "verified"
            continue
        if c.get("action") == "removed":
            if isinstance(parent, list):
                parent[key] = None
            else:
                parent.pop(key, None)
            continue
        if new is None:
            if is_fact(cur) and c.get("action") in ("downgraded", "conflict_flagged", "marked_stale"):
                if c["action"] == "downgraded" and cur.get("status") == "verified":
                    cur["status"] = "single_source"
                if c["action"] == "marked_stale":
                    cur["stale"] = True
                if c.get("detail"):
                    cur["note"] = (cur.get("note", "") + " Check: " + c["detail"]).strip()
            elif c.get("action") not in ("downgraded", "conflict_flagged", "marked_stale"):
                manual.append(("no new value", c))
            continue
        if isinstance(new, dict):
            normalise(new, today)
        if isinstance(new, dict) and isinstance(cur, dict) and not is_fact(new) and not is_fact(cur):
            cur.update(new)
        else:
            parent[key] = new
    if not company.get("linkedin_url"):  # fall back to a LinkedIn company page any agent cited, if its slug matches the name
        key = re.sub(r"[^a-z0-9]", "", (company.get("name") or "").lower())
        for u in re.findall(r"https?://[a-z.]*linkedin\.com/company/[A-Za-z0-9_-]+", json.dumps(d)):
            slug = re.sub(r"[^a-z0-9]", "", u.rsplit("/", 1)[-1].lower())
            if key and (slug == key or slug.startswith(key) or key.startswith(slug)) and len(slug) >= 3:
                company["linkedin_url"] = "https://www.linkedin.com/company/" + u.rsplit("/", 1)[-1]
                break
    promoted = corroborate(d, flagged)  # never re-promote what the verifier downgraded or flagged
    for n in verif.get("new_findings", []) or []:
        d["verification_log"].append({"field_path": n.get("field_path", ""), "action": "new_finding", "detail": n.get("detail", "")})

    def compact(o):
        if isinstance(o, dict):
            for v in o.values():
                compact(v)
        elif isinstance(o, list):
            o[:] = [x for x in o if x is not None]
            for v in o:
                compact(v)
    compact(d)

    (folder / "dossier.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    (raw / "digest.md").write_text(digest(d, brief), encoding="utf-8")
    print(f"Wrote {folder / 'dossier.json'} and raw/digest.md · source rule marked {promoted} more facts verified")
    if missing:
        print(f"MISSING agent files: {', '.join(missing)}")
    tr = company.get("traction") or {}
    found = sum(1 for v in tr.values() if isinstance(v, dict) and v.get("status") not in (None, "not_found"))
    print(f"Traction metrics found {found}/{sum(1 for v in tr.values() if isinstance(v, dict))} · "
          f"investors rated {len((company.get('cap_table') or {}).get('investor_quality') or [])} · "
          f"copy-risk players {len((d.get('competition') or {}).get('copy_risk') or [])}")
    print(f"Competitors {len(d['competitors'])} · clients {len(company.get('top_clients') or [])} · "
          f"deals {len(market.get('comparable_deals') or [])} · corrections {len(verif.get('corrections', []))} · "
          f"analysis {'yes' if d['analysis'] else 'no'} · social {'yes' if d.get('social') else 'no'}")
    for why, c in manual:
        print(f"MANUAL ({why}): {c.get('field_path')} -> {json.dumps(c.get('new'), ensure_ascii=False)[:300]}")
    for x in dupes:
        print(f"DUPLICATE: {x}")
    for n in verif.get("new_findings", []) or []:
        print(f"NEW FINDING: {n.get('field_path')} :: {n.get('detail', '')[:200]}")


if __name__ == "__main__":
    main()
