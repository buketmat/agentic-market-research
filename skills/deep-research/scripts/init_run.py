#!/usr/bin/env python3
"""Set up a deep-research run in one call: the run folder, raw/request.json and raw/scope.json.

Usage:
    python3 init_run.py <run folder> "<Company name>" <domain> <YYYY-MM-DD> [--audience vc|vendor|startup|customer]
                        [--q "question"]... [--context "who is asking"] [--no-social]

Prints the folder and a ready-made prompt header to paste into every agent.
"""
import argparse
import json
import time
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("name")
    ap.add_argument("domain")
    ap.add_argument("date")
    ap.add_argument("--audience", default="vc", choices=["vc", "vendor", "startup", "customer"])
    ap.add_argument("--q", action="append", default=[])
    ap.add_argument("--context", default="")
    ap.add_argument("--no-social", action="store_true")
    a = ap.parse_args()

    run = Path(a.run).resolve()
    raw = run / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    if (run / "dossier.json").exists():
        (run / "dossier.json").rename(run / f"dossier-previous-{int(time.time())}.json")
    domain = a.domain.replace("https://", "").replace("http://", "").strip("/")
    objective = {"vc": "Decide whether {n} is worth an investor meeting", "vendor": "Check whether {n} is safe to buy from or partner with",
                 "startup": "Find where a new entrant can win against {n}", "customer": "Decide whether to buy from {n}"}[a.audience]
    request = {"objective": objective.format(n=a.name), "audience": a.audience, "mode": "company", "subject": a.name,
             "requester_context": a.context, "key_questions": a.q, "depth": "full", "unofficial": not a.no_social,
             "skip": [], "outputs": ["html", "pdf", "docx"]}
    scope = {"name": a.name, "domain": domain, "research_date": a.date}
    (raw / "request.json").write_text(json.dumps(request, ensure_ascii=False, indent=1), encoding="utf-8")
    (raw / "scope.json").write_text(json.dumps(scope, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"RUN={run}")
    print("Agent prompt header:")
    print(f"Company: {a.name}\nDomain: {domain}\nResearch date: {a.date}\nAudience: {a.audience}"
          + (f"\nRequester context: {a.context}" if a.context else "")
          + (f"\nMust answer: {json.dumps(a.q, ensure_ascii=False)}" if a.q else ""))


if __name__ == "__main__":
    main()
