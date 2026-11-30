---
name: market-research
description: Market landscape briefing in about 5 minutes - a "101" to a new market for people entering it. Main user: an analyst or associate who has to get up to speed on an unfamiliar market fast (a VC associate screening a sector before a founder call, corporate strategy, business development or M&A scouting a market, a founder checking a space, a consultant preparing a kickoff). Core value is the landscape, not market sizing: what the market is (60-second intro, definition, glossary), how it is organised (market map of sub-categories), who is in it (key competitors, big companies, small companies and new entrants), what the products do (feature comparison), what things cost (pricing), where it is going (product trends, drivers, consolidation, recent news), who buys it, barriers and gaps. Size and growth are included as rough, caveated ranges. Every fact is sourced and fact-checked. Ten research agents work in parallel, then a verifier re-checks the key facts while an analyst writes the intro, key findings, market map and glossary. Web report plus PDF and Word, with send buttons (Email, Slack / Teams, WhatsApp). Use when the user types /research:market-research or /market-research, or asks to research, map, understand or get up to speed on a market, industry, sector or category (e.g. "social listening", "AI visibility tools in Europe", "give me a 101 on B2B payments"). For one company, use /research:deep-research instead.
argument-hint: <market> [in <geography>] [<time frame>] [questions]
model: sonnet
effort: low
---

# Research market

**Skill version: 1.5.0** (2026-11-30). Target: the finished report about **5 minutes** after the user presses Enter.

`S` = `${CLAUDE_SKILL_DIR}/scripts`. Standard-library Python only.

## Purpose and main user
- **What it is:** a market landscape briefing for people entering a new market. A 101 to a new market.
- **Main user:** an analyst or associate who has to get up to speed on an unfamiliar market fast. In practice:
  - a VC associate or principal screening a sector before a founder call, or deciding whether a space deserves a deeper thesis;
  - corporate strategy, business development or M&A teams scouting a market they might enter or buy into;
  - a founder checking a market before building, or preparing the competition slide;
  - a consultant or agency preparing for a client kickoff in a new sector.
- **Core value is the landscape, not market sizing:** how the market is organised, who is in it (big and small), what the products do, what things cost, what is changing. Size and growth are secondary: show them as rough ranges with caveats, never as precise headline facts.
- **Not for:** final investment or board decisions on the numbers, or choosing a vendor (that needs reviews, demos and references).

**Speed is the point.** Ask nothing unless the market is missing or so vague that two very different markets fit (then one short question). Do no research yourself, read no agent files, and write no progress messages while agents work. Send independent calls in the same message.

