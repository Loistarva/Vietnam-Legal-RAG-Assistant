"""Build the local CORPUS3 staging files. Run with python -X utf8."""
import csv
import importlib.util
import itertools
import json
import random
import re
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
INPUT = next(
    (p for p in (ROOT.parent / "corpus_crawl_2026-11-29", ROOT.parents[3] / "corpus_crawl_2026-11-29") if p.exists()),
    ROOT.parent / "corpus_crawl_2026-11-29",
)
VB = INPUT / "hf_th1nhng0/data"
TV = INPUT / "hf_nhn309261"
TXT = ROOT / "txt"
MANIFEST = ["doc_key", "group", "source", "source_id", "source_ref", "so_ky_hieu", "title", "loai", "co_quan", "ngay_ban_hanh", "hieu_luc_tu", "het_hieu_luc", "tinh_trang", "linh_vuc", "chars", "has_table", "content_fallback", "status", "n_dieu", "n_khoan", "missing_articles", "txt_path", "n_markers_rewritten", "coverage", "scope", "scope_note", "keep_articles"]
GROUPS = ["G1_hngd_hotich", "G2_hanh_chinh_tu_phap"]
TRANSLATE = str.maketrans("đðср", "ddcp")
ETH = str.maketrans("Ðð", "Đđ")


def normalized_number(number):
    number = re.sub(r"^Số\s*:?\s*(?=\d)", "", (number or "").strip(), flags=re.IGNORECASE)
    return re.sub(r"\s*([/-])\s*", r"\1", number.translate(ETH))


def normalized_title(title):
    return re.sub(r"\b(số)\s+số\s*:\s*(?=\d)", r"\1 ", title.translate(ETH), flags=re.IGNORECASE)


def number_key(number):
    number = unicodedata.normalize("NFC", number or "").strip().lower()
    if number == "không số":
        return ""
    return re.sub("[^0-9a-z]", "", number.translate(TRANSLATE))


def slug(number):
    ascii_text = unicodedata.normalize("NFKD", number.lower().translate(TRANSLATE))
    ascii_text = ascii_text.encode("ascii", "ignore").decode()
    return re.sub("[^0-9a-z]+", "_", ascii_text).strip("_") or "unnumbered"


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def write_csv(name, fields, rows):
    with (ROOT / name).open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def clean(text):
    lines = unicodedata.normalize("NFC", text or "").splitlines()
    return "\n".join(line for raw in lines if (line := " ".join(raw.split())))


class HTMLText(HTMLParser):
    blocks = frozenset(["p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "br"])

    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = False
        self.has_table = False
        self.cells = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden = True
        if self.hidden:
            return
        if tag == "table":
            self.has_table = True
        if tag == "tr":
            self.cells.append(0)
        if tag in {"td", "th"} and self.cells:
            if self.cells[-1]:
                self.parts.append("\x00")
            self.cells[-1] += 1
        if tag in self.blocks:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = False
        elif not self.hidden and tag in self.blocks | {"title"}:
            self.parts.append("\n")
            if tag == "tr" and self.cells:
                self.cells.pop()

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)

    def result(self):
        text = clean(re.sub(r"\s*\x00\s*", " | ", "".join(self.parts)))
        if text.partition("\n")[0] == "Document Content":
            text = text.partition("\n")[2]
        return text, self.has_table


def filtered(path, columns, predicate):
    batches = ds.dataset(path, format="parquet").to_batches(
        columns=columns, filter=predicate, batch_size=256, use_threads=False,
        batch_readahead=0, fragment_readahead=0)
    for batch in batches:
        yield from batch.to_pylist()


def id_filter(field, ids, dtype):
    return ds.field(field).isin(pa.array(sorted(ids), type=dtype))


def recovery_records(source, ids):
    if source == "vbpl":
        paths, column = [VB / "content.parquet"], "content_html"
        predicate = id_filter("id", ids, pa.string())
    elif source == "tvpl":
        paths, column = sorted((TV / "content").glob("*.parquet")), "content"
        predicate = id_filter("id", set(map(int, ids)), pa.int64())
    else:
        raise ValueError(f"Unknown recovery source: {source}")
    for path in paths:
        for row in filtered(path, ["id", column], predicate):
            raw = row[column] or ""
            if source == "vbpl":
                parser = HTMLText()
                parser.feed(raw)
                parser.close()
                text, table = parser.result()
            else:
                text = clean(raw)
                table = " | " in text
            yield str(row["id"]), raw, text, table


def docx_footnotes(path):
    """Footnote texts ("N text") from word/footnotes.xml; python-docx skips them (content check 30/11)."""
    import zipfile
    from xml.etree import ElementTree as ET
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with zipfile.ZipFile(path) as z:
        if "word/footnotes.xml" not in z.namelist():
            return []
        root = ET.fromstring(z.read("word/footnotes.xml"))
    out = []
    for note in root.findall("w:footnote", ns):
        note_id = note.get(f"{{{ns['w']}}}id")
        if note.get(f"{{{ns['w']}}}type") or not note_id or int(note_id) <= 0:
            continue  # separators
        body = " ".join("".join(t.text or "" for t in p.iter(f"{{{ns['w']}}}t")) for p in note.findall(".//w:p", ns)).strip()
        if body:
            out.append(f"{note_id} {body}")
    return (["Chú thích:"] + out) if out else []


def attachment_text(relative_path):
    path = (INPUT / relative_path).resolve()
    if not path.is_relative_to((INPUT / "attachments").resolve()):
        raise ValueError(f"Unexpected attachment path: {relative_path}")
    if path.suffix.lower() == ".pdf":
        import fitz
        with fitz.open(path) as pdf:
            text = "\n".join(page.get_text() for page in pdf)
    elif path.suffix.lower() == ".docx":
        from docx import Document
        from docx.table import Table
        lines = []
        for block in Document(path).iter_inner_content():
            if isinstance(block, Table):
                lines.extend(" | ".join(c.text for c in row.cells) for row in block.rows)
            else:
                lines.append(block.text)
        lines.extend(docx_footnotes(path))
        text = "\n".join(lines)
    elif path.suffix.lower() == ".txt":  # page text copied from a source web page (UTF-8)
        text = path.read_text(encoding="utf-8-sig")
    elif path.suffix.lower() == ".doc":
        text = subprocess.check_output(["antiword", "-m", "UTF-8.txt", str(path)], encoding="utf-8")
    else:
        raise ValueError(f"Unsupported attachment: {relative_path}")
    return clean(text), " | " in text


def recovery_inputs(local=False):
    overrides = json.loads((ROOT / "recovery_overrides.json").read_text(encoding="utf-8-sig"))
    selected = {k: v for k, v in overrides.items() if k.startswith("dp_") == local}
    records = {}
    for source in ("tvpl", "vbpl"):
        ids = {v["source"].split(":", 1)[1] for v in selected.values() if v["source"].startswith(source + ":")}
        if ids:
            for i, _, text, table in recovery_records(source, ids):
                ref = f"{source}:{i}"
                if len(text) > len(records.get(ref, ("", False))[0]):
                    records[ref] = text, table
    for v in selected.values():
        if v["source"].startswith("file:"):
            records[v["source"]] = attachment_text(v["source"][5:])
    return selected, records


def apply_recovery(key, text, table, overrides, records):
    if key not in overrides:
        return text, table, ""
    override = overrides[key]
    ref = override["source"]
    recovered, has_table = records[ref]
    if not recovered:
        raise ValueError(f"{key}: empty override {ref}")
    if override["mode"] == "append":
        recovered, has_table = text + "\n" + recovered, table or has_table
    elif override["mode"] != "replace":
        raise ValueError(f"{key}: unknown recovery mode")
    return recovered, has_table, "override:" + ref


def vbpl_candidates(manual):
    docs = []
    rows = read_csv(ROOT / "select_vbpl_raw.csv")
    ids = {r["id"] for r in manual}
    meta = {r["id"]: r for r in filtered(VB / "metadata.parquet", None, id_filter("id", ids, pa.string()))}
    for item in manual:
        rows.append(dict(meta[item["id"]], group=item["group"], scope=item["scope"],
                         scope_note=item["note"], keep_articles=item.get("keep_articles", "")))
    for r in rows:
        docs.append(dict(r, source="vbpl", source_id=r["id"],
                         so_ky_hieu=normalized_number(r["so_ky_hieu"]), title=normalized_title(r["title"]),
                         source_ref="hf:th1nhng0#" + r["id"], loai=r["loai_van_ban"],
                         co_quan=r["co_quan_ban_hanh"], tinh_trang=r["tinh_trang_hieu_luc"],
                         hieu_luc_tu=r["ngay_co_hieu_luc"], het_hieu_luc=r["ngay_het_hieu_luc"]))
    ids = {d["source_id"] for d in docs}
    contents = {}
    for r in filtered(VB / "content.parquet", ["id", "content_html"], id_filter("id", ids, pa.string())):
        parser = HTMLText()
        parser.feed(r["content_html"] or "")
        parser.close()
        result = parser.result()
        if len(result[0]) > len(contents.get(r["id"], ("", False))[0]) or r["id"] not in contents:
            contents[r["id"]] = result
    for d in docs:
        d["text"], d["has_table"] = contents.get(d["source_id"], ("", False))
    return docs


def parse_day(value):
    m = re.match(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})", value or "")
    return date(int(m[3]), int(m[2]), int(m[1])) if m else None


