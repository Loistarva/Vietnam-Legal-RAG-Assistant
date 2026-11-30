"""Normalize staging TXT files in place (idempotent). Run after build_corpus_v3.py and write_anle.py.

Fixes: invisible chars, NBSP, Cyrillic/Greek homoglyphs inside Latin words, pipe-only lines,
attachment placeholders, merged syllables (split only when both halves are frequent corpus syllables),
'Số: <so_ky_hieu>' header when the number is absent (parser.extract_document_number needs it),
excluded docs (wrong language). Writes normalization_log.csv.
Run: python -X utf8 scripts/normalize_txt.py
"""
import csv
import re
import unicodedata
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCLUDE = {}  # 8lcthdnn8 (English translation) is now dropped at selection: build_corpus_v3.SCOPE_DROPS
HOMO = str.maketrans("АВСЕНКМОРТХаеорсухіјЅѕΑΒΕΖΗΙΚΜΝΟΡΤΥΧον", "ABCEHKMOPTXaeopcyxijSsABEZHIKMNOPTYXov")
ETH = str.maketrans("Ðð", "Đđ")
V = "aàáảãạăằắẳẵặâầấẩẫậeèéẻẽẹêềếểễệiìíỉĩịoòóỏõọôồốổỗộơờớởỡợuùúủũụưừứửữựyỳýỷỹỵ"
TONE = set("àáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ")
TOK = re.compile(r"[^\W\d_]+")
SYL = re.compile(rf"^[^{V}\W\d_]*[{V}]+[^{V}\W\d_]*$", re.IGNORECASE)  # one vowel cluster = one syllable


def norm_num(s):
    s = unicodedata.normalize("NFC", s or "").lower().translate(str.maketrans("đðсро", "ddcpo"))
    return re.sub(r"[^0-9a-z]", "", s)


def is_merged(w):
    return len(w) >= 5 and not w.isupper() and not SYL.match(w) and any(c in TONE for c in w.lower())


with (ROOT / "manifest.csv").open(encoding="utf-8-sig") as fh:
    man = [x for x in csv.DictReader(fh) if x["txt_path"]]
with (ROOT / "precedents_manifest.csv").open(encoding="utf-8-sig") as fh:
    prec = list(csv.DictReader(fh))
local = []
if (ROOT / "local_manifest.csv").exists():
    with (ROOT / "local_manifest.csv").open(encoding="utf-8-sig") as fh:
        local = [x for x in csv.DictReader(fh) if x["txt_path"]]
docs = [(x["doc_key"], Path(x["txt_path"]), x.get("so_ky_hieu", "")) for x in man + prec + local]

# syllable frequency over the whole corpus (lowercased, single-syllable tokens only)
freq = Counter()
texts = {}
for k, p, _ in docs:
    t = p.read_text(encoding="utf-8")
    texts[k] = t
    for w in TOK.findall(t):
        if SYL.match(w):
            freq[w.lower()] += 1


def split_merged(w):
    best = None
    for i in range(1, len(w)):
        a, b = w[:i], w[i:]
        if SYL.match(a) and SYL.match(b) and freq[a.lower()] >= 30 and freq[b.lower()] >= 30:
            score = min(freq[a.lower()], freq[b.lower()])
            if best is None or score > best[0]:
                best = (score, a + " " + b)
    return best[1] if best else None


LETTER_SPACED = re.compile(rf"\b[{V}đ]\s[a-z]{{1,2}}\b", re.IGNORECASE)
RUN = re.compile(r"(?:(?<=\s)|^)((?:[^\W\d_]{1,2}\s+){2,}[^\W\d_]{1,2})(?=[\s|,.;:)]|$)", re.MULTILINE)


