# Agentic Market Research for Claude Code

Three research tools in one plugin: `/research:brief` and `/research:deep-research` for companies, `/research:market-research` for markets. Market research can hand any player in its report to the company tools.

**Type a company or a market. Get a sourced, fact-checked report: a one-page company brief in about 20 seconds, a full company dossier or a market 101 in about 5 minutes.**

**Who it's for:** Investors (VCs, angels, private equity) · Analysts and consultants · Corporate deal and strategy teams · Sales and marketing teams · Founders · Job seekers and recruiters · Journalists and podcasters

![Example report: a brief on Revolut with key figures, key points, competitors and sources](examples/report-screenshot.png)

```
/research:brief Revolut
```

What it does, the numbers, main competitors, recent news and red flags. Four fast AI agents search in parallel, and the report opens in your browser right away and fills in live, with PDF and Word downloads. See more finished examples in [`examples/`](examples/).

**No API keys and no extra cost.** It runs inside Claude Code and uses Claude Code's built-in web search. Research counts toward your normal Claude plan usage.

## Install

In Claude Code, run:

```
/plugin marketplace add buketmat/agentic-market-research
/plugin install research@research
```

Then restart Claude Code (or run `/reload-plugins`).

## Use

| Command | What you get | Status |
|---|---|---|
| `/research:brief <company>` | A short, sourced snapshot in about 20 seconds | Available |
| `/research:deep-research <company>` | A full, sourced dossier (competition, funding and cap table, traction and more) as an interactive report plus PDF and Word, in about 5 minutes | Available |
| `/research:market-research <market>` | A 101 to a market: market map, players big and small, feature comparison, pricing, trends, news, size ranges and gaps, with PDF and Word, in about 5 minutes | Available |

```
/research:brief Profound
/research:brief linear.app
/research:deep-research Peec AI
/research:market-research social listening
/research:market-research AI search visibility in Europe
```

Or just ask: *"Give me a brief on Revolut."* or *"Give me a 101 on B2B payments."* A market report can hand any company in it to the brief or deep research.

The report is saved in a `company-briefs/<company>-<date>/` folder inside the folder you're working in, and opens in your browser. See finished examples in [`examples/`](examples/): Revolut (late-stage private), Profound (fast-growing AI startup), Linear (startup, no red flags) and Bolt (startup with red flags).

## Deep research

![Example deep research report on Peec AI: header with downloads, tabs, At a glance figures and key findings](examples/deep-research-screenshot.png)

```
/research:deep-research Peec AI
/research:deep-research Pismo for a supplier check
/research:deep-research linear.app as a buyer: how does pricing compare with Jira?
```

A full, sourced dossier in **about 5 minutes**. No questions asked: type a company and it runs. The brief is written for an investor unless you say otherwise ("for a supplier check", "as a buyer", "we're building a competitor"). Any questions you add are answered first.

**What it covers**

| Area | In detail |
|---|---|
| **Competition** | Direct, indirect, substitutes and incumbents who might move in; a positioning map and a feature comparison; why the company wins (switching costs, data or network effects, distribution, price); and what the category leader or larger players reaching the same buyers already offer or have announced, i.e. what happens if they copy it |
| **Funding and cap table** | Every round with amount, valuation and lead investors; investor quality (top-tier funds, notable angels); founder ownership and shareholder filings; liquidation preferences, ratchets and other terms; whether the valuation is in line with similar deals |
| **Traction** | Revenue (ARR or MRR, growth, recurring vs one-off); retention (net revenue retention, churn, cohorts); engagement (DAU/MAU, usage); customers, case studies and concentration (any client above 20% of revenue); pipeline and sales-cycle length |
| **Also** | Identity, team, product and pricing, market size (published estimates and a bottom-up model), industry forces, regulation, comparable deals and likely acquirers, clients and partners, recent news, red flags, and what people say online (in its own tab, marked unofficial) |

Many of these numbers are private (retention, cohorts, cap table, terms). When there is no public source, the report says "Not found" and says where to get it, e.g. "ask for monthly cohort retention". It never guesses.

**How it works**

```
company ──► 11 research agents in parallel ──► merge ──► verifier + analyst in parallel ──► report + PDF
  dr-profiler     identity, team, headcount, offices       dr-market       market size, trends, regulation
  dr-funding      rounds, investors, cap table, valuation  dr-deals        comparable deals, likely acquirers
  dr-product      product, pricing, public signals         dr-competitors  competitors, positioning map, feature matrix
  dr-traction     revenue, retention, engagement, sales    dr-moat         why it wins, copy risk from giants
  dr-news         news and red-flag sweep                  dr-ecosystem    clients, case studies, partnerships
  dr-social       what people say (unofficial)
```

- **Built for speed:** each agent owns a narrow set of fields, sends its searches and page fetches in one parallel round (a second round only to fill gaps), and writes a small file once. Agents run on Claude Sonnet.
- **Every fact carries a status:** verified (two independent sources, or one official source), single source, estimate (with its method), conflict (both values shown) or not found.
- **Every link is checked:** before the report is built, each cited URL is opened. Dead links are removed, and a fact whose only source is dead is shown as "Not found" rather than kept on a broken link. Every tab lists its own sources, numbered to match the text.
- **The verifier tries to disprove the key facts** with fresh searches (funding, valuation, revenue, headcount, market size, top clients and competitors) and sweeps the last 90 days of news, while the **analyst** writes the answers, findings and questions from the facts only: no verdicts, ratings or recommendations.

**What you get** (in `company-deep-research/<company>-<date>/`)