TITLE_STOP = frozenset(re.findall(r"\w+", "văn bản hợp nhất số thông tư liên tịch nghị định quyết định nghị quyết "
                                          "quy định về việc của năm ban hành do các một điều"))


def title_hit(title, text):
    """Share of the title's content words found in the first 2,500 characters of text."""
    words = {w for w in re.findall(r"\w+", title.lower()) if len(w) > 2 and not w.isdigit()} - TITLE_STOP
    head = text[:2500].lower()
    return sum(w in head for w in words) / max(1, len(words))


def tvpl_candidates(vb_docs, selection):
    requests = [(int(r["tvpl_id"]), GROUPS[0], False) for r in read_csv(INPUT / "tvpl_profile.csv")]
    for r in read_csv(INPUT / "more_sources_tvpl.csv"):
        if r["bucket"] == "tthc_tw":
            core = re.search("hộ tịch|kết hôn|nuôi con nuôi|khai sinh|khai tử|giám hộ", r["title"], re.IGNORECASE)
            local = bool(re.search("UBND|HĐND|SYT", r["document_number"], re.IGNORECASE))
            requests.append((int(r["id"]), GROUPS[0 if core else 1], local))
    # Hand-picked tvpl records (gap search 30/11: treaties typed "Công ước", titles outside the keyword rules).
    requests.extend((int(r["id"]), r["group"], False) for r in selection.get("tvpl_manual", []))

    requested = {i for i, _, _ in requests}
    short_keys = {number_key(d["so_ky_hieu"]) for d in vb_docs if len(d["text"]) < 500} - {""}
    fallback_ids = defaultdict(list)
    metadata = {}
    columns = ["id", "document_number", "title", "url", "legal_type", "issuing_authority", "issuance_date"]
    for batch in pq.ParquetFile(TV / "metadata/data-00000-of-00001.parquet").iter_batches(columns=columns):
        for r in batch.to_pylist():
            i = r["id"]
            key = number_key(normalized_number(r["document_number"]))
            if key in short_keys:
                fallback_ids[key].append((i, (r["issuance_date"] or "").strip()))
            if r["legal_type"] == "Điều ước quốc tế":
                title = unicodedata.normalize("NFC", r["title"] or "").strip().lower()
                if (re.search("tương trợ tư pháp|nuôi con nuôi|la hay|lahay|quyền trẻ em|hôn nhân", title)
                        and not title.startswith("thông báo")
                        and ("hình sự" not in title or re.search("dân sự|gia đình", title))):
                    core = re.search("nuôi con nuôi|trẻ em|hôn nhân|gia đình", title)
                    requests.append((i, GROUPS[0 if core else 1], False))
                    requested.add(i)
            if i in requested:
                metadata[i] = r

    gap_rows = json.loads((ROOT / "tvpl_gap65.json").read_text(encoding="utf-8-sig"))
    rule = re.fullmatch(r"(\w+) if title matches (.+); else (\w+)", selection["tvpl_group_rule"])
    if not rule:
        raise ValueError("Unrecognized tvpl_group_rule")
    group_yes, pattern, group_no = rule.groups()
    extra_start = len(requests)
    extra_rows = {}
    for index in selection["tvpl_gap_keep_indices_into_tvpl_gap65_json"]:
        r = gap_rows[index]
        i = int(r["id"])
        group = group_yes if re.search(pattern, unicodedata.normalize("NFC", r["title"]), re.IGNORECASE) else group_no
        requests.append((i, group, False))
        extra_rows[i] = r
    missing_meta = extra_rows.keys() - metadata.keys()
    for r in filtered(TV / "metadata/data-00000-of-00001.parquet", columns, id_filter("id", missing_meta, pa.int64())):
        metadata[r["id"]] = r
    needed = {i for i, _, local in requests if not local}
    needed.update(i for ids in fallback_ids.values() for i, _ in ids)
    contents = {}
    predicate = id_filter("id", needed, pa.int64())
    for path in sorted((TV / "content").glob("*.parquet")):
        for r in filtered(path, ["id", "content"], predicate):
            text = clean(r["content"])
            if len(text) > len(contents.get(r["id"], "")):
                contents[r["id"]] = text
    for d in vb_docs:
        if len(d["text"]) >= 500:
            continue
        # Same number is not enough: VBHN numbers (01/VBHN-BCA, 06/VBHN-BTC ...) restart every year.
        # Require the issue date (±7 days: the two datasets are often 1–3 days apart) and the vbpl title
        # words in the head of the tvpl text; otherwise a different document's text was taken.
        own = parse_day(d.get("ngay_ban_hanh"))
        matches = [i for i, day in fallback_ids[number_key(d["so_ky_hieu"])]
                   if own and (other := parse_day(day)) and abs((own - other).days) <= 7
                   and title_hit(d["title"], contents.get(i, "")) >= 0.6]
        if matches:
            i = max(matches, key=lambda i: (len(contents.get(i, "")), -i))
            if len(contents.get(i, "")) > 1500:
                d.update(text=contents[i], has_table=" | " in contents[i], content_fallback=f"tvpl:{i}")
    docs = []
    for position, (i, group, local) in enumerate(requests):
        r = metadata[i]
        if position >= extra_start:
            r = {**r, **extra_rows[i]}
        text = contents.get(i, "")
        docs.append({"source": "tvpl", "source_id": str(i), "source_ref": r["url"], "group": group,
                         "so_ky_hieu": normalized_number(r["document_number"]), "loai": r["legal_type"],
                         "title": normalized_title(r["title"]),
                         "co_quan": r["issuing_authority"], "ngay_ban_hanh": r["issuance_date"],
                         "text": text, "has_table": " | " in text, "local": local})
        if position >= extra_start:
            docs[-1]["scope"] = "full"
    return docs


