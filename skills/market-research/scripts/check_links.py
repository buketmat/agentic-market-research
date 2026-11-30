#!/usr/bin/env python3
"""Check that every cited source link is reachable, and drop dead ones from the dossier.

Called by build_dossier.py (results cached in <run>/raw/links.json). Standard library only.

  ok       2xx or 3xx: the page opens
  blocked  401, 403, 405, 429, 999: the site blocks automated checks; it usually opens in a browser, so it is kept
  dead     404 or 410, or the domain does not exist: removed from every fact
  unknown  timeout, 5xx or network error: kept (could be a temporary problem)

A fact that loses all its sources because they are dead becomes `not_found`, with a note naming the dead link.
"""
import json
import socket
import ssl
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/126.0 Safari/537.36")
BLOCKED = {401, 403, 405, 406, 429, 451, 999}
DEAD = {404, 410}


def check(url):
    if not url or not url.startswith(("http://", "https://")):
        return "dead"
    ctx = ssl.create_default_context()
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, method=method, headers={"User-Agent": UA, "Accept": "text/html,*/*",
                                                                   "Accept-Language": "en"})
        try:
            with urllib.request.urlopen(req, timeout=8, context=ctx) as r:
                if method == "GET":
                    r.read(2048)
                return "ok" if r.status < 400 else ("dead" if r.status in DEAD else "unknown")
        except urllib.error.HTTPError as e:
            if e.code in DEAD:
                if method == "HEAD":
                    continue  # some servers answer HEAD wrongly; confirm with GET
                return "dead"
            if e.code in BLOCKED:
                if method == "HEAD":
                    continue
                return "blocked"
            if method == "HEAD":
                continue
            return "unknown"
        except urllib.error.URLError as e:
            reason = getattr(e, "reason", None)
            if isinstance(reason, socket.gaierror):
                return "dead"  # the domain does not exist
            if isinstance(reason, ssl.SSLError) and method == "HEAD":
                continue
            return "unknown"
        except Exception:
            if method == "HEAD":
                continue
            return "unknown"
    return "unknown"


def walk_sources(o, out):
    if isinstance(o, dict):
        for k in ("sources", "why_competitor_sources", "company_sources"):
            for s in o.get(k) or []:
                if isinstance(s, dict) and s.get("url"):
                    out.add(s["url"])
        if isinstance(o.get("source"), dict) and o["source"].get("url"):
            out.add(o["source"]["url"])
        for n in o.get("recent_news") or []:
            if isinstance(n, dict) and n.get("url"):
                out.add(n["url"])
        for k, v in o.items():
            if k != "social":
                walk_sources(v, out)
    elif isinstance(o, list):
        for v in o:
            walk_sources(v, out)


def apply(d, folder, quiet=False):
    """Check all links (cached), mark statuses, remove dead sources. Returns a summary dict."""
    cache_p = Path(folder) / "raw" / "links.json"
    cache = json.loads(cache_p.read_text()) if cache_p.exists() else {}
    urls = set()
    walk_sources(d, urls)
    todo = sorted(u for u in urls if u not in cache)
    if todo:
        with ThreadPoolExecutor(max_workers=24) as ex:
            for u, st in zip(todo, ex.map(check, todo)):
                cache[u] = st
        cache_p.parent.mkdir(parents=True, exist_ok=True)
        cache_p.write_text(json.dumps(cache, indent=1))
    dead = {u for u in urls if cache.get(u) == "dead"}
    lost = []

    def is_fact(o):
        return isinstance(o, dict) and "status" in o and ("value" in o or o.get("status") == "not_found")

    def fix(o, path="$"):
        if isinstance(o, dict):
            for k in ("sources", "why_competitor_sources", "company_sources"):
                if isinstance(o.get(k), list):
                    before = [s for s in o[k] if isinstance(s, dict)]
                    keep = [s for s in before if s.get("url") not in dead]
                    for s in keep:
                        if s.get("url") in cache:
                            s["link_status"] = cache[s["url"]]
                    if len(keep) != len(before):
                        o[k] = keep
                        if k == "sources" and is_fact(o) and not keep and o.get("status") not in ("not_found", "estimate"):
                            gone = [s.get("url") for s in before]
                            o["note"] = ("Source link no longer reachable: " + ", ".join(gone[:2]) + ". " + (o.get("note") or "")).strip()
                            o["status"], o["value"] = "not_found", None
                            o.pop("alternatives", None)
                            lost.append(path)
                        elif k == "sources" and is_fact(o) and o.get("status") == "verified" and len(keep) < 2:
                            o["status"] = "single_source"
            for k, v in o.items():
                if k != "social":
                    fix(v, f"{path}.{k}")
        elif isinstance(o, list):
            for i, v in enumerate(o):
                fix(v, f"{path}[{i}]")
    fix(d)
    # list items whose only evidence was a dead link are removed, so nothing is shown without a reachable source
    c = d.get("company") or {}
    dropped = 0
    for key in ("top_clients", "partnerships", "features", "use_cases", "key_people"):
        items = c.get(key) or []
        keep = [x for x in items if not (isinstance(x, dict) and isinstance(x.get("fact"), dict)
                                         and x["fact"].get("status") == "not_found"
                                         and "no longer reachable" in (x["fact"].get("note") or ""))]
        dropped += len(items) - len(keep)
        if items:
            c[key] = keep
    news = c.get("recent_news") or []
    c["recent_news"] = [n for n in news if not (isinstance(n, dict) and n.get("url") in dead)]
    dropped += len(news) - len(c["recent_news"])
    counts = {s: sum(1 for u in urls if cache.get(u) == s) for s in ("ok", "blocked", "unknown", "dead")}
    d.setdefault("meta", {})["links"] = {**counts, "checked": len(urls), "facts_lost": len(lost)}
    if not quiet:
        print(f"Links: {len(urls)} checked · {counts['ok']} open · {counts['blocked']} open in a browser only · "
              f"{counts['unknown']} not confirmed · {counts['dead']} dead, removed"
              + (f" · {len(lost)} facts lost their only source" if lost else "")
              + (f" · {dropped} items removed (only source dead)" if dropped else ""))
        for u in sorted(dead)[:10]:
            print(f"DEAD LINK: {u}")
    return counts


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    dj = folder / "dossier.json"
    d = json.loads(dj.read_text(encoding="utf-8"))
    apply(d, folder)
    dj.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
