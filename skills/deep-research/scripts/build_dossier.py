#!/usr/bin/env python3
"""Validate a dossier.json, compute quality stats, and render the HTML dossier.

Usage:
    python3 build_dossier.py <run folder>            # build the report, its PDF and its Word file
    python3 build_dossier.py <run folder> --check    # validate only
    Flags: --no-logos, --no-pdf, --no-linkcheck, --open (open the report in the default browser)

Writes:
    <run>/dossier.json                     (updated in place with meta.quality and stale flags)
    <run>/<Name>-Deep-Research-YYYY-MM-DD.html
    <run>/<Name>-Deep-Research-YYYY-MM-DD.pdf    (every tab, each on a new page; needs Chrome, Edge, Chromium or Brave)
    <run>/<Name>-Deep-Research-YYYY-MM-DD.docx   (the same report as an editable Word file)
"""
import json
import os
import re
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REF = HERE.parent / "references"
STALE_MONTHS = 24
# Facts about the past never go stale (a founding year stays true).
HISTORICAL = re.compile(r"founded_|funding_rounds|legal_entity|comparable_deals|founders|recent_news|\.date$")


def is_fact(o):
    return isinstance(o, dict) and "status" in o and ("value" in o or o.get("status") == "not_found")


def walk_facts(o, path="$"):
    """Yield (path, fact) for every Fact wrapper in the tree."""
    if isinstance(o, dict):
        if is_fact(o):
            yield path, o
        for k, v in o.items():
            if k in ("sources", "alternatives"):
                continue
            yield from walk_facts(v, f"{path}.{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from walk_facts(v, f"{path}[{i}]")


def parse_as_of(s):
    if not s:
        return None
    s = str(s).strip()
    for fmt in ("%Y-%m-%d", "%Y-%m", "%Y"):
        try:
            return datetime.strptime(s[: len(datetime.now().strftime(fmt))], fmt).date()
        except ValueError:
            continue
    return None


def months_between(a, b):
    return (b.year - a.year) * 12 + (b.month - a.month)


def validate_and_score(d):
    research_date = parse_as_of(d.get("meta", {}).get("research_date")) or date.today()
    problems, warnings = [], []
    total = sourced = verified = conflicts = stale = not_found = 0

    for path, f in walk_facts(d):
        total += 1
        st = f.get("status")
        srcs = f.get("sources") or []
        if st not in ("verified", "single_source", "estimate", "conflict", "not_found"):
            problems.append(f"{path}: unknown status {st!r}")
        if st == "not_found":
            not_found += 1
            continue
        if f.get("value") is None:
            problems.append(f"{path}: status {st} but value is null (use not_found)")
        if st == "estimate":
            if not f.get("method"):
                problems.append(f"{path}: estimate without method")
        elif not srcs:
            problems.append(f"{path}: {st} fact has no sources")
        if st == "conflict":
            conflicts += 1
            if not f.get("alternatives"):
                problems.append(f"{path}: conflict without alternatives")
        if st == "verified":
            verified += 1
            if srcs and len({s.get('publisher') or s.get('url') for s in srcs}) < 2 and not any(s.get("tier") == 1 for s in srcs):
                warnings.append(f"{path}: verified with fewer than 2 sources and no Tier-1 source")
        if srcs or st == "estimate":
            sourced += 1
        for s in srcs:
            if not s.get("url"):
                problems.append(f"{path}: source without url")
            if s.get("tier") not in (1, 2, 3):
                warnings.append(f"{path}: source tier missing for {s.get('url')}")
        if st == "verified" and srcs and (all(s.get("tier") == 3 for s in srcs) or (
                len({s.get("publisher") or s.get("url") for s in srcs}) < 2 and not any(s.get("tier") == 1 for s in srcs))):
            # Source rule: Tier-3 alone can never be more than single_source. Auto-downgrade and log it.
            f["status"] = "single_source"
            verified -= 1
            d.setdefault("verification_log", []).append(
                {"field_path": path.lstrip("$."), "action": "downgraded",
                 "detail": "Build check: verified on Tier-3 sources only, downgraded to single source."})
            warnings.append(f"{path}: downgraded verified -> single_source (Tier-3 only)")
        a = parse_as_of(f.get("as_of"))
        if a:  # recompute every build; only keep a manual stale flag when as_of is unknown
            f["stale"] = months_between(a, research_date) > STALE_MONTHS and not HISTORICAL.search(path)
        if f.get("stale"):
            stale += 1

    c = d.get("company", {})
    for o in c.get("offices", []) or []:
        if o.get("lat") is None or o.get("lng") is None:
            warnings.append(f"office {o.get('city')}: missing lat/lng (not shown on map)")
    for m in c.get("markets_served", []) or []:
        if not m.get("iso2"):
            warnings.append(f"market {m.get('country_or_region')}: missing iso2 (not shaded on map)")
    for k in ("meta", "company", "market", "competitors", "analysis"):
        if k not in d:
            problems.append(f"missing top-level section: {k}")
    if not d.get("competitors"):
        warnings.append("no competitors")
    if not (d.get("market", {}).get("positioning_axes")):
        warnings.append("no positioning axes; market map will be empty")

    measured = total - not_found
    d.setdefault("meta", {})["quality"] = {
        "facts_total": total,
        "facts_sourced_pct": round(100 * sourced / measured, 1) if measured else 0,
        "facts_verified_pct": round(100 * verified / measured, 1) if measured else 0,
        "conflicts": conflicts,
        "stale": stale,
        "not_found": not_found,
    }
    return problems, warnings


UA = {"User-Agent": "Mozilla/5.0 (Macintosh) dossier-builder"}


def _get(url, limit=400_000):
    import urllib.request
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=4) as r:
        return r.read(limit + 1), (r.headers.get("content-type") or "").split(";")[0].strip()


