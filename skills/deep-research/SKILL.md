---
name: deep-research
description: Deep company research in about 5 minutes: a full, sourced and fact-checked dossier on one company, as an interactive web report plus a PDF and a Word report (one page per tab, every source numbered and link-checked). Twelve research agents work in parallel (identity and team; funding, investors, cap table and valuation; product and pricing; traction such as revenue, growth, retention, engagement, concentration and sales cycle; news and red flags; market size and trends; deals; competitors with a positioning map; a feature comparison built from each rival's own pages; why it wins and what happens if Google, Microsoft or the category leader copies it; clients and partners; and what people say online), then a verifier re-checks the key facts while an analyst writes the answers and findings. No questions asked. Use when the user types /company-research:deep-research, or asks for deep, full or in-depth research, a dossier, due diligence, an investment memo, a supplier check or a buyer's assessment of a company. For a 20-second overview, use /company-research:brief instead.
argument-hint: <company name or website> [for a VC | supplier check | startup | buyer] [questions]
model: sonnet
effort: low
---

# Company Research: deep research

**Skill version: 3.4.0.** Target: the finished report about **5 minutes** after the user presses Enter.

`S` = `${CLAUDE_SKILL_DIR}/scripts`. Run scripts with `python3` (or `python` if that is missing). Standard library only.

**Speed is the point.** Ask nothing unless the company is missing or two real companies share the name. Do no research yourself beyond finding the domain, read no agent files, and write no progress messages while agents work. Send independent calls in the same message.

## Step 1: Set up (one Bash call)
1. Company = `$ARGUMENTS` (or the user's message). Domain: use the website if given, or a well-known company's official domain if you are sure of it; otherwise run **one** web search to find it.
2. From the message (defaults in brackets): audience [`vc`] — `vendor` for "supplier check / vendor / partner", `startup` for "we're building / founder / compete with", `customer` for "buyer / should we buy / choose a provider"; the user's own questions [none]; who is asking [none]; social listening [on; off for "no social" or "official sources only"].
3. `RUN` = `<current working directory>/company-deep-research/<slug>-<YYYY-MM-DD>` (slug = lowercase name with hyphens; absolute path). Run:
   `python3 "S/init_run.py" "RUN" "<Company>" <domain> <YYYY-MM-DD> --audience <a> [--q "<question>"]... [--context "<who>"] [--no-social]`
   It prints an **agent prompt header** (company, domain, date, audience, must-answer questions).

## Step 2: Research (twelve agents, one message, all at once)
Send all of these Agent calls in **one message**. Each prompt is the header from Step 1 plus one line: `Output path: RUN/raw/<file>`.

| subagent_type | file |
|---|---|
| `company-research:dr-profiler` | `profiler.json` |
| `company-research:dr-funding` | `funding.json` |
| `company-research:dr-product` | `product.json` |
| `company-research:dr-traction` | `traction.json` |
| `company-research:dr-news` | `news.json` |
| `company-research:dr-market` | `market.json` |
| `company-research:dr-deals` | `deals.json` |
| `company-research:dr-competitors` | `competitors.json` |
| `company-research:dr-features` | `features.json` |
| `company-research:dr-moat` | `moat.json` |
| `company-research:dr-ecosystem` | `ecosystem.json` |
| `company-research:dr-social` | `social.json` (leave out if social listening is off) |

**Write no text while they work**, not even when one finishes. Do not re-run a failed agent; the report shows its part as missing.

## Step 3: Check and analyse (two agents in parallel)
1. Run `python3 "S/merge_raw.py" "RUN"`. It writes `dossier.json` and `raw/digest.md`.
2. In **one message**, send both:
   - `company-research:dr-verifier`: header + `Digest: RUN/raw/digest.md` + `Output path: RUN/raw/verification.json`
   - `company-research:dr-analyst`: header + `Digest: RUN/raw/digest.md` + `Output path: RUN/raw/analysis.json`

## Step 4: Build (one Bash call)
`python3 "S/merge_raw.py" "RUN" --skill-version 3.4.0 && python3 "S/build_dossier.py" "RUN" --open`

This applies the verifier's corrections, adds the analysis, checks every source link, fetches logos, writes the web report, the PDF and the Word file (one page per tab, each tab ending with its numbered, clickable sources), and opens the report.
- If a `MANUAL` line changes a headline number (funding, revenue, headcount, market size), patch that fact in `dossier.json` with one short `python3` command, and also fix the same number in `analysis` if it appears there. Then run `build_dossier.py "RUN"` again. Skip minor ones.
- If the build prints `PROBLEM` lines, fix them the same way only if they are few; otherwise leave them (the report still renders).

## Step 5: Reply (at most 8 lines)
- **<Company>**: the `Facts:` line (facts, % sourced, % verified, conflicts) and the minutes taken.
- The report, PDF and Word paths (from the `Report:`, `PDF:` and `Word:` lines), as clickable links, plus the `Links:` line.
- A 1-line answer to each of the user's questions, if they asked any (from `analysis.answers`, via a `python3 -c` one-liner).
- The 2–3 most important verifier corrections or red flags, if any.
- Missing parts, if an agent did not finish.

## Rules
- **Keep the approved look.** The report design (web, and the one-page-per-tab print layout used for the PDF) lives in `references/dossier-template.html`, and the Word layout in `scripts/export_docx.py`; do not change them unless the user asks.
- Evidence only: no opinions, ratings or advice. Missing facts show as "Not found"; never fill a gap yourself.
- Unofficial research stays in its own tab, marked not verified.
- Keep agent output out of your context: use the script output and `python3 -c` one-liners only.
- Rebuild without researching again: `python3 "S/build_dossier.py" "RUN" --open`.
- PDF: made with the Chrome, Edge, Chromium or Brave already installed (`REPORT_BROWSER` picks one). Without one, the web report and the Word file are still written.
- Every cited link is opened before the build (`scripts/check_links.py`, cached in `raw/links.json`). Dead links are removed, and a fact whose only source is dead becomes "Not found". Mention dead links in the reply only if a headline fact was lost.
