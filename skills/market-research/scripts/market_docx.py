#!/usr/bin/env python3
"""Write the /market-research report as an editable Word file (.docx), standard library only.
Helpers adapted from the company deep-research export (export_docx.py). Same sections as the web report.

Usage: python3 market_docx.py <run>/market.json <out.docx>
"""
import html
import json
import re
import sys
import zipfile

ACCENT, MUTED, INK, RED, AMBER, GREEN = "9A7A2C", "6D6A63", "1B1B19", "B3261E", "9A5C06", "9A7A2C"
STATUS = {"verified": "●", "single_source": "◐", "estimate": "○", "conflict": "◆"}
LENS = {"vc": "Investor Lens", "vendor": "Supplier check", "startup": "Startup playbook", "customer": "Buyer's guide"}


def _x(s):
    return html.escape(str(s), quote=False)


def is_fact(o):
    return isinstance(o, dict) and "status" in o and ("value" in o or o.get("status") == "not_found")


def usd(n):
    try:
        n = float(n)
    except (TypeError, ValueError):
        return str(n)
    a = abs(n)
    if a >= 1e9:
        return "$%sB" % ("%.1f" % (n / 1e9)).rstrip("0").rstrip(".")
    if a >= 1e6:
        return "$%sM" % ("%.1f" % (n / 1e6)).rstrip("0").rstrip(".")
    if a >= 1e3:
        return "$%dk" % round(n / 1e3)
    return "$%d" % n