def fetch_logo(website):
    """Return a data: URI for a company's logo, or None. Tries the site's own icons, then Google's favicon service."""
    import base64
    from urllib.parse import urljoin, urlparse
    if not website:
        return None
    site = website if website.startswith("http") else "https://" + website
    domain = urlparse(site).netloc
    cands = []
    try:
        html, _ = _get(site, 600_000)
        html = html.decode("utf-8", "ignore")
        for tag in re.findall(r"<link[^>]+>", html, flags=re.I):
            rel = re.search(r'rel=["\']([^"\']+)', tag, re.I)
            href = re.search(r'href=["\']([^"\']+)', tag, re.I)
            if not rel or not href or "icon" not in rel.group(1).lower():
                continue
            if "dark" in tag.lower():
                continue
            score = 3 if "apple-touch" in rel.group(1).lower() else 2 if href.group(1).lower().endswith(".svg") else 1
            m = re.search(r'sizes=["\'](\d+)', tag)
            score += min(int(m.group(1)), 512) / 1000 if m else 0
            cands.append((score, urljoin(site, href.group(1))))
    except Exception:
        pass
    cands.sort(reverse=True)
    urls = [u for _, u in cands] + [f"https://www.google.com/s2/favicons?domain={domain}&sz=128"]
    for u in urls:
        try:
            b, ct = _get(u)
            if len(b) > 400_000 or len(b) < 100:
                continue
            if not ct.startswith("image/"):
                ct = "image/svg+xml" if u.endswith(".svg") else "image/png"
            if ct == "image/png" and b[:8] == b"\x89PNG\r\n\x1a\n":
                import struct
                w, h = struct.unpack(">II", b[16:24])
                if w < 32 and "google.com" not in u:
                    continue
            return f"data:{ct};base64,{base64.b64encode(b).decode()}"
        except Exception:
            continue
    return None


def add_local_logo(d, folder):
    """Use <folder>/logo.png (transparent, from the snapshot's fetch_logo.py) for the header and the download links."""
    import base64
    png, svg = folder / "logo.png", folder / "logo.svg"
    if not png.exists():
        return
    c = d.setdefault("company", {})
    uri = "data:image/png;base64," + base64.b64encode(png.read_bytes()).decode()
    c["logo_data"] = c["logo_download"] = uri
    try:
        import struct
        w, h = struct.unpack(">II", png.read_bytes()[16:24])
        c["logo_wide"] = w > 1.6 * h
    except Exception:
        pass
    if svg.exists():
        c["logo_svg"] = "data:image/svg+xml;base64," + base64.b64encode(svg.read_bytes()).decode()


def add_logos(d, folder):
    """Fetch all logos at the same time (cached in logos.json)."""
    from concurrent.futures import ThreadPoolExecutor
    cache_p = folder / "logos.json"
    cache = json.loads(cache_p.read_text()) if cache_p.exists() else {}
    targets = [d.get("company", {})] + [c.get("profile", {}) for c in d.get("competitors", [])]
    todo = sorted({p.get("website") for p in targets if p.get("website") and p.get("website") not in cache})
    if todo:
        with ThreadPoolExecutor(max_workers=12) as ex:
            for site, uri in zip(todo, ex.map(fetch_logo, todo)):
                cache[site] = uri
    for p in targets:
        if cache.get(p.get("website")):
            p["logo_data"] = cache[p["website"]]
    cache_p.write_text(json.dumps(cache))
    have = sum(1 for p in targets if p.get("logo_data"))
    print(f"Logos: {have}/{len(targets)} companies ({len(todo)} fetched)")