def deduplicate(docs):
    existing = json.loads((INPUT / "chunking_report_trial.json").read_text(encoding="utf-8-sig"))
    prior = {number_key(re.sub(r"^(bl|l|nd|nq|tt|ttlt)_", "", Path(f).stem))
             for f in existing["included_source_files"]}
    kept, drops = {}, []
    for d in docs:
        ref = d["source"] + ":" + d["source_id"]
        key = number_key(d["so_ky_hieu"])
        # "Không số" (treaties, old texts) is no identity; tvpl spells it "Khongso".
        if not key or key in ("khongso", "khongs"):
            key = ref
        if d.get("local") or key in prior:
            d["doc_key"] = key
            drops.append({"doc": ref, "reason": "local" if d.get("local") else "in85"})
            continue
        previous = kept.get(key)
        # A number is reused across years (01/TTLN 1987, 1992, 1993; VBHN numbers): only the same
        # number AND an issue date within 7 days (sources differ by 1–3 days) is the same document.
        if previous is not None:
            mine, theirs = parse_day(d.get("ngay_ban_hanh")), parse_day(previous.get("ngay_ban_hanh"))
            if mine and theirs and abs((mine - theirs).days) > 7:
                key = f"{key}_{mine:%Y%m%d}"
                previous = kept.get(key)
        d["doc_key"] = key
        rank = lambda row: (row["source"] == "vbpl", len(row["text"]))
        if previous is None or rank(d) > rank(previous):
            kept[key] = d
            loser = previous
        else:
            loser = d
        if loser:
            drops.append({"doc": loser["source"] + ":" + loser["source_id"], "reason": "duplicate_of:" + key})
    return list(kept.values()), drops


ARTICLE_LINE = re.compile(
    r"Điều +(?P<number>[0-9]+)(?:(?P<standard>\.(?: +.*|$))|"
    r"(?:\.-|\.(?=[^\W\d_])| +\.(?= |$)|:| +-| *–) *(?P<body>.*)|$)", re.IGNORECASE)
# \.(?=letter): "Điều 3.Nhà nước" (space lost); " +\.": "Điều 14 ." (space before the dot)


def rewrite_markers(text):
    lines = text.split("\n")
    markers = [(i, match) for i, line in enumerate(lines) if (match := ARTICLE_LINE.fullmatch(line))]
    numbers = [int(match["number"]) for _, match in markers]
    if not numbers or numbers[0] != 1 or any(a >= b for a, b in itertools.pairwise(numbers)):
        return text, 0
    if 10 * (numbers[-1] - len(numbers)) > numbers[-1]:
        return text, 0
    rewritten = 0
    for i, match in markers:
        if match["standard"] is None:
            lines[i] = f"Điều {match['number']}."
            if match["body"]:
                lines[i] += " " + match["body"]
            rewritten += 1
    return "\n".join(lines), rewritten


def scoped_text(d):
    text = d["text"]
    scope = d["scope"]
    if scope != "amend_181_187":
        raise ValueError(f"{d['doc_key']}: unknown scope {scope}")
    lines = text.splitlines()
    headings = [(i, m[1]) for i, line in enumerate(lines) if (m := re.match(r"^Điều (\d+)\.", line, re.IGNORECASE))]
    if len(headings) < 2 or headings[0][1] != "1":
        raise ValueError(f"{d['doc_key']}: missing amendment article boundaries")
    first, next_article, last = headings[0][0], headings[1][0], headings[-1][0]
    starts = [i for i in range(first + 1, next_article) if re.match(r"^\d+\.", lines[i])]
    reference = re.compile(r"\b(?:Điều\s+|các\s+điều\s+(?:\d+\s*(?:,|và|đến|[-–])\s*)*)18[1-7]\b", re.IGNORECASE)
    kept = []
    for start, end in zip(starts, starts[1:] + [next_article]):
        item = lines[start:end]
        if reference.search("\n".join(item)):
            kept.extend(item)
    return "\n".join(lines[:first + 1] + kept + lines[last:]) if kept else ""


def save_scoped_document(path, parser, d, articles, footnotes):
    metadata = {"title": d["title"], "document_type": d["loai"], "document_number": d["so_ky_hieu"],
                    "issue_date": d["ngay_ban_hanh"], "effective_date": d["hieu_luc_tu"], "expiry_date": d["het_hieu_luc"],
                    "issuing_body": d["co_quan"], "validity_status": d["tinh_trang"], "source_url": d["source_ref"]}
    document = parser.LegalDocumentSchema(document_id=d["doc_key"], metadata=metadata,
                                          articles=articles, footnotes=footnotes)
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(document.model_dump_json(indent=2).encode("utf-8"))


