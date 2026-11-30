#!/usr/bin/env python3
"""AI-sentence test: flags the sentence patterns and words that make text sound machine-written.

Usage:  python3 ~/.claude/references/ai_sentence_lint.py <file-or-folder> [more ...] [--summary]
Reads .md, .txt and .docx (paragraph text). Skips [ART ...] art briefs, URLs and code.
Exit code 1 when anything is flagged, 0 when clean. Every hit must be rewritten (or, if it is a
genuine quote / proper name / literal use, left and noted).
"""
import os, re, sys, zipfile
from collections import Counter

# ----------------------------------------------------------------------------- sentence patterns
NEG = r"(?:isn['’]t|is not|aren['’]t|are not|wasn['’]t|was not|weren['’]t|doesn['’]t|does not|don['’]t|didn['’]t|not)"
PATTERNS = [
    # "It's not X, it's Y" / "not X but Y" / "not just X"
    ("not-X-but-Y", r"\b(?:it|this|that|they|he|she)['’]?s? (?:is |are |was )?not (?:just |only |simply |merely |really )?[^.;:!?]{1,70}?[,;—–-]\s*(?:it|this|that|they)['’]?(?:s| is| are| was|re)\b"),
    ("not-X-but-Y", r"\bnot (?:just |only |simply |merely |because )[^.;!?]{1,80}?\bbut\b"),
    ("not-X-but-Y", r"\bnot (?:a|an|the) [^.;!?,]{1,40}, but (?:a|an|the)\b"),
    # "It isn't X. It's Y." across a sentence break (the most common AI reveal)
    ("isn't-X.-It's-Y", NEG + r"\b[^.!?]{0,90}[.!?]\s+(?:It|That|This|They|He|She)(?:['’]s| is| was| are|['’]re| comes| means| just)\b"),
    ("less-X-than-Y", r"\b(?:is|was|it['’]s|that['’]s) less (?:a|an|about|of)\b[^.!?]{1,60}\bthan\b"),
    ("feels-like-X.-It's-Y", r"\bfeels? like [^.!?]{1,60}[.!?]\s+(?:It|That|This)(?:['’]s| is)\b"),
    ("isn't-about", r"\b(?:isn['’]t|is not|wasn['’]t) (?:about|really about)\b"),
    ("X-not-Y-tail", r",\s+not (?:a|an|the|just|merely|simply) [a-z][^.;!?,]{0,40}[.!?]"),
    # broader tail: "Global data, not Europe only." / "Draft, not final." / "Scrunch is owned by Sitecore, not independent."
    ("X-not-Y-tail", r",\s+not (?!only\b|yet\b|least\b|always\b|necessarily\b|even\b)[A-Za-z][^.;!?,]{0,40}(?:[.!?;)]|$)"),
    ("not-X-fragment", r"[.!?]\s+Not (?:a|an|the|just|once|even|one) [^.!?]{1,40}\."),
    ("more-than-just", r"\bmore than (?:just|merely|simply)\b|\bnot just (?:a|an|the|about)\b"),
    ("trailing-participle", r",\s(?:highlighting|reflecting|showcasing|underscoring|emphasizing|emphasising|symbolizing|symbolising|cementing|ensuring|capturing|revealing|signaling|signalling|embodying|illustrating|demonstrating|solidifying|marking|creating a|making it|adding to|offering a|providing a|serving as)\b"),
    ("from-X-to-Y-opener", r"(?:^|[.!?]\s+)From [^.,;!?]{2,45} to [^.,;!?]{2,45}[,.]"),
    ("rhetorical-reveal", r"\b(?:The|Her|His|Their) (?:result|catch|answer|twist|secret|trick|best part|kicker|reason|verdict|payoff|upshot|truth|problem|lesson)\?"),
    ("rhetorical-reveal", r"\bHere['’]s the (?:thing|kicker|twist|catch|secret|truth|deal)\b"),
    ("symmetry-yet", r"\b\w+ yet \w+, \w+ yet \w+"),
    ("three-fragment-stack", r"(?:^|[.!?]\s+)(?:No|Not|Never) [^.!?]{1,25}\.\s+(?:No|Not|Never) [^.!?]{1,25}\.\s+(?:No|Not|Never) [^.!?]{1,25}\."),
    ("cliche-opener", r"(?:^|[.!?]\s+)(?:Whether you['’]re|In a world|Picture this|Imagine a|Let['’]s (?:explore|dive|take a look)|Think of it as|At its core|In essence|Simply put|Put simply|Make no mistake|Truth be told|The bottom line)\b"),
    ("significance-claim", r"\b(?:holds? (?:great |deep |special )?(?:cultural )?significance|speaks volumes|speaks to (?:the|a|how|why)|a reminder that|serves as a reminder|says it all|stands as|a way of life|a source of pride|deeply rooted|woven into (?:the )?fabric|part of the fabric|in the fabric of|captures the (?:spirit|essence)|the (?:spirit|essence|soul) of (?:australia|the country|the nation))\b"),
    ("and-thats-the-point", r"\b(?:and )?that['’]s (?:the (?:point|beauty|magic|charm|whole point)|what makes (?:it|them|this))\b"),
    ("serves-as/boasts", r"\b(?:serves? as|serving as|boasts?|boasting)\b"),
    ("offers/features", r"\b(?:the (?:city|town|country|place|book|chapter|area|region|island|beach) (?:offers|features|provides))\b"),
]