## Step 1: Set up (one Bash call)
1. From `$ARGUMENTS` (or the user's message) take: the **market** in the user's own words, as the report title (e.g. "Social listening", "AI search visibility"; do not add "software" or "market"), the **geography** [Global], the **time frame** [past 5 years and 5-year forecast], anything said to be **in or out of scope**, and the user's **questions** [none].
2. `RUN` = `<current working directory>/market-research/<slug>-<YYYY-MM-DD>` (absolute path; slug = market and geography in lowercase with hyphens). Run:
   `python3 "S/market.py" init "RUN" "<Market>" <YYYY-MM-DD> [--geo "<geography>"] [--years "<time frame>"] [--include "..."] [--exclude "..."] [--q "<question>"]...`
   It prints an **agent prompt header**.

## Step 2: Research (ten agents, one message, all at once)
Each prompt = the header from Step 1 plus one line: `Output path: RUN/raw/<file>`.

| subagent_type | file | covers |
|---|---|---|
| `research:mr-size` | `size.json` | Definition, Size (TAM/SAM/SOM, top-down, bottom-up, analyst figures), Growth |
| `research:mr-segments` | `segments.json` | Segments by customer size, industry, region, use case |
| `research:mr-buyers` | `buyers.json` | Job titles, buying process, budget owner, pain points |
| `research:mr-players` | `players.json` | Leaders and challengers |
| `research:mr-entrants` | `entrants.json` | Niche players and new entrants |
| `research:mr-pricing` | `pricing.json` | Price ranges by segment, pricing models |
| `research:mr-forces` | `forces.json` | Drivers, barriers, regulation |
| `research:mr-deals` | `deals.json` | M&A (24 months) and gaps with evidence (funding rounds are collected but not shown in the report) |
| `research:mr-features` | `features.json` | Feature comparison, big vs small companies, entry prices, product trends |
| `research:mr-news` | `news.json` | Recent news about the market (12 months) |

Write no text while they work. Do not re-run a failed agent; the report shows that part as missing.

## Step 3: Check and summarise (two agents in parallel)
1. `python3 "S/market.py" merge "RUN"` → writes `market.json` and `raw/digest.md`.
2. In **one message**: `research:mr-verifier` (header + `Digest: RUN/raw/digest.md` + `Output path: RUN/raw/verification.json`) and `research:mr-analyst` (header + `Digest: RUN/raw/digest.md` + `Output path: RUN/raw/analysis.json`).

## Step 4: Build (one Bash call)
`python3 "S/market.py" merge "RUN" && python3 "S/market.py" build "RUN" --open`

This applies the verifier's corrections, adds the summary, opens every cited link (dead ones are dropped), writes `<Market>-Market-Research-<date>.html`, `.pdf` and `.docx` (Word, via `scripts/market_docx.py`) in RUN, and opens the report.
- **No AI phrases.** The build runs the AI-sentence test (`S/ai_sentence_lint.py`) on the report text and prints `PROBLEM: AI phrase:` lines. Fix every one: find the sentence in `RUN/raw/*.json` (one short `python3` replace), rewrite it plainly with the same facts, then `build` again until it reports `0 to fix`. Company and publisher names (e.g. Profound, Meticulous Research) are ignored automatically; leave direct quotes and cited titles as written. The same rule applies to your own reply in Step 5.
- If other `PROBLEM` lines appear, fix them only if they are few (one short `python3` patch to `market.json`, then `build` again).
- Then take one desktop screenshot of the report (built-in browser or Chrome) and check it by eye for broken layout before replying.

## Step 5: Reply (at most 8 lines)
- **<Market> (<geography>)**: the `Facts:` line and the minutes taken.
- Report and PDF paths as clickable links.
- TAM, forecast growth and how top-down, bottom-up and analyst figures compare (one line, from `market.json` `size_check`).
- A 1-line answer to each of the user's questions, if any.
- Missing parts, if an agent did not finish.
- One closing line offering company research on any player in the report: `/research:brief <company>` (about 20 seconds) or `/research:deep-research <company>` (about 5 minutes). If the user names a company to dig into, run that skill; do not research companies inside this skill.

## Rules
- **No AI sayings or phrases, anywhere** (report text, chat replies): no "X is not Y. It is Z.", "not just X but Y", "X, not Y" tails, "It isn't X. It's Y.", "From X to Y" openers, "Whether you're…", "The result?" reveals, trailing "…, highlighting/reflecting/showcasing/making it…", "serves as", "boasts", "a way of life", "speaks to", and the AI word list (vibrant, tapestry, testament, delve, landscape as a buzzword, robust, seamless, leverage, actionable, game-changer, cutting-edge, quietly, truly…). Say the thing directly.
- Evidence only: no opinions, ratings, scores, recommendations or "attractive market" verdicts. Gaps need sourced evidence. Missing facts show as "Not found"; never fill a gap yourself.
- Verified = two independent sources (different sites, at least one Tier 1 or 2), or one official source for what a company says about itself. Everything else is labelled ("one source", "our estimate", "sources disagree").
- Keep agent output out of your context: use script output and `python3 -c` one-liners only.
- Rebuild without researching again: `python3 "S/market.py" build "RUN" --open`.
- Report look: the deep-research "band" look, approved 2026-11-30: warm page, white panel, black header block, gold accent (#9a7a2c), grey At a glance band with thin dividers, capital section titles, gold-dot bullets on hairlines, trust marks as symbols (● ◐ ○ ◆). No boxes, no coloured chips, no green or purple. Sections: Overview (opens with "This market in 60 seconds") · Market map · Players (key competitors, big companies, small companies) · Features · Where it's going · News · Pricing · Size · Customers · Barriers · Gaps · Glossary · Sources. No funding-rounds section. Intro, market map and glossary come from mr-analyst. Defined in `scripts/market.py` (`TEMPLATE`, `build_html`). Do not change it unless the user asks.

## Change log
- **1.5.0 (2026-11-30):** part of the combined research plugin (`/research:market-research`, agents `research:mr-*`); the reply offers `/research:brief` or `/research:deep-research` on any player.
- **1.4.0 (2026-11-30):** moved into the research plugin (`/research:market-research`); agents are `research:mr-*`; the AI-sentence lint ships in `scripts/`.
- **1.3.0 (2026-11-30):** no AI phrases. Every mr- agent has a "Plain writing, no AI phrases" rule; the build runs `S/ai_sentence_lint.py` on the report text and prints `PROBLEM: AI phrase:` lines (company and publisher names ignored); fix and rebuild until `0 to fix`. The lint now also catches "…, not X." tails.
- **1.2.0 (2026-11-30):** positioned as a market landscape briefing, a 101 to a new market. Main user: an analyst or associate who has to get up to speed on an unfamiliar market fast. Landscape first; size and growth are secondary, shown as caveated ranges. Context note in every mr- agent.
- **1.1.0 (2026-11-30):**
  - Look: the deep-research band look (black header, gold accent, grey At a glance band, no boxes, no green or purple).
  - Header: "MARKET RESEARCH · Researched <date> · N sources · facts only…" on the top line; title = the market in the user's own words (no "software"); Download PDF + Download Word; send row (Email · Slack / Teams · WhatsApp · Save files) with the PDF and Word embedded in the page.
  - Content: 60-second intro as five labelled bullet groups; Market map; Players split into key competitors, big companies, small companies; feature comparison ("Coverage" column); Where it's going (growth, product trends, drivers, consolidation); Recent news; Glossary. No funding-rounds section.
  - Order: Overview · Market map · Players · Features · Where it's going · News · Pricing · Size · Customers · Barriers · Gaps · Glossary · Sources.
  - Agents: mr-features (min 14 vendors) and mr-news (min 10 searches) added; mr-analyst writes intro, market map and glossary, and never invents questions.
  - Build: Word export (scripts/market_docx.py); newest raw/<name>*.json wins, because agents cannot overwrite a file (ask for a new name such as features2.json).
- **1.0.0 (2026-11-30):** first version, eight research agents.