def parse_documents(docs):
    spec = importlib.util.spec_from_file_location("parser_testing", ROOT / "vendor/parser_testing.py")
    parser = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = parser
    spec.loader.exec_module(parser)
    for d in docs:
        if d.get("scope") not in (None, "full", "articles"):
            d["text"] = scoped_text(d)
            if not d["text"]:
                d.update(status="out_of_scope", reason="No numbered amendment item references Điều 181–187")
    TXT.mkdir(exist_ok=True)
    if TXT.resolve() != ROOT / "txt":
        raise ValueError("Unexpected txt directory target")
    for old in TXT.glob("*.txt"):
        old.unlink()
    for d in docs:
        text = d.pop("text")
        d.update(chars=len(text), n_dieu=0, n_khoan=0, missing_articles=0, n_markers_rewritten=0)
        if d.get("status") == "out_of_scope":
            continue
        scoped = d.get("scope") == "articles"
        if scoped:
            first, last = map(int, d["keep_articles"].split("-"))
            expected = set(range(first, last + 1))
            scoped_path = ROOT / "parsed_scoped" / f"{d['source_id']}.json"
            scoped_path.unlink(missing_ok=True)
        if len(text) < 500 and not scoped:
            d.update(status="no_content", reason=f"Available content has {len(text)} characters (<500)")
            continue
        text, d["n_markers_rewritten"] = rewrite_markers(text)
        d["chars"] = len(text)
        name = f"{slug(d['so_ky_hieu'])}__{d['source']}{d['source_id']}.txt"
        (TXT / name).write_bytes(text.encode("utf-8"))
        d["txt_path"] = "txt/" + name
        try:
            articles, footnotes = parser.parse_text_to_articles(text, d["doc_key"])
        except Exception as exc:  # noqa: BLE001 - record parser failures per document
            error = f"{type(exc).__name__}: {exc}"
            if scoped:
                error += f"; missing parsed articles: {sorted(expected)}"
                d.update(status="parse_error", parse_error=error, reason=error, missing_articles=len(expected))
                continue
            no_articles = isinstance(exc, RuntimeError) and str(exc) == "Không tìm thấy Điều nào."
            if no_articles:
                d["coverage"] = 0.0
            d.update(status="no_articles" if no_articles else "parse_error", parse_error=error, reason=error)
            continue
        span_length = len(text)
        if scoped:
            expected_labels = {str(n) for n in expected}
            articles = [a for a in articles if a["article_number"] in expected_labels]
            missing = sorted(expected - {int(a["article_number"]) for a in articles})
            begin = re.search(rf"^Điều {first}\.", text, re.MULTILINE)
            end = re.search(rf"^Điều {last + 1}\.", text, re.MULTILINE)
            if missing:
                error = f"Missing parsed articles: {missing}"
                d.update(status="parse_error", reason=error, parse_error=error)
            if not begin or not end or end.start() <= begin.start():
                error = f"Missing source span for {d['keep_articles']}; missing parsed articles: {missing}"
                d.update(status="parse_error", reason=error, parse_error=error)
                span_length = 0
            else:
                span_length = end.start() - begin.start()
        if not articles and not scoped:
            d.update(status="no_articles", coverage=0.0, reason="Parser returned zero articles")
            continue
        nums = [a["article_number"] for a in articles]
        bases = {int(m[0]) for n in nums if (m := re.match(r"\d+", str(n)))}
        bases.discard(0)
        d.setdefault("status", "ok")
        d.update(n_dieu=len(nums), n_khoan=sum(len(a["clauses"]) for a in articles),
                 first_article=nums[0] if nums else "", last_article=nums[-1] if nums else "",
                 missing_articles=len(missing) if scoped else max(bases, default=0)-len(bases))
        covered = sum(len(a["intro"] or "") + len(a["article_title"] or "") +
                      sum(len(c["clause_text"]) for c in a["clauses"]) for a in articles)
        if span_length:
            d["coverage"] = covered / span_length
        if scoped and d["status"] == "ok":
            save_scoped_document(scoped_path, parser, d, articles, footnotes)
        if not scoped and d["coverage"] < 0.5:
            d.update(status="low_coverage", reason=f"Parsed {covered} of {len(text)} characters (<50%)")


def relationships(docs):
    ids = {d["source_id"] for d in docs if d["source"] == "vbpl"}
    predicate = id_filter("doc_id", ids, pa.string()) | id_filter("other_doc_id", ids, pa.string())
    rows = list(filtered(VB / "relationships.parquet", ["doc_id", "other_doc_id", "relationship"], predicate))
    endpoints = {r[k] for r in rows for k in ("doc_id", "other_doc_id") if r[k] is not None}
    meta = {r["id"]: r for r in filtered(VB / "metadata.parquet", ["id", "so_ky_hieu", "title"],
                                          id_filter("id", endpoints, pa.string()))}
    fields = ["doc_id", "other_doc_id", "relationship"]
    for prefix in ("doc", "other_doc"):
        fields.extend(prefix + "_" + k for k in ("so_ky_hieu", "title", "in_staging"))
        for r in rows:
            i = r[prefix + "_id"]
            data = meta.get(i, {})
            for k in ("so_ky_hieu", "title"):
                r[prefix + "_" + k] = data.get(k)
            r[prefix + "_in_staging"] = i in ids
    write_csv("relationships.csv", fields, rows)
    return len(rows)


def report(docs):
    counts = Counter((d["group"], d["source"], d["status"]) for d in docs)
    statuses = Counter(d.get("tinh_trang") or "(empty)" for d in docs)
    largest = sorted(docs, key=lambda d: -d["chars"])[:20]
    empty = [d for d in docs if d["status"] == "no_articles"]
    sample = random.Random(3).sample(empty, min(20, len(empty)))
    total = sum(d["chars"] for d in docs)
    lines = ["# CORPUS3 staging report", "", f"{len(docs):,} documents. Total characters: {total:,}.",
             "", "| Group | Source | Status | Documents |", "|---|---|---|---:|"]
    lines.extend(f"| {g} | {s} | {t} | {n} |" for (g,s,t), n in sorted(counts.items()))
    lines.extend(["", "## Legal status", "", "| Status | Documents |", "|---|---:|"])
    lines.extend(f"| {status} | {n} |" for status,n in statuses.most_common())
    parsed = [d for d in docs if d["n_dieu"] > 0 and "coverage" in d]
    low = sorted((d for d in parsed if d["status"] == "low_coverage"), key=lambda d: d["coverage"])
    below = sum(d["coverage"] < 0.5 for d in parsed)
    middle = sum(0.5 <= d["coverage"] < 0.8 for d in parsed)
    lines.extend(["", "## Coverage among documents with parsed articles", "",
                  "| Coverage | Documents |", "|---|---:|", f"| <0.5 | {below} |",
                  f"| 0.5 to <0.8 | {middle} |", f"| ≥0.8 | {len(parsed)-middle-below} |",
                  "", "## Low-coverage documents", "", "| Document | Coverage | Title |", "|---|---:|---|"])
    for d in low:
        title = " ".join(d["title"].split()).replace("|", r"\|")
        lines.append(f"| {d['doc_key']} | {d['coverage']:.2%} | {title} |")
    lines.extend(["", "## Largest documents", "", "| Characters | Document | Title |", "|---:|---|---|"])
    for d in largest:
        title = " ".join(d["title"].split()).replace("|", r"\|")
        lines.append(f"| {d['chars']:,} | {d['doc_key']} | {title} |")
    lines.extend(["", "## Sample of documents with no parsed articles", ""])
    lines.extend("- " + " ".join(d["title"].split()) for d in sample)
    lines.extend(["", "## Extra selections", "", "| Document | Title | Status | n_dieu | Coverage |",
                  "|---|---|---|---:|---:|"])
    for d in docs:
        if d.get("scope"):
            title = " ".join(d["title"].split()).replace("|", r"\|")
            coverage = f"{d['coverage']:.2%}" if "coverage" in d else "—"
            lines.append(f"| {d['doc_key']} | {title} | {d['status']} | {d['n_dieu']} | {coverage} |")
    (ROOT / "report.md").write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    return total