| File | What it is |
|---|---|
| `<Company>-Deep-Research-<date>.html` | The interactive report, in ten tabs: **Overview** (key findings, summary, key figures, map, news), with a **Send this report** bar (email, Slack or Teams, WhatsApp, share menu), icon tabs and *On this page* jump links on every tab · **Founders** (team, identity, funding rounds, investors and cap table, valuation check) · **Market** (size, regulation, deals, acquirers) · **Product** (proposition, features, pricing, business model) · **Clients & Partners** · **Competition** (map, competitors, why it wins, what if a giant copies it, feature comparison) · **Industry** · **Investor Lens** (your questions answered, traction, potential, flags, risks, possible questions, industry dynamics) · **Socials** (what people say, unofficial) · **Sources**. Light and dark modes, phone layout. Default look: the same approved design as the brief (`band`: warm page, white sheet, grey "At a glance" band, capital section titles, green accents; see `skills/brief/DESIGN.md`); other looks via `?look=` on the report address or `meta.look`: midnight-gold, champagne, navy, editorial, charcoal, violet, gold-navy, gold-black, gold-burgundy, rose-gold, platinum, mono-luxe. |
| `<Company>-Deep-Research-<date>.pdf` and `.docx` | The report to download, as a PDF and an editable Word file: one A4 page per tab with its key content, each page ending with its numbered, clickable sources, and a full source list at the end. |
| `dossier.json` and `raw/` | All the data and each agent's output, so you can rebuild or reuse it. |

A deep research uses many more web searches than a brief (often 80 to 100), so it uses more of your plan.

## Market research

![Example market research report on social listening: header with downloads, section tabs, the market in 60 seconds and At a glance figures](examples/market-research-screenshot.png)

A market landscape briefing in about 5 minutes: a 101 to a market you are new to. Ten agents research in parallel (size and growth, segments, buyers, leaders, new entrants, pricing, drivers and barriers, deals and gaps, feature comparison, news). A verifier re-checks the headline numbers while an analyst writes the 60-second intro, market map and glossary.

```
/research:market-research social listening
/research:market-research AI search visibility in Europe
```

## What's in the brief

Short on purpose: tiles and one-line points.

| Part | What you get |
|---|---|
| **Header** | Logo, name, one-line description, website, LinkedIn page, research date |
| **At a glance** | Founded, HQ, CEO, employees, revenue, profit, and either stock and market cap or total raised, valuation and last round |
| **Key points** | 3 to 5 sourced points the tiles don't cover |
| **What they sell** | How the company positions itself, products as small cards, business model, customers, investors |
| **Main competitors** | 3 to 5 closest competitors with their icons, category, market position |
| **Recent news** | 3 to 5 dated items from the last 12 months |
| **Red flags** | Only shown when something is found. Every company is checked for layoffs, founder departures, lawsuits or regulatory trouble, a down round and a long gap since the last raise (18 months or more), plus other serious problems such as data breaches, executive exits, losing a major customer or cash trouble |
| **Sources** | A sidebar of 10 to 16 sources with site icons, marked Official or Press |

It's a brief, so the text stays clean: no footnote numbers. Every source used is listed in the sidebar. Facts that weren't found are listed at the end; the agents are told never to guess. A Copy button copies the brief as text, and a Download menu gives you a PDF, a Word file (.docx) and a single-file HTML version.

## How it works

```
                ┌─ cr-company  (what it does, products, founded, HQ, CEO, size, LinkedIn)
                ├─ cr-money    (revenue, profit, market cap or funding, down rounds)
 company name ──┼─ cr-news     (last 12 months, red-flag searches)          ──► live report ──► report.html
                ├─ cr-market   (main competitors, category, position)            fills in        + PDF + Word
                └─ report.py   (logo, live page, merge, red flags, exports)
```

- **Four research agents** (`agents/`) run on Claude Haiku at low effort for speed. Each sends two or three web searches at once, in a single round, and writes a small JSON file listing at most four sources.
- **The script** (`skills/brief/scripts/report.py`, Python standard library only) starts at the same time. It fetches the logo, opens a live page that fills in as each agent's file lands, then merges the four files, removes duplicate sources, keeps only dated news from the last 12 months, works out the red flags, and writes the final report, PDF and Word file.

## Speed

The report opens in your browser a few seconds after you press Enter, with the logo and name, and fills in live as each agent finishes. In tests the full report was complete about 20 to 23 seconds after the agents started (plus about 5 seconds for Claude to start them). Search speed varies a little from run to run. Hosted research apps can be faster because they call a search API directly; this plugin trades a few seconds for running inside Claude Code at no extra cost.

## Downloads

Every run saves `<Company>-brief-<date>.pdf` and `<Company>-brief-<date>.docx` next to the report. The PDF is A4, two pages at most. Page 1 is the whole brief (the layout shrinks until it fits); page 2 is the list of sources, each a clickable link. It's made with the Chrome, Edge or Chromium already on your computer; if none is installed, the Download PDF button opens your browser's Save as PDF instead. To use a specific browser, set `BRIEF_RESEARCH_BROWSER` to its path.

## Look

The report uses a clean layout with soft colours: one tinted band for the key figures, open sections with hairlines and clear capital section titles. It has light and dark modes and a phone layout. To try another built-in look, set `BRIEF_RESEARCH_THEME` to `square`, `editorial`, `memo`, `sheet` or `classic`.

## Requirements

- Claude Code with web search available (a Claude Pro, Max, Team or Enterprise plan, or an Anthropic API key)
- Python 3.8 or newer (preinstalled on macOS and most Linux; on Windows, install it from python.org). Nothing else to install.

## Good to know

- A brief uses about 11 web searches and 4 small agents. A deep research uses many more (see above).
- The report shows site icons from Google's public favicon service, so opening it loads those small images from Google.
- Small private companies often have gaps, and the report shows them as "Not found".
- Facts are gathered by AI. Check anything important at the source before you rely on it. The report gives evidence and makes no recommendations.

## License

MIT