def text(v, money=False):
    """Plain text for any value (numbers, lists, dicts such as pricing plans)."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, (int, float)):
        return usd(v) if money else ("%g" % v if isinstance(v, float) else str(v))
    if isinstance(v, list):
        return ", ".join(text(x) for x in v if x not in (None, ""))
    if isinstance(v, dict):
        return "; ".join("%s: %s" % (k.replace("_", " "), text(x)) for k, x in v.items() if x not in (None, ""))
    return re.sub(r"\s+", " ", str(v)).strip()


class Doc:
    def __init__(self):
        self.body, self.rels, self.sources, self.src_index, self.used = [], [], [], {}, set()

    # ---- sources
    def cite(self, f):
        nums = []
        for s in (f or {}).get("sources") or []:
            u = s.get("url") if isinstance(s, dict) else None
            if not u:
                continue
            if u not in self.src_index:
                self.sources.append(s)
                self.src_index[u] = len(self.sources)
            nums.append(self.src_index[u])
        self.used.update(nums)
        return nums

    def cite_list(self, srcs, size=15):
        nums = self.cite({"sources": srcs or []})
        return self.run(" " + ",".join(map(str, nums)), size=size, color=ACCENT, sup=True) if nums else ""

    def tab_sources(self):
        ns = sorted(self.used)
        self.used = set()
        if not ns:
            return
        runs = [self.run("Sources  ", bold=True, size=14, color=MUTED)]
        for n in ns:
            s = self.sources[n - 1]
            label = (s.get("publisher") or re.sub(r"^https?://(www\.)?", "", s["url"]).split("/")[0])[:40]
            runs += [self.link(s["url"], "[%d] %s" % (n, label), 14), self.run("   ", size=14)]
        self.body.append('<w:p><w:pPr><w:spacing w:before="160" w:after="0"/><w:pBdr><w:top w:val="single" w:sz="4" '
                         'w:space="4" w:color="E7E4DC"/></w:pBdr></w:pPr>%s</w:p>' % "".join(runs))

    # ---- runs
    def run(self, t, bold=False, size=None, color=None, italic=False, sup=False):
        if t in (None, ""):
            return ""
        pr = ("<w:b/>" if bold else "") + ("<w:i/>" if italic else "") + \
             ('<w:vertAlign w:val="superscript"/>' if sup else "") + \
             ('<w:sz w:val="%d"/>' % size if size else "") + ('<w:color w:val="%s"/>' % color if color else "")
        return '<w:r><w:rPr>%s</w:rPr><w:t xml:space="preserve">%s</w:t></w:r>' % (pr, _x(t))

    def link(self, url, t, size=None):
        rid = "rId%d" % (len(self.rels) + 10)
        self.rels.append('<Relationship Id="%s" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                         'hyperlink" Target="%s" TargetMode="External"/>' % (rid, html.escape(url, quote=True)))
        sz = '<w:sz w:val="%d"/>' % size if size else ""
        return ('<w:hyperlink r:id="%s"><w:r><w:rPr><w:color w:val="%s"/><w:u w:val="single"/>%s</w:rPr>'
                '<w:t xml:space="preserve">%s</w:t></w:r></w:hyperlink>' % (rid, ACCENT, sz, _x(t)))

    def fact(self, f, money=False, size=19, note=True):
        """Runs for a fact: value, citation numbers, status tag, and the note (or where to find it)."""
        if f is None:
            return self.run("—", size=size, color=MUTED)
        if not is_fact(f):
            return self.run(text(f, money), size=size)
        if f.get("status") == "not_found" or f.get("value") is None:
            r = self.run("Not found", italic=True, size=size, color=MUTED)
            if note and f.get("note"):
                r += self.run(" — " + text(f["note"]), size=size - 2, color=MUTED)
            return r
        nums = self.cite(f)
        r = self.run(text(f["value"], money), size=size)
        if nums:
            r += self.run(" " + ",".join(map(str, nums)), size=size - 4, color=ACCENT, sup=True)
        tag = STATUS.get(f.get("status"))
        if tag:
            r += self.run(" " + tag, size=size - 4, color=GREEN if f["status"] == "verified" else "B3261E" if f["status"] == "conflict" else MUTED)
        alts = [a for a in f.get("alternatives") or [] if isinstance(a, dict) and a.get("value") is not None]
        if alts:
            r += self.run("  Other values: " + "; ".join(text(a["value"], money) for a in alts), size=size - 3, color=MUTED)
        if f.get("status") == "estimate" and f.get("method"):
            r += self.run("  Method: " + text(f["method"]), size=size - 3, color=MUTED)
        elif note and f.get("note"):
            r += self.run("  " + text(f["note"]), size=size - 3, color=MUTED)
        return r

    # ---- blocks
    def para(self, *runs, after=80, keep=False, indent=None):
        ppr = ("<w:keepNext/>" if keep else "") + '<w:spacing w:after="%d"/>' % after + \
              ('<w:ind w:left="%d"/>' % indent if indent else "")
        self.body.append("<w:p><w:pPr>%s</w:pPr>%s</w:p>" % (ppr, "".join(runs)))

    def page_break(self):
        self.body.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')

    def tab_title(self, t):
        self.body.append('<w:p><w:pPr><w:keepNext/><w:spacing w:after="160"/><w:pBdr><w:bottom w:val="single" w:sz="12" '
                         'w:space="4" w:color="%s"/></w:pBdr></w:pPr>%s</w:p>' % (INK, self.run(t, bold=True, size=36)))

    def h(self, t, sub=None):
        if not t:
            return
        self.para(self.run(t.upper(), bold=True, size=21, color=ACCENT), after=60 if sub else 80, keep=True)
        if sub:
            self.para(self.run(sub, size=17, color=MUTED), after=80, keep=True)

    def bullet(self, *runs):
        if not any(runs):
            return
        self.body.append('<w:p><w:pPr><w:spacing w:after="50"/><w:ind w:left="300" w:hanging="200"/></w:pPr>%s%s</w:p>'
                         % (self.run("•  ", color=ACCENT), "".join(runs)))

    def bullets(self, xs, size=19):
        for x in xs or []:
            if x:
                self.bullet(self.run(text(x), size=size))

    def rows(self, pairs, size=19):
        """Label / value table (two columns)."""
        pairs = [(k, v) for k, v in pairs if v is not None]
        if not pairs:
            return
        self.table([[self.run(k, size=size - 2, color=MUTED), v] for k, v in pairs], [2600, 7400])

    def table(self, rows, widths, header=None):
        if not rows:
            return
        grid = "".join('<w:gridCol w:w="%d"/>' % w for w in widths)

        def tr(cells, head=False):
            tcs = ""
            for cell, w in zip(cells, widths):
                shade = '<w:shd w:val="clear" w:color="auto" w:fill="F2F2F2"/>' if head else ""
                tcs += ('<w:tc><w:tcPr><w:tcW w:w="%d" w:type="dxa"/>%s<w:tcMar><w:top w:w="50" w:type="dxa"/>'
                        '<w:bottom w:w="50" w:type="dxa"/></w:tcMar></w:tcPr><w:p><w:pPr><w:spacing w:after="0"/></w:pPr>%s'
                        '</w:p></w:tc>' % (w, shade, cell or ""))
            return '<w:tr><w:trPr><w:cantSplit/>%s</w:trPr>%s</w:tr>' % ("<w:tblHeader/>" if head else "", tcs)
        body = (tr([self.run(h, bold=True, size=16, color=MUTED) for h in header], True) if header else "") + \
            "".join(tr(r) for r in rows)
        self.body.append('<w:tbl><w:tblPr><w:tblW w:w="%d" w:type="dxa"/><w:tblBorders>'
                         '<w:top w:val="single" w:sz="4" w:color="E7E4DC"/><w:bottom w:val="single" w:sz="4" w:color="E7E4DC"/>'
                         '<w:insideH w:val="single" w:sz="4" w:color="E7E4DC"/></w:tblBorders></w:tblPr>'
                         '<w:tblGrid>%s</w:tblGrid>%s</w:tbl>' % (sum(widths), grid, body))
        self.para(after=120)

    # ---- package
    def save(self, path):
        W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" ' \
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
        document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document %s><w:body>%s'
                    '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="850" w:right="900" w:bottom="850" '
                    'w:left="900" w:header="400" w:footer="400" w:gutter="0"/></w:sectPr></w:body></w:document>'
                    % (W, "".join(self.body)))
        styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles %s><w:docDefaults><w:rPrDefault>'
                  '<w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:cs="Arial"/><w:sz w:val="19"/>'
                  '<w:color w:val="%s"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="80" '
                  'w:line="264" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults></w:styles>' % (W, INK))
        doc_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships '
                    'xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                    'styles" Target="styles.xml"/>%s</Relationships>' % "".join(self.rels))
        ctypes = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types '
                  'xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                  '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                  '<Default Extension="xml" ContentType="application/xml"/>'
                  '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                  'wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/'
                  'vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>')
        root_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships '
                     'xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" '
                     'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                     'Target="word/document.xml"/></Relationships>')
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", ctypes)
            z.writestr("_rels/.rels", root_rels)
            z.writestr("word/document.xml", document)
            z.writestr("word/styles.xml", styles)
            z.writestr("word/_rels/document.xml.rels", doc_rels)



# ---------------------------------------------------------------- market report
LINE, BAND = "E7E4DC", "F2F2F2"


def _shaded_table(D, rows, widths, fill, border=None):
    """Rows of cell-run strings in a shaded table (used for the black title block and the grey At a glance band)."""
    grid = "".join('<w:gridCol w:w="%d"/>' % w for w in widths)
    b = border or fill
    trs = ""
    for cells in rows:
        tcs = ""
        for i, (cell, w) in enumerate(zip(cells, widths)):
            left = ('<w:left w:val="single" w:sz="4" w:color="DCDCDC"/>' if (border and i) else '<w:left w:val="nil"/>')
            tcs += ('<w:tc><w:tcPr><w:tcW w:w="%d" w:type="dxa"/><w:tcBorders>%s</w:tcBorders>'
                    '<w:shd w:val="clear" w:color="auto" w:fill="%s"/><w:tcMar><w:top w:w="140" w:type="dxa"/>'
                    '<w:left w:w="200" w:type="dxa"/><w:bottom w:w="140" w:type="dxa"/><w:right w:w="160" w:type="dxa"/></w:tcMar>'
                    '</w:tcPr>%s</w:tc>' % (w, left, fill, cell or "<w:p/>"))
        trs += '<w:tr><w:trPr><w:cantSplit/></w:trPr>%s</w:tr>' % tcs
    D.body.append('<w:tbl><w:tblPr><w:tblW w:w="%d" w:type="dxa"/><w:tblBorders><w:top w:val="nil"/><w:bottom w:val="nil"/>'
                  '<w:insideH w:val="nil"/><w:insideV w:val="nil"/></w:tblBorders><w:tblLayout w:type="fixed"/></w:tblPr>'
                  '<w:tblGrid>%s</w:tblGrid>%s</w:tbl>' % (sum(widths), grid, trs))
    D.para(after=120)


def build_market(M, out):
    D = Doc()
    r = D.run
    SZ = 18
    m = M.get("meta", {})
    sz, gr, inv, an = M.get("size", {}), M.get("growth", {}), M.get("investment", {}), M.get("analysis") or {}
    FE, P = M.get("features") or {}, M.get("players") or []
    NEWS = (M.get("news") or {}).get("items") or []

    def src(s):  # one bare source dict → citation runs
        return D.cite_list([s]) if isinstance(s, dict) and s.get("url") else ""

    def fx(f, money=False):
        return D.fact(f, money=money, size=SZ, note=False)

    def section(t):
        D.tab_sources()
        D.para(after=160)
        D.tab_title(t)

    def p(t, size=SZ, color=None):
        return '<w:p><w:pPr><w:spacing w:after="20"/></w:pPr>%s</w:p>' % r(t, size=size, color=color)

    # ---- black title block
    scope = " · ".join(x for x in (m.get("geography"), m.get("time_frame")) if x)
    title = ('<w:p><w:pPr><w:spacing w:after="40"/></w:pPr>%s%s</w:p>' % (r("MARKET RESEARCH      ", bold=True, size=14, color="A8A49C"),
                                                                     r("Researched %s · facts only, no ratings or advice" % m.get("date", ""), size=14, color="A8A49C"))
             + '<w:p><w:pPr><w:spacing w:after="40"/></w:pPr>%s</w:p>' % r(m.get("market", ""), bold=True, size=40, color="FFFFFF")
             + '<w:p><w:pPr><w:spacing w:after="40"/></w:pPr>%s</w:p>' % r(scope, size=20, color="DDDDDD")
             + '<w:p><w:pPr><w:spacing w:after="0"/></w:pPr>%s%s</w:p>' % (
                 "",
                 r("● verified  ◐ one source  ○ our estimate  ◆ sources disagree", size=15, color="E2C16F")))
    _shaded_table(D, [[title]], [10100], "111110")

    # ---- overview
    D.tab_title("Overview")
    if an.get("intro_60s"):
        D.para(r("THIS MARKET IN 60 SECONDS", bold=True, size=15, color=MUTED), after=60, keep=True)
        for x in an["intro_60s"]:
            if isinstance(x, dict):
                D.para(r(text(x.get("label")).upper(), bold=True, size=15, color=ACCENT), after=20, keep=True)
                for q in x.get("points") or ([x["text"]] if x.get("text") else []):
                    D.bullet(r(text(q), size=SZ))
            else:
                D.bullet(r(text(x), size=SZ))
        D.para(after=100)
    D.para(r("AT A GLANCE", bold=True, size=15, color=MUTED), after=60, keep=True)
    big = [c for c in FE.get("companies") or [] if c.get("size_class") == "big"]
    small = [c for c in FE.get("companies") or [] if c.get("size_class") != "big"]
    keyc = [x for x in P if x.get("tier") in ("leader", "challenger")]

    def tile(label, val_runs, note_txt=""):
        return (p(label, 15, MUTED) + '<w:p><w:pPr><w:spacing w:after="20"/></w:pPr>%s</w:p>' % val_runs
                + (p(note_txt[:90], 14, MUTED) if note_txt else ""))

    def tv(f, money=False):
        if not is_fact(f) or f.get("status") == "not_found" or f.get("value") is None:
            return r("Not found", size=26, color=MUTED)
        nums = D.cite(f)
        tag = STATUS.get(f.get("status"))
        return (r(text(f["value"], money), bold=True, size=28) + (r(" " + ",".join(map(str, nums)), size=14, color=ACCENT, sup=True) if nums else "")
                + (r(" " + tag, size=14, color=RED if f["status"] == "conflict" else ACCENT if f["status"] == "verified" else MUTED) if tag else ""))
    row1 = [tile("Market size (TAM)", tv(sz.get("tam"), True), sz.get("tam_basis", "")),
            tile("Forecast growth", tv(gr.get("forecast_cagr"))),
            tile("Past growth", tv(gr.get("historic_cagr"))),
            tile("Serviceable market (SAM)", tv(sz.get("sam"), True), sz.get("sam_basis", ""))]
    row2 = [tile("Big companies", r(str(len(big)), bold=True, size=28), "established vendors and suites"),
            tile("Small companies", r(str(len(small)), bold=True, size=28), "specialists and new entrants"),
            tile("Key competitors", r(str(len(keyc)), bold=True, size=28), ", ".join(x["name"].split(" (")[0] for x in keyc[:4])),
            tile("Acquisitions", r(str(len(inv.get("acquisitions") or [])), bold=True, size=28), "last 24 months")]
    _shaded_table(D, [row1, row2], [2525] * 4, BAND, border=True)
    if an.get("key_findings"):
        D.h("Key findings")
        D.bullets(an["key_findings"], size=SZ)
    for a in an.get("answers") or []:
        D.h(a.get("question", ""))
        D.bullets(a.get("answer"), size=SZ)

    # ---- market map
    if an.get("market_map"):
        section("Market map")
        for g in an["market_map"]:
            D.h("%s (%d)" % (text(g.get("category")), len(g.get("vendors") or [])))
            D.para(r(text(g.get("what")), size=SZ - 1, color=MUTED), after=40)
            D.para(r(" · ".join(text(v) for v in g.get("vendors") or []), bold=True, size=SZ), after=140)

    # ---- players
    section("Players")
    tierl = {"leader": "Leader", "challenger": "Challenger", "niche": "Niche", "new_entrant": "New entrant"}
    if keyc:
        D.h("Key competitors")
        for x in keyc:
            D.bullet(r(x["name"], bold=True, size=SZ), r("  " + tierl[x["tier"]].upper(), size=13, color=ACCENT if x["tier"] == "leader" else MUTED),
                     r(" — " + text(x.get("focus")), size=SZ))

    def ctab(rows, label):
        if not rows:
            return
        D.h("%s (%d)" % (label, len(rows)))
        D.table([[r(c["name"], bold=True, size=SZ - 1), r(text(c.get("what")), size=SZ - 2) + src(c.get("source")),
                  r("" if str(c.get("owner") or "").lower().startswith(("not stated", "unknown", "not shown")) else text(c.get("owner")), size=SZ - 2), r(text(c.get("entry_price")).replace("unknown", "").strip() or "Not public", size=SZ - 2)]
                 for c in rows], [2100, 3900, 2000, 2100], header=["Company", "What it offers", "Owner", "Entry price"])
    ctab(big, "Big companies")
    ctab(small, "Small companies and new entrants")

    # ---- features
    caps = FE.get("capabilities") or []
    if caps and FE.get("companies"):
        section("Product features")
        D.para(r("● yes   ◐ partial   ○ no   ? not shown on the vendor's pages", size=15, color=MUTED), after=80)
        sym = {"yes": "●", "partial": "◐", "no": "○"}
        w0, w1 = 1900, 700
        wc = (10100 - w0 - w1) // len(caps)
        rows = []
        for grp, lst in (("BIG COMPANIES", big), ("SMALL COMPANIES", small)):
            if lst:
                rows.append([r(grp, bold=True, size=13)] + [""] * (len(caps) + 1))
            for c in lst:
                sc = c.get("scores") or {}
                from market import coverage
                rows.append([r(c["name"].split(" (")[0], bold=True, size=15), r(coverage(c.get("engines")), size=14, color=MUTED)]
                            + [r(sym.get(str(sc.get(k["key"], "")).lower(), "?"), size=17, color=ACCENT if str(sc.get(k["key"], "")).lower() in ("yes", "partial") else MUTED) for k in caps])
        D.table(rows, [w0, w1] + [wc] * len(caps), header=["Company", "Coverage"] + [k.get("label", "") for k in caps])
        D.h("What the features mean")
        D.rows([(k.get("label", ""), r(text(k.get("what")), size=SZ - 1)) for k in caps], size=SZ)

    # ---- where it's going
    section("Where it's going")
    D.h("Growth")
    D.rows([("Forecast growth", fx(gr.get("forecast_cagr"))), ("Past 3–5 years", fx(gr.get("historic_cagr")))], size=SZ)
    pts = [(h.get("year"), h.get("size_usd"), "reported") for h in gr.get("history") or []] + \
          [(h.get("year"), h.get("size_usd"), "forecast") for h in gr.get("forecast") or []]
    if pts:
        D.table([[r(str(y), size=SZ), r(usd(v), bold=True, size=SZ), r(k, size=SZ - 2, color=MUTED)] for y, v, k in sorted(pts, key=lambda x: str(x[0]))],
                [2000, 3000, 5100], header=["Year", "Market size", ""])
    if FE.get("trends"):
        D.h("Where the products are heading")
        for t in FE["trends"]:
            D.bullet(r((t.get("date") or "") + "  ", size=15, color=MUTED), r(text(t.get("text")), size=SZ), src(t.get("source")))
    if M.get("drivers"):
        D.h("What is pushing growth")
        for x in M["drivers"]:
            D.bullet(r(text(x.get("title")) + ": ", bold=True, size=SZ), r(text(x.get("detail")), size=SZ), D.cite_list((x.get("fact") or {}).get("sources")))
    acq = inv.get("acquisitions") or []
    if acq:
        D.h("Consolidation: big companies buying specialists")
        D.table([[r(str(a.get("date", ""))[:7], size=SZ), r(text(a.get("acquirer")), size=SZ), r(text(a.get("target")), size=SZ),
                  (r(usd(a["value_usd"]), size=SZ) if a.get("value_usd") else r("Not disclosed", size=SZ, color=MUTED)) + D.cite_list((a.get("fact") or {}).get("sources"))]
                 for a in acq], [1600, 2800, 2800, 2900], header=["Date", "Buyer", "Bought", "Value"])

    # ---- news
    if NEWS:
        section("Recent news")
        for n in sorted(NEWS, key=lambda x: str(x.get("date", "")), reverse=True):
            D.para(r((n.get("date") or "") + "   ", size=15, color=MUTED), r(text(n.get("headline")), bold=True, size=SZ),
                   r("   " + text(n.get("category", "")).upper(), size=13, color=MUTED), after=10, keep=True)
            D.para(r(text(n.get("what")), size=SZ - 1, color=MUTED), src(n.get("source")), after=90, indent=0)

    # ---- pricing
    pr = M.get("pricing") or {}
    if pr:
        section("Pricing")
        if pr.get("ranges"):
            D.table([[r(text(x.get("segment")), size=SZ), r("%s–%s" % (usd(x.get("low_usd")), usd(x.get("high_usd"))), bold=True, size=SZ) + D.cite_list((x.get("fact") or {}).get("sources")),
                      r(text(x.get("unit")), size=SZ - 2, color=MUTED), r(", ".join(x.get("examples") or []), size=SZ - 2, color=MUTED)] for x in pr["ranges"]],
                    [2000, 2300, 1600, 4200], header=["Segment", "Range", "Unit", "Examples"])
        if pr.get("models"):
            D.h("Pricing models")
            for x in pr["models"]:
                D.bullet(r(text(x.get("model")) + ": ", bold=True, size=SZ), r(text(x.get("how_it_works")), size=SZ), D.cite_list((x.get("fact") or {}).get("sources")))
        if pr.get("signals"):
            D.h("Recent pricing changes")
            for x in pr["signals"]:
                D.bullet(r(text(x.get("what")), size=SZ), D.cite_list((x.get("fact") or {}).get("sources")))

    # ---- size
    section("Market size")
    D.rows([("TAM: total market", fx(sz.get("tam"), True)), ("SAM: serviceable market", fx(sz.get("sam"), True)),
            ("SOM: reachable market", fx(sz.get("som"), True))], size=SZ)
    c = M.get("size_check") or {}
    chk = []
    if c.get("analyst_count", 0) >= 2:
        chk.append("%d analyst figures range from %s to %s (median %s)." % (c["analyst_count"], usd(c["analyst_low"]), usd(c["analyst_high"]), usd(c["analyst_median"])))
    chk += an.get("size_check") or []
    if chk:
        D.h("Cross-check")
        D.bullets(chk, size=SZ)
    ests = [e for e in sz.get("analyst_estimates") or [] if e.get("size_usd")]
    if ests:
        D.h("Analyst figures")
        D.table([[r(text(e.get("publisher")), size=SZ - 1) + src({"url": e.get("url"), "publisher": e.get("publisher")}),
                  r("%s (%s)" % (usd(e.get("size_usd")), e.get("year", "")), size=SZ - 1),
                  r("%s (%s)" % (usd(e.get("forecast_usd")), e.get("forecast_year", "")) if e.get("forecast_usd") else "–", size=SZ - 1),
                  r(("%s%%" % e["cagr_pct"]) if e.get("cagr_pct") not in (None, "") else "–", size=SZ - 1),
                  r(text(e.get("geography")), size=SZ - 2, color=MUTED)] for e in ests],
                [2600, 1900, 1900, 1000, 2700], header=["Publisher", "Base", "Forecast", "CAGR", "Geography"])
    df = M.get("definition") or {}
    if df:
        D.h("Definition")
        D.rows([(k, r(v, size=SZ - 1)) for k, v in (("In scope", "; ".join(df.get("in_scope") or [])), ("Out of scope", "; ".join(df.get("out_of_scope") or [])),
                                                        ("Also called", ", ".join(df.get("category_names") or []))) if v], size=SZ)

    # ---- customers
    seg, by = M.get("segments") or {}, M.get("buyers") or {}
    section("Customers")
    for k, lab in (("by_customer_size", "By customer size"), ("by_industry", "By industry"), ("by_region", "By region"), ("by_use_case", "By use case")):
        b = seg.get(k) or {}
        items = b.get("items") if isinstance(b, dict) else b
        if items:
            D.h(lab)
            D.table([[r(text(x.get("name")) + (" · fastest growing" if x.get("fastest_growing") else ""), size=SZ - 1),
                      fx(x.get("share_pct"))] for x in items], [5000, 5100])
    if by.get("job_titles"):
        D.h("Who buys")
        role = {"economic_buyer": "Holds the budget", "decision_maker": "Decides", "influencer": "Influences", "user": "Uses"}
        D.table([[r(text(j.get("title")), size=SZ - 1) + D.cite_list((j.get("fact") or {}).get("sources")), r(role.get(j.get("role"), text(j.get("role"))), size=SZ - 1),
                  r(text(j.get("segment")), size=SZ - 2, color=MUTED)] for j in by["job_titles"]], [4000, 2500, 3600], header=["Job title", "Role", "Where"])
    D.rows([("Budget owner", fx(by.get("budget_owner"))), ("Sales cycle", fx(by.get("sales_cycle"))), ("Typical deal size", fx(by.get("deal_size")))], size=SZ)
    if by.get("pain_points"):
        D.h("Main pain points")
        for x in by["pain_points"]:
            D.bullet(r(text(x.get("pain")), bold=True, size=SZ), D.cite_list((x.get("fact") or {}).get("sources")))

    # ---- barriers
    if M.get("barriers") or M.get("regulation"):
        section("Barriers and regulation")
        for x in M.get("barriers") or []:
            D.bullet(r(text(x.get("title")) + ": ", bold=True, size=SZ), r(text(x.get("detail")), size=SZ), D.cite_list((x.get("fact") or {}).get("sources")))
        if M.get("regulation"):
            D.h("Regulation")
            for x in M["regulation"]:
                D.bullet(r(text(x.get("rule")) + " ", bold=True, size=SZ), r("(%s): " % text(x.get("in_force")), size=SZ - 2, color=MUTED),
                         r(text(x.get("effect")), size=SZ), D.cite_list((x.get("fact") or {}).get("sources")))

    # ---- gaps
    if M.get("gaps") or an.get("open_questions"):
        section("Gaps and open questions")
        for g in M.get("gaps") or []:
            D.h(text(g.get("gap")))
            for ev in g.get("evidence") or []:
                if is_fact(ev) and ev.get("status") != "not_found":
                    D.bullet(fx(ev))
        if an.get("open_questions"):
            D.h("Still open")
            D.bullets(an["open_questions"], size=SZ)
    if an.get("glossary"):
        section("Glossary")
        D.rows([(text(g.get("term")), r(text(g.get("meaning")), size=SZ - 1)) for g in an["glossary"]], size=SZ)
    D.tab_sources()
    D.save(out)


if __name__ == "__main__":
    build_market(json.loads(open(sys.argv[1], encoding="utf-8").read()), sys.argv[2])