# Selected earlier, then dropped by hand (kept here so the reason stays in drops.csv).
SCOPE_DROPS = {
    "vbpl:179251": "out_of_scope: Luật 86/2025/QH15 amends no article in BLHS Điều 181–187",
    "tvpl:37475": "duplicate_of:vbpl:2558 (English translation of Luật Quốc tịch 1988)",
    "vbpl:12868": "out_of_scope: QĐ 1052/2007/QĐ-CTN is an individual decision; its attachment lists 2,200 named private persons",
    # Empty vbpl records with a wrong number in the metadata; the same document is already in the corpus.
    "vbpl:176537": "duplicate_of:05vbhnvpqh (empty record, metadata says 05/VBHN-BTP)",
    "vbpl:176496": "duplicate_of:10vbhnvpqh (empty record, metadata says 10/VBHN-BTP)",
    "vbpl:121270": "duplicate_of:2442016ttbtc (empty record, metadata says 244/2016/1T-BTC)",
    "vbpl:107362": "duplicate_of:081998ttltbtcbtpbng (empty record, metadata says 08/TTLT/BTC-BTP-BNG)",
    "vbpl:107856": "duplicate_of:84ttlb (empty record, metadata says 84/1992/TTLT/BTC-BTP)",
    # Same document twice (other source or second vbpl record with a variant number); keep the vbpl record
    # with the official number. Checked by hand 30/11 (same issue date, near-identical length and text).
    "tvpl:44998": "duplicate_of:081998ttltbtcbtpbng",
    "vbpl:74176": "duplicate_of:452005qh11 (second vbpl record 45/2005/NQ-QH11; validity conflicts)",
    "tvpl:42958": "duplicate_of:503ttlb",
    "vbpl:19705": "duplicate_of:352004ttltbtcbgddt (shorter copy)",
    "vbpl:27343": "duplicate_of:352000qh10 (second vbpl record 35/2000/NQ-QH10; validity conflicts)",
    "tvpl:52179": "duplicate_of:322004qh11",
    "tvpl:47514": "duplicate_of:032001tpcc",
    "tvpl:178624": "duplicate_of:337ttplqt",
    "vbpl:80593": "duplicate_of:232014ttbvhttdl (record 23/TT-BVHTTDL carries the title of TT 02/2010; validity conflicts)",
    "tvpl:46658": "duplicate_of:84ttlb (tvpl date 13/12/1992 vs 18/12/1992)",
    "vbpl:110102": "duplicate_of:1161998ttbtc (record 116/1998/TT-TC dated 18/08 vs 19/08/1998)",
    "tvpl:608793": "duplicate_of:1542024ndcp (vbpl record kept)",
    # Scope review 30/11 (scope_review_g3.md, group A + group B without value), approved by the user.
    "vbpl:18529": "out_of_scope (292004qdbkhcn): Quyết định số 29/2004/QĐ-BKHCN Về việc quản lý chất lượng mũ bảo hiểm cho trẻ em khi tham ",
    "vbpl:19057": "out_of_scope (19052003qdbyt): Quyết định số 1905/2003/QĐ-BYT Về việc ban hành hướng dẫn chẩn đoán và xử trí bệnh viêm nã",
    "vbpl:111842": "out_of_scope (212014ttbxd): Thông tư số 21/2014/TT-BXD Ban hành Quy chuẩn kỹ thuật quốc gia về Xây dựng công trình đảm",
    "vbpl:75172": "out_of_scope (26tccdkt): Thông tư số 26-TC/CĐKT Quy định về hạch toán kế toán phí tổn trực tiếp, phí tổn gián tiếp ",
    "vbpl:27244": "out_of_scope (2032011ttbtc): Thông tư số 203/2011/TT-BTC Về việc hướng dẫn hỗ trợ tổ chức, đơn vị sử dụng lao động là n",
    "vbpl:25920": "out_of_scope (752010qdttg): Quyết định số 75/2010/QĐ-TTg Về việc hỗ trợ tổ chức, đơn vị sử dụng lao động là người dân ",
    "vbpl:17524": "out_of_scope (2312005qdttg): Quyết định số 231/2005/QĐ-TTg Về việc hỗ trợ doanh nghiệp lâm nghiệp nhà nước, Ban quản lý",
    "vbpl:16334": "out_of_scope (252006ttbtc): Thông tư số 25/2006/TT-BTC Hướng dẫn thực hiện việc hỗ trợ doanh nghiệp nông, lâm nghiệp N",
    "vbpl:164241": "out_of_scope (232023ttbgddt): Thông tư số 23/2023/TT-BGDĐT Quy định về việc dạy và học tiếng Việt cho trẻ em là người dâ",
    "vbpl:158734": "out_of_scope (202022ttnhnn): Thông tư số 20/2022/TT-NHNN Hướng dẫn hoạt động chuyển tiền một chiều từ Việt Nam ra nước ",
    "vbpl:22905": "out_of_scope (982001ttbtc): Thông tư số 98/2001/TT-BTC hướng dẫn kế toán phí xăng dầu",
    "vbpl:108923": "out_of_scope (452tctcnh): Quyết định số 452-TC/TCNH về biểu phí và số tiền bảo hiểm cho loại hình bảo hiểm nhân thọ ",
    "vbpl:110592": "out_of_scope (352004ttltbtcbgddt): Thông tư liên tịch số 35/2004/TTLT/BTC-BGD&ĐT Hướng dẫn cơ chế quản lý tài chính và mức ch",
    "vbpl:139331": "out_of_scope (182009ttbkhcn): Thông tư số 18/2009/TT-BKHCN Về việc ban hành và thực hiện “Quy chuẩn kỹ thuật quốc gia về",
    "vbpl:139330": "out_of_scope (092019ttbkhcn): Thông tư số 09/2019/TT-BKHCN Ban hành “Quy chuẩn kỹ thuật quốc gia về an toàn đồ chơi trẻ ",
    "vbpl:137435": "out_of_scope (262019ttbgtvt): Thông tư số 26/2019/TT-BGTVT Ban hành Quy chuẩn kỹ thuật quốc gia về ô tô khách thành phố ",
    "vbpl:48393": "out_of_scope (622014ttbgtvt): Thông tư số 62/2014/TT-BGTVT Ban hành Quy chuẩn kỹ thuật quốc gia về ô tô khách thành phố ",
    "vbpl:147049": "out_of_scope (262020ttbtttt): Thông tư số 26/2020/TT-BTTTT quy định việc áp dụng tiêu chuẩn, công nghệ hỗ trợ người khuy",
    "vbpl:23635": "out_of_scope (282009ttbtttt): Thông tư số 28/2009/TT-BTTTT Quy định về việc áp dụng tiêu chuẩn, công nghệ hỗ trợ người k",
    "vbpl:143822": "out_of_scope (172020ttbgddt): Thông tư số 17/2020/TT-BGDĐT Ban hành Quy định chuẩn quốc gia về ngôn ngữ ký hiệu cho ngườ",
    "vbpl:75224": "out_of_scope (45ttlb): Thông tư liên tịch số 45/TTLB Quy định về thể thức thanh toán phí tổn làm chân tay giả cho",
    "vbpl:75404": "out_of_scope (52ttlb): Thông tư liên tịch số 52-TTLB Về thể thức thanh toán phí tổn làm chân tay giả cho thương b",
    "vbpl:76719": "out_of_scope (922015ttbtc): Thông tư số 92/2015/TT-BTC Hướng dẫn thực hỉện thuế giá trị gia tăng và thuế thu nhập cá n",
    "vbpl:11248": "out_of_scope (17byttt): Thông tư số 17-BYT/TT Hướng dẫn đổi tên Trạm bảo vệ bà mẹ và SĐKH thành Trung tâm bảo vệ s",
    "vbpl:8593": "out_of_scope (239ttg): Quyết định số 239/TTg Về việc đổi tên Vụ Vệ sinh phòng dịch, Viện Bảo vệ sức khỏe trẻ em",
    "vbpl:11077": "out_of_scope (92ttg): Quyết định số 92-TTg Về việc bổ sung thành viên Uỷ ban Bảo vệ và chăm sóc trẻ em Việt Nam",
    "vbpl:7517": "out_of_scope (1681998qdttg): Quyết định số 168/1998/QĐ-TTg Về việc bổ sung Uỷ viên Uỷ ban Năm quốc tế Người cao tuổi Vi",
    "vbpl:10929": "out_of_scope (05cpb): Nghị định số 05/CPb Về việc thay chức danh người đứng đầu Uỷ ban Bảo vệ và chăm sóc trẻ em",
    "vbpl:46783": "out_of_scope (857nqubtvqh13): Nghị quyết số 857/NQ-UBTVQH13 Về việc tổ chức lấy ý kiến Nhân dân đối với dự thảo Bộ luật ",
    "vbpl:12525": "out_of_scope (7202008ubtvqh12): Nghị quyết số 720/2008/UBTVQH12 Về việc giao thẩm quyền xét xử các vụ án hình sự quy định ",
    "vbpl:13194": "out_of_scope (293a2007ubtvqh12): Nghị quyết số 293A/2007/UBTVQH12 Về việc giao thẩm quyền xét xử các vụ án hình sự quy định",
    "vbpl:12055": "out_of_scope (7812009ubtvqh12): Nghị quyết số 781/2009/UBTVQH12 Về việc giao thẩm quyền xét xử các vụ án hình sự quy định ",
    "vbpl:ee183cd0-8497-11f1-9acd-8bcf595ab2c4": "out_of_scope (562026ttbca): Thông tư số 56/2026/TT-BCA Quy định quản lý, theo dõi người bị cấm đi khỏi nơi cư trú",
    "vbpl:23207": "out_of_scope (532001ndcp): Nghị định số 53/2001/NĐ-CP Hướng dẫn thi hành các hình phạt cấm cư trú và quản chế",
    "vbpl:80004": "out_of_scope (222007ttbca): Thông tư số 22/2007/TT-BCA Hướng dẫn việc thông báo đến nơi cư trú hoặc nơi công tác, học ",
    "vbpl:4128": "out_of_scope (211999ttbldtbxh): Thông tư số 21/1999/TT-BLĐTBXH Về việc quy định danh mục nghề, công việc và các điều kiện ",
    "vbpl:19893": "out_of_scope (022004ttbyt): Thông tư số 02/2004/TT-BYT Hướng dẫn thực hiện công tác chăm sóc sức khỏe người cao tuổi",
    "vbpl:31176": "out_of_scope (1161998ttbtc): Thông tư số 116/1998/TT-BTC Hướng dẫn công tác quản lý tài chính đối với Hội người cao tuổ",
    "vbpl:186174": "out_of_scope (532025ttbkhcn): Thông tư số 53/2025/TT-BKHCN Ban hành “Quy chuẩn kỹ thuật quốc gia về yêu cầu đối với dịch",
    "vbpl:584": "out_of_scope (158): Sắc lệnh số 158 về quyền hạn định đoạt hoà giải đối với những sự vi phạm về thuế quan và t",
    "vbpl:118264": "out_of_scope (192016ttltbgddtbnv): Thông tư liên tịch số 19/2016/TTLT-BGDĐT-BNV quy định mã số, tiêu chuẩn chức danh nghề ngh",
    "vbpl:92669": "out_of_scope (192015ttltbkhcnbldtbxh): Thông tư liên tịch số 19/2015/TTLT-BKHCN-BLĐTBXH Quy định về khuyến khích nghiên cứu khoa ",
    "vbpl:104183": "out_of_scope (642016ttltbtcbvhttdl): Thông tư liên tịch số 64/2016/TTLT-BTC-BVHTTDL Hướng dẫn thực hiện Cơ chế một cửa quổc gia",
    "vbpl:15659": "out_of_scope (10362006nqubtvqh11): Nghị quyết số 1036/2006/NQ-UBTVQH11 Về việc giao thẩm quyền xét xử các vụ án hình sự quy đ",
    "vbpl:177707": "out_of_scope (1102022ndcp): Nghị định số 110/2022/NĐ-CP bãi bỏ 16 văn bản về bộ máy, giống cây trồng, lương hưu (topic check 30/11)",
    "vbpl:10002": "out_of_scope (142qdqlta): Quyết định số 142/QĐ-QLTA (1994) ủy quyền quản lý tổ chức Tòa án nhân dân tỉnh (topic check 30/11)",
    # Full fidelity & scope audit 01/12 (unrecoverable wrong-identity, parallel dupes, misfiled local, clearly off-topic, internal admin).
    "vbpl:123083": "wrong_identity (162007ttltbldtbxhbtc): VBPL mislabelled VBHN NĐ 110/2013 as TTLT 16/2007/TTLT-BLĐTBXH-BTC (actual TTLT 16/2007 is labor export brokerage fee, out of scope; VBHN NĐ 110/2013 already exists as 462vbhnbtp)",
    "tvpl:272587": "duplicate_of:6770vbhnbtp (6670vbhnbtp: TVPL typo for 6770/VBHN-BTP, body names 6770/VBHN-BTP; superseded by 1449vbhnbtp)",
    # Parallel duplicate copies in staging: keep the properly numbered record and drop the unnumbered vbpl:* / redundant tvpl copy.
    "vbpl:887": "duplicate_of:2sl (Luật HNGĐ 1959; keep numbered 2sl, validity dates transferred to metadata_fixes.json)",
    "vbpl:9683": "duplicate_of:44lctn (Bộ luật Dân sự 1995; keep numbered 44lctn, validity dates transferred to metadata_fixes.json)",
    "vbpl:10799": "duplicate_of:28lctn (Pháp lệnh HNGĐ có yếu tố nước ngoài 1993; keep numbered 28lctn, dates transferred)",
    "vbpl:1553": "duplicate_of:160lct (Pháp lệnh bảo vệ, chăm sóc và giáo dục trẻ em 1979; keep numbered 160lct, dates transferred)",
    "vbpl:11596": "duplicate_of:57lcthdnn8 (Luật Bảo vệ, chăm sóc và giáo dục trẻ em 1991; keep numbered 57lcthdnn8, dates transferred)",
    "vbpl:9732": "duplicate_of:33ttlb (Thông tư 33/TT-LB 24/04/1995 lệ phí kết hôn/nuôi con nuôi; keep 33ttlb with correct expired status)",
    "tvpl:42185": "duplicate_of:5ttbnv13 (Thông tư 05-TT/BNV(13) 04/06/1988; keep vbpl record 5ttbnv13)",
    "tvpl:37242": "duplicate_of:06ttln (Thông tư liên ngành 06-TT/LN 30/12/1986; keep vbpl record 06ttln)",
    "tvpl:10257": "duplicate_of:09ttln (Thông tư liên tịch 09-TT/LN 10/12/1989; keep vbpl record 09ttln)",
    # Local / district-level decisions misfiled in the national corpus.
    "tvpl:533375": "local (2560qdubnd): Quyết định 2560/QĐ-UBND huyện Hóc Môn, TP.HCM",
    "tvpl:106702": "local (032010qdubnd): Quyết định 03/2010/QĐ-UBND Quận 12, TP.HCM",
    "vbpl:31045": "local (01qduban): Quyết định 01/QĐ-UB-AN (1977) UBND TP.HCM về xét thường trú",
    # Clearly off-topic sector regulations outside HNGĐ & Hành chính tư pháp (G1+G2+G3).
    "vbpl:60567": "out_of_scope (052015ttbqp): Thông tư 05/2015/TT-BQP trang bị nhà ăn, nhà bếp, dụng cụ cấp dưỡng lực lượng cơ yếu",
    "vbpl:8417": "out_of_scope (452tctcnh): Quyết định 452/TC-TCNH biểu phí bảo hiểm nhân thọ (second vbpl record of dropped vbpl:108923)",
    "vbpl:87973": "out_of_scope (5qdbnv): Quyết định 5-QĐ/BNV điều lệ quản lý nghề chứa trọ",
    "vbpl:183121": "out_of_scope (172025ttbkhcn): Thông tư 17/2025/TT-BKHCN yêu cầu kỹ thuật liên thông Trung tâm Chứng thực điện tử QG (chữ ký số)",
    "vbpl:119091": "out_of_scope (222017ndcp): Nghị định 22/2017/NĐ-CP về hòa giải thương mại",
    "vbpl:30574": "out_of_scope (222007ttbldtbxh): Thông tư 22/2007/TT-BLĐTBXH hội đồng hòa giải lao động cơ sở",
    "vbpl:8554": "out_of_scope (10ldtbxhtt): Thông tư 10/LĐTBXH-TT hội đồng hòa giải lao động",
    "vbpl:129295": "out_of_scope (072018ttltbtpvksndtctandtc): Thông tư liên tịch 07/2018 phối hợp thi hành quyết định giải quyết phá sản",
    "vbpl:95259": "out_of_scope (642015qdttg): Quyết định 64/2015/QĐ-TTg hỗ trợ đơn vị sử dụng lao động dân tộc thiểu số",
    "vbpl:5503": "out_of_scope (788ttg): Quyết định 788-TTg Việt kiều tham gia đoàn thể thao Việt Nam",
    "vbpl:1015": "out_of_scope (33sl): Sắc lệnh 33/SL (1957) ủy nhiệm Thủ tướng khi Chủ tịch nước đi vắng",
    "vbpl:362": "out_of_scope (139sl): Sắc lệnh 139/SL (1948) cổ động ủng hộ tặng phẩm cấp dưỡng bộ đội",
    "tvpl:22377": "out_of_scope (415ds): Thông tư 415-DS (1960) tranh chấp hợp đồng kinh tế giữa xí nghiệp quốc doanh",
    "vbpl:804": "out_of_scope (29): Sắc lệnh 29 (1945) sai áp hành chính tài sản tư nhân nước ngoài",
    # Internal administration, draft-law resolutions, campaigns, surveys, locality-award criteria (no citizen legal rules).
    "vbpl:2803": "out_of_scope_internal (vbpl:2803): Nghị quyết không số (1986) về dự thảo Luật HNGĐ",
    "vbpl:948": "out_of_scope_internal (vbpl:948): Nghị quyết không số (1958) về vấn đề luật HNGĐ",
    "vbpl:924": "out_of_scope_internal (vbpl:924): Nghị quyết không số (1959) về dự luật HNGĐ",
    "tvpl:99468": "out_of_scope_internal (3845qdbvhttdl): Quyết định 3845/QĐ-BVHTTDL tổ chức khảo sát 1 năm thực hiện Luật PCBLGĐ",
    "tvpl:304936": "out_of_scope_internal (363qdttg): Quyết định 363/QĐ-TTg Tháng hành động quốc gia về PCBLGĐ",
    "tvpl:316859": "out_of_scope_internal (2366qdbvhttdl): Quyết định 2366/QĐ-BVHTTDL thực hiện pháp điển Đề mục PCBLGĐ",
    "tvpl:135255": "out_of_scope_internal (288qdbtp): Quyết định 288/QĐ-BTP quy chế Tổ công tác liên ngành kết hôn có yếu tố nước ngoài",
    "tvpl:201564": "out_of_scope_internal (1836qdbtp): Quyết định 1836/QĐ-BTP quy chế Tổ công tác liên ngành Công ước Lahay 33",
    "tvpl:99195": "out_of_scope_internal (3924qdbtp): Quyết định 3924/QĐ-BTP phê duyệt Đề án cải cách TTHC đăng ký hộ tịch",
    "tvpl:37439": "out_of_scope_internal (219hdbt): Nghị định 219-HĐBT (1987) chuyển giao công tác hộ tịch từ Bộ Nội vụ sang Bộ Tư pháp",
    "vbpl:36975": "out_of_scope_internal (172014ttbtp): Thông tư 17/2014/TT-BTP lồng ghép bình đẳng giới trong xây dựng VBQPPL",
    "vbpl:128739": "out_of_scope_internal (032018ttbtp): Thông tư 03/2018/TT-BTP bộ tiêu chí đánh giá công tác PBGDPL",
    "tvpl:531370": "out_of_scope_internal (264qdvkstc): Quyết định 264/QĐ-VKSTC quy định nội bộ lập, quản lý hồ sơ kiểm sát VKSND",
    "vbpl:25612": "out_of_scope_internal (222010ttbldtbxh): Thông tư 22/2010/TT-BLĐTBXH công nhận xã, phường phù hợp với trẻ em",
    "vbpl:37388": "out_of_scope_internal (252014ttbldtbxh): Thông tư 25/2014/TT-BLĐTBXH công nhận xã, phường, thị trấn phù hợp với trẻ em",
    "vbpl:36153": "out_of_scope_internal (342014qdttg): Quyết định 34/2014/QĐ-TTg tiêu chuẩn xã, phường, thị trấn phù hợp với trẻ em",
    "vbpl:25306": "out_of_scope_internal (372010qdttg): Quyết định 37/2010/QĐ-TTg tiêu chuẩn xã, phường phù hợp với trẻ em",
    "vbpl:25606": "out_of_scope_internal (1132010ttltbtcbldtbxh): TTLT 113/2010/TTLT-BTC-BLĐTBXH định mức chi ngân sách hỗ trợ nạn nhân buôn bán",
    "vbpl:25711": "out_of_scope_internal (1162007ttltbtcbldtbxh): TTLT 116/2007/TTLT-BTC-BLĐTBXH định mức chi ngân sách hỗ trợ nạn nhân buôn bán",
    "vbpl:573": "out_of_scope_internal (169): Sắc lệnh 169 (1946) nộp 100% thù lao công chứng vào công quỹ",
}