def resegment(chunk):
    """Re-join a run of 1-2 letter fragments into frequent syllables (DP over log-frequency)."""
    import math
    parts = chunk.split()
    s = "".join(parts)
    n = len(s)
    best = [(-1e18, -1)] * (n + 1)
    best[0] = (0.0, -1)
    for i in range(1, n + 1):
        for j in range(max(0, i - 7), i):
            w = s[j:i]
            f = freq.get(w.lower(), 0)
            ok = f >= 20 and SYL.match(w)
            if (ok or len(w) == 1) and best[j][0] > -1e17:  # single letters (name initials) kept with a penalty
                sc = best[j][0] + (math.log(f) - 8.0 if ok else -15.0)
                if sc > best[i][0]:
                    best[i] = (sc, j)
    if best[n][0] <= -1e17:
        return chunk
    out, i = [], n
    while i > 0:
        j = best[i][1]
        out.append(s[j:i])
        i = j
    return " ".join(reversed(out))


log = []
for k, p, num in docs:
    t0 = texts[k]
    if k in EXCLUDE:
        log.append((k, "excluded", EXCLUDE[k]))
        continue
    t = unicodedata.normalize("NFC", t0).translate(ETH)
    t = re.sub("[\u200b-‍⁠­﻿]", "", t).replace(" ", " ")
    t = re.sub(r"[A-Za-zĐđ0-9/\-]*[Ͱ-ϿЀ-ӿ][A-Za-zĐđ0-9/\-Ͱ-ϿЀ-ӿ]*",
               lambda m: m.group(0).translate(HOMO) if re.search(r"[A-Za-zĐđ0-9]", m.group(0)) else m.group(0), t)
    lines = []
    for ln in t.splitlines():
        if re.fullmatch(r"\s*\|[\s|]*", ln):
            continue
        if "FILE ĐƯỢC ĐÍNH KÈM" in ln.upper():
            log.append((k, "attachment_placeholder_removed", ln.strip()[:80]))
            continue
        lines.append(re.sub(r"[ \t]{2,}", " ", ln).rstrip())
    t = "\n".join(lines)
    # "Điều 3.Nhà nước" (space lost in the source): the parser needs whitespace after "Điều N."
    t, n_sp = re.subn(r"(?m)^([ \t]*Điều \d+[a-z]?\.)(?=[^\W\d_])", r"\1 ", t)
    if n_sp:
        log.append((k, "article_marker_space_added", str(n_sp)))
    if len(LETTER_SPACED.findall(t)) > 15:
        before = t
        t = RUN.sub(lambda m: resegment(m.group(1)), t)
        if t != before:
            log.append((k, "letter_spacing_rejoined", str(len(LETTER_SPACED.findall(before))) + "->" + str(len(LETTER_SPACED.findall(t)))))
    n_split = 0

    def fix(m):
        global_w = m.group(0)
        nonlocal_split = split_merged(global_w) if is_merged(global_w) else None
        return nonlocal_split or global_w

    new = TOK.sub(fix, t)
    n_split = sum(1 for a, b in zip(TOK.findall(t), TOK.findall(new)) if a != b)
    if new != t:
        diff = Counter(TOK.findall(t)) - Counter(TOK.findall(new))
        log.append((k, "merged_syllables_split", ", ".join(list(diff)[:10])))
    t = new
    if (num and num != "Không số" and num.split("/")[0] and norm_num(num) not in norm_num(t[:6000])
            and not re.match(r"Số:\s", t)):
        t = f"Số: {num}\n" + t
        log.append((k, "header_so_added", num))
    if t != t0:
        p.write_text(t + ("\n" if not t.endswith("\n") else ""), encoding="utf-8")

# cumulative log: earlier runs' actions stay recorded (a rerun on already-clean text finds nothing new)
prev = []
if (ROOT / "normalization_log.csv").exists():
    with (ROOT / "normalization_log.csv").open(encoding="utf-8-sig") as fh:
        prev = [tuple(r.values()) for r in csv.DictReader(fh)]
merged = list(dict.fromkeys(prev + log))
with open(ROOT / "normalization_log.csv", "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["doc_key", "action", "detail"])
    w.writerows(merged)
print("docs", len(docs), "actions", Counter(a for _, a, _ in log))
