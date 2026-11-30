"""Find potential RECOVER35 source records. Inspect matches before adding an override."""
import argparse
import importlib.util
import json
import re
import sys
from collections import defaultdict
from difflib import SequenceMatcher
from html import unescape
from pathlib import Path

import pyarrow.dataset as ds

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("build", Path(__file__).with_name("build_corpus_v3.py"))
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)


def find_records(targets, source):
    if source == "tvpl":
        path = B.TV / "metadata"
        number, date = "document_number", "issuance_date"
    else:
        path = B.VB / "metadata.parquet"
        number, date = "so_ky_hieu", "ngay_ban_hanh"
    wanted_numbers = {B.number_key(t["so_ky_hieu"]) for t in targets}
    dates = {t["ngay_ban_hanh"] for t in targets}
    # Project just the number for the normalization scan, then push down both lookups.
    numbers = set()
    for batch in ds.dataset(path, format="parquet").to_batches(columns=[number]):
        numbers.update(n for n in batch.column(0).unique().to_pylist() if B.number_key(n) in wanted_numbers)
    pred = ds.field(number).isin(list(numbers)) | ds.field(date).isin(list(dates))
    matches = []
    for r in B.filtered(path, ["id", number, date, "title"], pred):
        key = B.number_key(r[number])
        for t in targets:
            wanted = B.number_key(t["so_ky_hieu"])
            if key != wanted:
                if r[date] != t["ngay_ban_hanh"]:
                    continue
                title = set(B.slug(r["title"] or "").split("_"))
                words = set(B.slug(t["title"]).split("_"))
                overlap = len(title & words) / len(words)
                if re.findall(r"^0*(\d+)", key) != re.findall(r"^0*(\d+)", wanted):
                    if overlap < 0.65:
                        continue
                elif SequenceMatcher(None, key, wanted).ratio() < 0.45 and overlap < 0.5:
                    continue
            matches.append({"doc_key": t["doc_key"], "source": f"{source}:{r['id']}",
                            "number": r[number], "date": r[date], "title": r["title"]})
    return matches


def read_content(source, ids):
    for i, raw, text, _ in B.recovery_records(source, ids):
        links = re.findall(r"""(?:href|src)\s*=\s*["']([^"']+)|((?:https?://|/)[^\s<>"']+)""", unescape(raw), re.IGNORECASE)
        files = {a or b for a, b in links if re.search(r"attachments?/|filedata|\.(?:docx?|pdf)\b", a or b, re.IGNORECASE)}
        yield i, text, files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inspect-dir", type=Path, help="Save same-date texts for manual comparison")
    args = parser.parse_args()
    targets = [r for r in B.read_csv(B.ROOT / "recovery_before_manifest.csv")
               if r["readiness"] == "not_ready" and r["not_ready_reason"] in {"attachment_missing", "no_content"}]
    dates = {t["doc_key"]: t["ngay_ban_hanh"] for t in targets}
    overrides_path = B.ROOT / "recovery_overrides.json"
    overrides = json.loads(overrides_path.read_text(encoding="utf-8-sig")) if overrides_path.exists() else {}
    results = []
    for source in ["vbpl", "tvpl"]:
        matches = find_records(targets, source)
        ids = {m["source"].split(":")[1] for m in matches if m["date"] == dates[m["doc_key"]]}
        texts, links = {}, defaultdict(set)
        for i, text, files in read_content(source, ids):
            if len(text) >= len(texts.get(i, "")):
                texts[i] = text
            links[i].update(files)
        for m in matches:
            i = m["source"].split(":")[1]
            same_date = m["date"] == dates[m["doc_key"]]
            m["chars"] = len(texts.get(i, "")) if same_date else ""
            m["attachment_links"] = " ".join(sorted(links[i])) if same_date else ""
            m["selected"] = m["source"] == overrides.get(m["doc_key"], {}).get("source")
            if args.inspect_dir and same_date:
                args.inspect_dir.mkdir(exist_ok=True, parents=True)
                (args.inspect_dir / f"{source}-{i}.txt").write_text(texts.get(i, ""), encoding="utf-8")
        results.extend(matches)
    columns = ["doc_key", "source", "number", "date", "title", "chars", "attachment_links", "selected"]
    B.write_csv("recovery_candidates.csv", columns, sorted(results, key=lambda r: (r["doc_key"], r["source"])))


if __name__ == "__main__":
    main()