# Peripheral-scope drops (30/11, user-approved; review in scope_review_periph.csv, frozen here).
_PERIPH = json.loads((ROOT / "scope_drops_periph.json").read_text(encoding="utf-8"))
if _overlap := _PERIPH.keys() & SCOPE_DROPS.keys():
    raise ValueError(f"Duplicate scope drops: {sorted(_overlap)}")
SCOPE_DROPS.update(_PERIPH)

# Topic-group fixes from tools_session1/topic_check.py (30/11): first-match rules put these in the wrong group.
GROUP_OVERRIDES = {
    "tvpl:233659": ("G3_dan_su_lien_quan", "Công ước quyền trẻ em: trẻ em"),
    "tvpl:334238": ("G1_hngd_hotich", "7358/QĐ-BYT: TTHC NĐ 98/2016 (thụ tinh, mang thai hộ)"),
    # Mutual legal assistance treaties belong together in G2, whatever the title says about "gia đình".
    "tvpl:153644": ("G2_hanh_chinh_tu_phap", "tương trợ tư pháp VN–Ba Lan"),
    "tvpl:153636": ("G2_hanh_chinh_tu_phap", "tương trợ tư pháp VN–Liên Xô"),
    "tvpl:269642": ("G2_hanh_chinh_tu_phap", "tương trợ tư pháp VN–Cuba"),
    "tvpl:153642": ("G2_hanh_chinh_tu_phap", "tương trợ tư pháp VN–Bêlarút"),
    "tvpl:153643": ("G2_hanh_chinh_tu_phap", "tương trợ tư pháp VN–Hunggari"),
    "tvpl:51273": ("G2_hanh_chinh_tu_phap", "39/LPQT tương trợ tư pháp VN–Mông Cổ"),
}