# ----------------------------------------------------------------------------- words
WORDS = """robust comprehensive pivotal invaluable profound intricate meticulous holistic transformative multifaceted
cutting-edge groundbreaking thought-provoking noteworthy compelling bustling quaint picturesque sprawling ever-evolving
actionable vibrant captivating remarkable magical delve delves delving leverage foster fosters underscore underscores
spearhead facilitate harness embark embarks illuminate resonate resonates cultivate elevate elevates bolster streamline
revolutionize endeavor strive embrace embraces unfold unfolds unravel synergy paradigm cornerstone catalyst plethora
myriad nexus hallmark tapestry beacon grandeur testament interplay realm strategically seamlessly inherently
fundamentally ostensibly notably undeniably interestingly importantly remarkably essentially utterly truly moreover
furthermore additionally ultimately quietly deeply genuinely incredibly crucial seamless empower empowers empowering
innovative unparalleled unprecedented""".split()
PHRASES = ["it's worth noting", "it is worth noting", "it's important to note", "in today's", "in the realm of",
           "when it comes to", "as we can see", "without further ado", "in conclusion", "at the end of the day",
           "what truly", "it is not simply", "a symphony of", "at the heart of", "offers a glimpse", "a glimpse into",
           "a city of contrasts", "must-visit", "must-try", "hidden gem", "off the beaten path", "feast for the senses",
           "rich history", "rich cultural heritage", "blend of old and new", "nestled in", "steeped in tradition",
           "melting pot", "where old meets new", "seamless blend", "it goes without saying", "needless to say",
           "let that sink in", "read that again", "a testament to", "stands the test of time", "timeless charm",
           "treasure trove", "rich tapestry", "navigate the", "the landscape of", "journey of discovery",
           "unlock the", "dive into", "deep dive", "game-changer", "game changer", "a true", "truly unique",
           "one-of-a-kind", "something for everyone", "has something for", "offers something", "something special", "like no other", "second to none", "the perfect way to"]

SKIP_LINE = re.compile(r"^\s*(?:\[ART|\[/|```|<!--|https?://)|https?://")   # art briefs and cited sources (quoted titles)

def read_paras(path):
    if path.endswith('.docx'):
        with zipfile.ZipFile(path) as z:
            xml = z.read('word/document.xml').decode('utf-8')
        for n, p in enumerate(re.findall(r'<w:p[ >].*?</w:p>', xml, flags=re.S), 1):
            t = ''.join(re.findall(r'<w:t[^>]*>([^<]*)</w:t>', p))
            if t.strip():
                yield n, t
    else:
        for n, line in enumerate(open(path, encoding='utf-8', errors='replace'), 1):
            yield n, line.rstrip('\n')

def lint_text(text):
    hits = []
    t = re.sub(r"https?://\S+", "", text)
    plain = re.sub(r"[*_`]", "", t)
    for name, rx in PATTERNS:
        for m in re.finditer(rx, plain, flags=re.I if name not in ('from-X-to-Y-opener', 'cliche-opener', 'three-fragment-stack', "isn't-X.-It's-Y", 'not-X-fragment') else 0):
            hits.append((name, m.group(0)))
    low = plain.lower()
    for w in WORDS:
        for m in re.finditer(r"(?<![\w-])" + re.escape(w) + r"(?![\w-])", low):
            orig = plain[m.start():m.end()]
            before = plain[:m.start()].rstrip()
            after = plain[m.end():m.end() + 2]
            if orig[0].isupper() and ((before and before[-1] not in '.!?:"“‘(') or after in ("'s", "’s")):
                continue   # a capitalised word mid-sentence is a name (Foster's, Truly Scrumptious)
            hits.append(("ai-word", orig))
    for p in PHRASES:
        if p in low.replace('’', "'"):
            hits.append(("ai-phrase", p))
    if plain.count('—') + plain.count(' – ') > 1:
        hits.append(("em-dash-pileup", f"{plain.count('—') + plain.count(' – ')} dashes in one paragraph"))
    return hits

def files_from(args):
    for a in args:
        if os.path.isdir(a):
            for root, _, fs in os.walk(a):
                for f in sorted(fs):
                    if f.endswith(('.md', '.txt', '.docx')) and not f.startswith(('~$', '.')):
                        yield os.path.join(root, f)
        else:
            yield a

def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    summary = '--summary' in sys.argv
    total = Counter(); n = 0
    for f in files_from(args):
        for ln, text in read_paras(f):
            if SKIP_LINE.match(text) or re.search(r"https?://", text) or not text.strip():
                continue
            for name, frag in lint_text(text):
                n += 1; total[name] += 1
                if not summary:
                    print(f"{f}:{ln}: [{name}] {frag.strip()[:110]}")
    print(f"\nAI-sentence test: {n} hit(s)" + (": " + ", ".join(f"{k} {v}" for k, v in total.most_common()) if n else " — clean"))
    sys.exit(1 if n else 0)

if __name__ == '__main__':
    main()
