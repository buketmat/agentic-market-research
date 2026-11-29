#!/usr/bin/env python3
"""Write the deep-research report as an editable Word file (.docx), standard library only.

Same tabs as the web report, each starting on a new page:
Overview · Founders · Funding · Market · Product · Clients & Partners · Competition · Industry · Investor Lens · Socials · Sources

Usage: python3 export_docx.py <run folder>/dossier.json <out.docx>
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
                         'w:space="4" w:color="D9E0DD"/></w:pBdr></w:pPr>%s</w:p>' % "".join(runs))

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
                shade = '<w:shd w:val="clear" w:color="auto" w:fill="EEF2F1"/>' if head else ""
                tcs += ('<w:tc><w:tcPr><w:tcW w:w="%d" w:type="dxa"/>%s<w:tcMar><w:top w:w="50" w:type="dxa"/>'
                        '<w:bottom w:w="50" w:type="dxa"/></w:tcMar></w:tcPr><w:p><w:pPr><w:spacing w:after="0"/></w:pPr>%s'
                        '</w:p></w:tc>' % (w, shade, cell or ""))
            return '<w:tr><w:trPr><w:cantSplit/>%s</w:trPr>%s</w:tr>' % ("<w:tblHeader/>" if head else "", tcs)
        body = (tr([self.run(h, bold=True, size=16, color=MUTED) for h in header], True) if header else "") + \
            "".join(tr(r) for r in rows)
        self.body.append('<w:tbl><w:tblPr><w:tblW w:w="%d" w:type="dxa"/><w:tblBorders>'
                         '<w:top w:val="single" w:sz="4" w:color="D9E0DD"/><w:bottom w:val="single" w:sz="4" w:color="D9E0DD"/>'
                         '<w:insideH w:val="single" w:sz="4" w:color="D9E0DD"/></w:tblBorders></w:tblPr>'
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


def build(d, out):
    """One page per tab, the same key content as the PDF; each tab ends with its numbered, clickable sources."""
    C, M, A, META = d.get("company", {}), d.get("market", {}), d.get("analysis", {}), d.get("meta", {})
    COMPS, CP, SOC = d.get("competitors", []), d.get("competition") or {}, d.get("social") or {}
    TR, CT, VK = C.get("traction") or {}, C.get("cap_table") or {}, C.get("valuation_check") or {}
    S, AV, L = A.get("summary") or {}, A.get("audience_view") or {}, A.get("lens") or {}
    aud = META.get("audience") or "vc"
    D = Doc()
    r, fx = D.run, D.fact
    SZ = 18
    started = [False]

    def tab(t):
        if started[0]:
            D.tab_sources()
            D.page_break()
        started[0] = True
        D.para(r("%s · Company deep research · %s" % (name, META.get("research_date", "")), size=13, color=MUTED), after=40)
        D.tab_title(t)

    def lst(xs, n, size=SZ):
        for x in (xs or [])[:n]:
            if x:
                D.bullet(r(text(x), size=size))

    def cut(s, n):
        s = text(s)
        return s if len(s) <= n else s[:n - 1].rsplit(" ", 1)[0] + "…"

    def tiles(items):
        cells = []
        for k, f, money in items:
            v = cut(re.sub(r"\s*\(.*$", "", text(f.get("value") if is_fact(f) else f, money)) if f is not None and
                    not (is_fact(f) and f.get("status") == "not_found") else "—", 28)
            cells.append(r(k, size=14, color=MUTED) + '<w:r><w:br/></w:r>' + r(v, bold=True, size=19) +
                         (D.cite_list(f.get("sources")) if is_fact(f) else ""))
        D.table([cells], [10000 // len(cells)] * len(cells))

    name = C.get("name") or META.get("subject") or "Company"

    # ---- Overview (with a short title block)
    tab("Overview")
    D.para(r(name, bold=True, size=30), r("   " + text((C.get("one_liner") or {}).get("value") if is_fact(C.get("one_liner")) else C.get("one_liner")), size=18, color=MUTED), after=40)
    links = []
    if C.get("website"):
        links.append(D.link(C["website"], re.sub(r"^https?://", "", C["website"]).rstrip("/"), 16))
    if C.get("linkedin_url"):
        links += [r("  ·  ", size=16, color=MUTED), D.link(C["linkedin_url"], "LinkedIn", 16)]
    D.para(*links, after=40)
    D.para(r("● verified   ◐ one source   ○ estimate   ◆ sources disagree", size=14, color=MUTED), after=100)
    D.h("Key findings")
    lst(AV.get("key_findings") or S.get("key_findings"), 4)
    tiles([("Total raised", C.get("total_funding_usd"), True), ("Revenue", TR.get("revenue"), False), ("Headcount", C.get("headcount"), False),
           ("Market size", M.get("tam"), True), ("Growth", M.get("growth_rate"), False)])
    for key, title in (("what_it_does", "What it does"), ("traction", "Traction")):
        if S.get(key):
            D.h(title)
            lst(S[key], 3)
    if C.get("recent_news"):
        D.h("Recent news")
        for n in sorted(C["recent_news"], key=lambda n: str(n.get("date")), reverse=True)[:4]:
            D.bullet(r((n.get("date") or "") + "  ", size=15, color=MUTED),
                     D.link(n["url"], n.get("headline", ""), SZ) if n.get("url") else r(n.get("headline", ""), size=SZ))

    # ---- Founders
    tab("Founders")
    D.h("Identity")
    D.rows([("Founded", fx(C.get("founded_year"), size=SZ)), ("Headquarters", fx(C.get("hq"), size=SZ)),
            ("Legal entity", fx(C.get("legal_entity"), size=SZ)), ("Status", fx(C.get("status"), size=SZ)), ("Headcount", fx(C.get("headcount"), size=SZ))], size=SZ)
    people = (list(C.get("founders") or []) + list(C.get("key_people") or []))[:6]
    if people:
        D.h("Team")
        D.table([[r(p.get("name", ""), bold=True, size=16) + D.cite_list((p.get("fact") or {}).get("sources")), r(cut(p.get("role", ""), 40), size=16),
                  r(cut(p.get("background") or "Not found", 120), size=15, color=MUTED)] for p in people],
                [2300, 2200, 5500], ["Name", "Role", "Background"])
    # ---- Funding
    tab("Funding")
    D.h("Funding rounds")
    D.rows([("Total raised", fx(C.get("total_funding_usd"), True, SZ)), ("Last round", fx(C.get("last_round"), size=SZ))], size=SZ)
    rounds = sorted(C.get("funding_rounds") or [], key=lambda x: str((x.get("date") or {}).get("value") if isinstance(x.get("date"), dict) else x.get("date")))
    if rounds:
        D.table([[fx(x.get("date"), size=15, note=False), r(x.get("round", ""), size=15), fx(x.get("amount_usd"), True, 15, False),
                  fx(x.get("lead_investors"), size=15, note=False), fx(x.get("valuation_usd"), True, 15, False)] for x in rounds],
                [1500, 1500, 1800, 2600, 2600], ["Date", "Round", "Amount", "Lead", "Valuation"])
    IQ = (CT.get("investor_quality") or [])[:5]
    if IQ:
        D.h("Investors")
        tier = {"top_tier": "Top-tier fund", "notable_angel": "Notable angel"}
        D.table([[r(i.get("name", ""), bold=True, size=15) + D.cite_list((i.get("fact") or {}).get("sources")),
                  r(tier.get(i.get("tier"), "Other"), size=15, color=GREEN if i.get("tier") == "top_tier" else MUTED),
                  r(cut(i.get("signal", ""), 90), size=15)] for i in IQ], [2200, 1700, 6100])
    D.h("Cap table and valuation")
    D.rows([("Founders own", fx(CT.get("founder_ownership"), size=16)), ("Terms", fx(CT.get("terms"), size=16)),
            ("Latest valuation", fx(VK.get("latest_valuation_usd"), True, 16)), ("Implied multiple", fx(VK.get("implied_multiple"), size=16))], size=16)

    # ---- Market
    tab("Market")
    tiles([("TAM", M.get("tam"), True), ("SAM", M.get("sam"), True), ("SOM", M.get("som"), True), ("Growth", M.get("growth_rate"), False)])
    if M.get("third_party_estimates"):
        D.h("Published estimates")
        D.table([[D.link(e["url"], e.get("publisher", ""), 15) if e.get("url") else r(e.get("publisher", ""), size=15),
                  r("%s %s" % (e.get("year", ""), usd(e["size_usd"]) if e.get("size_usd") else ""), size=15),
                  r("%s %s" % (e.get("forecast_year", ""), usd(e["forecast_usd"]) if e.get("forecast_usd") else ""), size=15),
                  r(("%s%%" % e["cagr_pct"]) if e.get("cagr_pct") else "—", size=15)] for e in M["third_party_estimates"][:5]],
                [3400, 2200, 2200, 2200], ["Publisher", "Size", "Forecast", "CAGR"])
    if M.get("comparable_deals"):
        D.h("Comparable deals")
        D.table([[r(x.get("date", ""), size=15), r(x.get("target", ""), bold=True, size=15) + D.cite_list((x.get("fact") or {}).get("sources")),
                  r(x.get("acquirer_or_investor", ""), size=15), r(usd(x["value_usd"]) if x.get("value_usd") else "—", size=15)]
                 for x in M["comparable_deals"][:6]], [1500, 3000, 3700, 1800], ["Date", "Target", "Acquirer / investor", "Value"])
    D.h("Regulation")
    for f in (M.get("regulation") or [])[:3]:
        D.bullet(fx(f, size=16, note=False))
    if M.get("likely_acquirers"):
        D.h("Likely acquirers")
        lst([a.get("name", "") + ": " + cut(a.get("rationale", ""), 100) for a in M["likely_acquirers"]], 4, 16)

    # ---- Product
    tab("Product")
    D.h("Core proposition")
    D.para(fx(C.get("core_proposition"), size=SZ, note=False), after=80)
    D.h("Business model")
    D.rows([("Target customer", fx(C.get("target_customer"), size=16, note=False)), ("Business model", fx(C.get("business_model"), size=16, note=False)),
            ("Pricing", fx(C.get("pricing"), size=16, note=False)), ("Sales motion", fx(C.get("sales_motion"), size=16, note=False)),
            ("Regulation & IP", fx(C.get("regulation_ip"), size=16, note=False))], size=16)
    if C.get("features"):
        D.h("Features")
        for f in C["features"][:7]:
            D.bullet(r(f.get("name", "") + ": ", bold=True, size=16), r(cut(f.get("description", ""), 90), size=16), D.cite_list((f.get("fact") or {}).get("sources")))
    if C.get("use_cases"):
        D.h("Use cases")
        for f in C["use_cases"][:4]:
            D.bullet(r(f.get("name", "") + ": ", bold=True, size=16), r(cut(f.get("description", ""), 90), size=16))
    ts = C.get("traction_signals") or {}
    D.h("Public signals")
    D.rows([("Reviews", fx(ts.get("reviews"), size=16, note=False)), ("Web traffic", fx(ts.get("web_traffic"), size=16, note=False)),
            ("Open roles", fx(ts.get("open_roles"), size=16, note=False))], size=16)

    # ---- Clients & Partners
    tab("Clients & Partners")
    if C.get("top_clients"):
        D.h("Top clients")
        D.table([[r(c.get("name", ""), bold=True, size=15) + D.cite_list((c.get("fact") or {}).get("sources")), r((c.get("evidence") or "").replace("_", " "), size=15),
                  r(cut(" · ".join(x for x in (c.get("use_case"), c.get("outcome")) if x), 110), size=15)] for c in C["top_clients"][:10]],
                [2300, 1600, 6100], ["Client", "Evidence", "Use case / result"])
    if C.get("partnerships"):
        D.h("Partnerships")
        for x in C["partnerships"][:7]:
            D.bullet(r(x.get("partner", "") + ": ", bold=True, size=16), r(cut(x.get("description", ""), 95), size=16), D.cite_list((x.get("fact") or {}).get("sources")))

    # ---- Competition
    tab("Competition")
    kind = {"direct": "Direct", "indirect": "Indirect", "substitute": "Substitute", "incumbent_adjacent": "Incumbent"}
    if COMPS:
        D.table([[r((c.get("profile") or {}).get("name", ""), bold=True, size=15) + D.cite_list(c.get("why_competitor_sources")),
                  r(kind.get(c.get("kind"), c.get("kind", "")), size=15), r(c.get("threat_level", ""), size=15, color=RED if c.get("threat_level") == "high" else MUTED),
                  fx((c.get("profile") or {}).get("total_funding_usd"), True, 15, False),
                  r(cut(c.get("differentiation_vs_target") or c.get("why_competitor") or "", 95), size=15)] for c in COMPS[:8]],
                [2100, 1300, 900, 1500, 4200], ["Company", "Type", "Threat", "Raised", "How they differ"])
    if CP:
        D.h("Why %s wins" % name)
        for w in (CP.get("why_it_wins") or [])[:4]:
            D.bullet(r(w.get("point", ""), size=16), D.cite_list((w.get("fact") or {}).get("sources")))
        D.h("What if a giant copies it?")
        ov = {"same": "same product", "partial": "partly overlaps", "adjacent": "adjacent", "none_found": "nothing found"}
        for x in (CP.get("copy_risk") or [])[:4]:
            D.bullet(r(x.get("player", "") + " (" + ov.get(x.get("overlap"), x.get("overlap", "")) + "): ", bold=True, size=16),
                     r(cut(x.get("what_they_have"), 90), size=16), D.cite_list((x.get("fact") or {}).get("sources")))
    fm = d.get("feature_matrix") or {}
    if fm.get("capabilities"):
        D.h("Feature comparison")
        comps = fm.get("companies") or []
        sym = {"yes": "Yes", "partial": "Partial", "no": "No"}
        wc = max(800, 7000 // max(1, len(comps)))
        D.table([[r(cut(cap, 40), size=14)] + [r(sym.get(v, "?"), size=14, color=GREEN if v == "yes" else AMBER if v == "partial" else MUTED)
                                                for v in (fm.get("cells") or [[]] * 99)[i]] for i, cap in enumerate(fm["capabilities"][:9])],
                [3000] + [wc] * len(comps), ["Capability"] + [cut(c, 14) for c in comps])
        D.cite({"sources": (fm.get("company_sources") or []) + (fm.get("sources") or [])})

    # ---- Industry
    tab("Industry")
    D.h("What this industry is")
    D.para(r(cut((M.get("industry_definition") or {}).get("value") if is_fact(M.get("industry_definition")) else M.get("industry_definition"), 320), size=SZ),
           D.cite_list((M.get("industry_definition") or {}).get("sources") if isinstance(M.get("industry_definition"), dict) else []), after=80)
    for kind_, title in (("tailwind", "Tailwinds"), ("headwind", "Headwinds"), ("change", "Changes")):
        xs = [x for x in M.get("trends") or [] if x.get("kind") == kind_][:4]
        if xs:
            D.h(title)
            for x in xs:
                D.bullet(r(x.get("title", "") + " — ", bold=True, size=16), r(cut(x.get("so_what", ""), 130), size=16), D.cite_list((x.get("fact") or {}).get("sources")))

    # ---- Investor Lens
    tab(LENS.get(aud, "Investor Lens"))
    if A.get("answers"):
        D.h("Your questions, answered")
        for i, a in enumerate(A["answers"][:6], 1):
            D.para(r("%d. %s" % (i, a.get("question", "")), bold=True, size=SZ), r("  · %s confidence" % (a.get("confidence") or ""), size=14, color=MUTED),
                   D.cite_list(a.get("sources")), after=30, keep=True)
            lst(a.get("answer"), 2)
    tiles([("ARR / MRR", TR.get("revenue"), False), ("Growth", TR.get("revenue_growth"), False), ("Net revenue retention", TR.get("nrr"), False),
           ("Customers", TR.get("customers"), False)])
    LSRC = L.get("sources") or {}
    for key, title in (("traction", "Traction"), ("potential", "Potential"), ("flags", "Flags"), ("industry_dynamics", "Industry dynamics")):
        xs = L.get(key) or (A.get("investment_thesis") if key == "potential" else None)
        if xs:
            D.para(r(title.upper(), bold=True, size=17, color=ACCENT), D.cite_list(LSRC.get(key)), after=40, keep=True)
            lst(xs, 3, 16)
    if A.get("key_risks"):
        D.h("Risks")
        D.table([[r(cut(x.get("risk", ""), 110), size=15) + D.cite_list(x.get("sources")), r(cut(x.get("mitigant", ""), 90), size=15, color=MUTED)]
                 for x in A["key_risks"][:4]], [5600, 4400], ["Risk", "What offsets it"])
    qs = (AV.get("questions") or A.get("diligence_questions") or [])[:6]
    if qs:
        D.h(AV.get("questions_title") or "Possible questions")
        for i, q in enumerate(qs, 1):
            D.para(r("%d.  " % i, bold=True, size=16, color=ACCENT), r(q, size=16), after=30)

    # ---- Socials
    if SOC:
        tab("Socials")
        D.para(r("Unofficial: opinions from public posts and review sites. Not verified.", size=16, color=AMBER), after=80)
        D.h("Overall: %s" % (SOC.get("overall_sentiment") or ""))
        lst(SOC.get("summary"), 4, 17)
        if SOC.get("ratings"):
            D.para(*[x for rt in SOC["ratings"] for x in ((D.link(rt["url"], "%s %s" % (rt.get("site", ""), rt.get("rating", "")), 16) if rt.get("url")
                                                            else r("%s %s" % (rt.get("site", ""), rt.get("rating", "")), size=16)),
                                                           r(" (%s reviews)   " % rt.get("count", ""), size=16, color=MUTED))], after=80)
        D.h("Themes")
        for th in (SOC.get("themes") or [])[:5]:
            ex = next((e for e in th.get("examples") or [] if e.get("url")), None)
            D.bullet(r(th.get("theme", ""), bold=True, size=16), r("  · %s · %s mentions  " % (th.get("sentiment", ""), th.get("mentions", "")), size=14, color=MUTED),
                     r(cut(th.get("what_it_means", ""), 130), size=16), (r("  ", size=14) + D.link(ex["url"], ex.get("source") or "example", 14)) if ex else "")

    # ---- Sources (all, numbered as in the text)
    D.tab_sources()
    D.used = set()
    D.page_break()
    D.para(r("%s · Company deep research · %s" % (name, META.get("research_date", "")), size=13, color=MUTED), after=40)
    D.tab_title("Sources")
    for i, s in enumerate(D.sources, 1):
        D.para(r("%d.  " % i, size=14, color=MUTED), D.link(s["url"], cut(s.get("title") or s.get("publisher") or s["url"], 80), 14),
               r("  %s" % (s.get("publisher") or ""), size=13, color=MUTED), after=10)
    D.para(r("Secondary research from public sources, gathered by AI and link-checked. Evidence only: no verdicts, ratings or advice. "
             "Check anything important at the source.", size=13, color=MUTED), after=0)
    D.save(out)
    return len(D.sources)


if __name__ == "__main__":
    d = json.loads(open(sys.argv[1], encoding="utf-8").read())
    print(build(d, sys.argv[2]))