def main():
    selection = json.loads((ROOT / "extra_selection.json").read_text(encoding="utf-8-sig"))
    docs = vbpl_candidates(selection["vbpl_manual"])
    docs.extend(tvpl_candidates(docs, selection))
    out = [d for d in docs if f"{d['source']}:{d['source_id']}" in SCOPE_DROPS]
    kept, drops = deduplicate([d for d in docs if d not in out])
    drops.extend({"doc": f"{d['source']}:{d['source_id']}", "reason": SCOPE_DROPS[f"{d['source']}:{d['source_id']}"]}
                 for d in out)
    refs = {f"{d['source']}:{d['source_id']}": d for d in kept}
    if missing := GROUP_OVERRIDES.keys() - refs.keys():
        raise ValueError(f"Unknown group override keys: {sorted(missing)}")
    for ref, (group, _) in GROUP_OVERRIDES.items():
        refs[ref]["group"] = group
    overrides, records = recovery_inputs()
    fixes = json.loads((ROOT / "metadata_fixes.json").read_text(encoding="utf-8-sig"))
    if missing := fixes.keys() - {d["doc_key"] for d in kept}:
        raise ValueError(f"Unknown metadata fix keys: {sorted(missing)}")
    for d in kept:
        if d["doc_key"] in overrides:
            d["text"], d["has_table"], d["content_fallback"] = apply_recovery(
                d["doc_key"], d["text"], d["has_table"], overrides, records)
            # Source metadata had a wrong number (e.g. 05/VBHN-BTP for 05/VBHN-VPQH); doc_key stays stable.
            if overrides[d["doc_key"]].get("so_ky_hieu"):
                d["so_ky_hieu"] = normalized_number(overrides[d["doc_key"]]["so_ky_hieu"])
        if d["doc_key"] in fixes:
            changes = fixes[d["doc_key"]].copy()
            if not changes.pop("evidence", "") or changes.keys() - set(MANIFEST):
                raise ValueError(f"Invalid metadata fix for {d['doc_key']}")
            d.update(changes)
    parse_documents(kept)
    write_csv("manifest.csv", MANIFEST, kept)
    quality = ["doc_key", "status", "n_dieu", "n_khoan", "first_article", "last_article", "missing_articles", "parse_error", "reason"]
    write_csv("parse_quality.csv", quality, kept)
    write_csv("drops.csv", ["doc", "reason"], drops)
    edges = relationships(kept)
    total = report(kept)
    assert len(kept) + len(drops) == len(docs)
    assert all(d["status"] == "ok" or d["reason"] for d in kept)
    paths = list(TXT.glob("*.txt"))
    assert len(paths) == sum(bool(d.get("txt_path")) for d in kept) and all(p.stat().st_size for p in paths)
    print(f"Selected {len(docs):,} | Drops {len(drops):,} | Manifest {len(kept):,} | TXT {len(paths):,}")
    edits = [d["n_markers_rewritten"] for d in kept if d["n_markers_rewritten"]]
    print(f"Markers rewritten {sum(edits):,} | Documents rewritten {len(edits):,}")
    print("Statuses:", ", ".join(f"{k}={n}" for k,n in sorted(Counter(d["status"] for d in kept).items())))
    print(f"Relationships {edges:,} | Total characters {total:,}")


if __name__ == "__main__":
    main()