def find_browser():
    """A Chromium-based browser for headless PDF printing (Chrome, Edge, Chromium, Brave)."""
    env = os.environ.get("REPORT_BROWSER") or os.environ.get("BRIEF_RESEARCH_BROWSER")
    cands = [env] if env else []
    cands += [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
    ]
    for exe in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge",
                "msedge", "chrome"):
        found = shutil.which(exe)
        if found:
            cands.append(found)
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


def print_pdf(html_path, pdf_path):
    """Print every tab of the report (html#print-all), each on a new A4 page, with a Chromium browser."""
    import subprocess
    chrome = find_browser()
    if not chrome:
        print("PDF: no Chrome, Edge, Chromium or Brave found, so no PDF")
        return False
    subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", "--virtual-time-budget=10000",
                    "--window-size=760,1200", f"--print-to-pdf={pdf_path}", html_path.resolve().as_uri() + "#print-all"],
                   capture_output=True, timeout=180)
    return pdf_path.exists()


def safe_json(o):
    # Safe to embed inside <script type="application/json">
    return json.dumps(o, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def slug_name(name):
    return re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-") or "Company"


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    folder = Path(sys.argv[1])
    check_only = "--check" in sys.argv
    dj = folder / "dossier.json"
    d = json.loads(dj.read_text(encoding="utf-8"))

    if "--no-linkcheck" not in sys.argv and not check_only:
        sys.path.insert(0, str(HERE))
        import check_links
        check_links.apply(d, folder)
    problems, warnings = validate_and_score(d)
    q = d["meta"]["quality"]
    print(f"Facts: {q['facts_total']} | sourced {q['facts_sourced_pct']}% | verified {q['facts_verified_pct']}% | "
          f"conflicts {q['conflicts']} | stale {q['stale']} | not found {q['not_found']}")
    for p in problems:
        print("PROBLEM ", p)
    for w in warnings:
        print("warning ", w)
    if check_only:
        sys.exit(1 if problems else 0)

    dj.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    name = (d["meta"].get("subject") if d["meta"].get("mode") == "topic" else None) or d.get("company", {}).get("name") or d["meta"].get("company_slug", "Company")
    if len(name) > 40:
        name = d["meta"].get("company_slug", name[:40])
    # Logos are added to an in-memory copy only, so dossier.json stays small and editable.
    if "--no-logos" not in sys.argv:
        add_logos(d, folder)
    add_local_logo(d, folder)
    stamp = d["meta"].get("research_date") or date.today().isoformat()
    stem = f"{slug_name(name)}-Deep-Research-{stamp}"
    out, pdf, docx = folder / f"{stem}.html", folder / f"{stem}.pdf", folder / f"{stem}.docx"
    if "--no-pdf" not in sys.argv:
        d["meta"]["report_pdf"] = pdf.name
    try:
        sys.path.insert(0, str(HERE))
        import export_docx
        export_docx.build(json.loads(dj.read_text(encoding="utf-8")), str(docx))  # no logos inside, keeps it small
        d["meta"]["report_docx"] = docx.name
    except Exception as e:  # never block the report on the Word export
        print(f"Word: export failed ({e})")
    tpl = (REF / "dossier-template.html").read_text(encoding="utf-8")
    world = (REF / "world-110m.json").read_text(encoding="utf-8")
    iso = (REF / "iso2-numeric.json").read_text(encoding="utf-8")
    html = (tpl.replace("__TITLE__", f"{name}: deep research".replace("<", ""))
               .replace("__DOSSIER_JSON__", safe_json(d))
               .replace("__WORLD_TOPO__", world.replace("</", "<\\/"))
               .replace("__ISO_MAP__", iso))
    out.write_text(html, encoding="utf-8")
    print(f"Report: {out.resolve()}  ({len(html)//1024} KB)")
    if "--no-pdf" not in sys.argv and print_pdf(out, pdf):
        print(f"PDF: {pdf.resolve()}  ({pdf.stat().st_size // 1024} KB)")
        if pdf.stat().st_size < 12_000_000:  # the report carries its PDF, so "Email (HTML + PDF)" and "Download PDF" work anywhere
            import base64
            html += '\n<script type="application/octet-stream" id="pdf-b64">%s</script>\n' % base64.b64encode(pdf.read_bytes()).decode("ascii")
            out.write_text(html, encoding="utf-8")
    elif "--no-pdf" not in sys.argv:
        d["meta"].pop("report_pdf", None)
        out.write_text(html.replace('"report_pdf":"%s",' % pdf.name, ""), encoding="utf-8")
    if docx.exists():
        print(f"Word: {docx.resolve()}  ({docx.stat().st_size // 1024} KB)")
    if "--open" in sys.argv:
        import webbrowser
        webbrowser.open(out.resolve().as_uri())
    if problems:
        print(f"{len(problems)} problems found: fix dossier.json and rebuild before publishing.")
        sys.exit(1)


if __name__ == "__main__":
    main()
