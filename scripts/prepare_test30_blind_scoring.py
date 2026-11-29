"""Create label-hidden Test30 forms and a local-only coordinator key; no model calls."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import secrets
import subprocess
import sys
from types import SimpleNamespace
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evaluation.test_run_freeze import _canonical_sha256  # noqa: E402
from scripts.check_test30_handoff import RUN_A, RUN_B, verify  # noqa: E402

FIELDS = ["Blind ID", "Question", "As of Date", "Gold Answer", "Gold Explanation", "Gold Sources",
          "Gold Text", "Answer", "Answer Relevance", "Legal Correctness", "Hallucination",
          "Response Action", "Rationale", "Grader"]
SCORE_FIELDS = FIELDS[8:]
SHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


def column_name(index):
    name = ""
    while index:
        index, digit = divmod(index - 1, 26)
        name = chr(65 + digit) + name
    return name


def write_xlsx(path, matrix):
    """Portable text-only OOXML export: no optional Excel engine or executable formulas.

    The packet is a single flat form, so all values (including dates and leading
    '=' text) are inline strings. Never silently truncate Excel's cell limit.
    """
    sheet = ET.Element("worksheet", xmlns=SHEET_NS)
    views = ET.SubElement(sheet, "sheetViews")
    view = ET.SubElement(views, "sheetView", workbookViewId="0")
    ET.SubElement(view, "pane", ySplit="1", topLeftCell="A2", activePane="bottomLeft", state="frozen")
    columns = ET.SubElement(sheet, "cols")
    for index, header in enumerate(matrix[0], 1):
        width = 24 if header in {"Blind ID", "As of Date", "Grader"} else 48
        ET.SubElement(columns, "col", min=str(index), max=str(index), width=str(width), customWidth="1")
    data = ET.SubElement(sheet, "sheetData")
    for i, values in enumerate(matrix, 1):
        row = ET.SubElement(data, "row", r=str(i), ht="36" if i == 1 else "120", customHeight="1")
        for j, value in enumerate(values, 1):
            if len(value.encode("utf-16-le")) // 2 > 32767:
                raise ValueError("XLSX_CELL_TOO_LONG")
            cell = ET.SubElement(row, "c", r=f"{column_name(j)}{i}", t="inlineStr", s="1" if i == 1 else "0")
            text = ET.SubElement(ET.SubElement(cell, "is"), "t", {"{http://www.w3.org/XML/1998/namespace}space": "preserve"})
            text.text = value
    ET.SubElement(sheet, "autoFilter", ref=f"A1:{column_name(len(matrix[0]))}{len(matrix)}")
    parts = {
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
        "_rels/.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Scoring" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml": '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Calibri"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF203864"/></patternFill></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="2"><xf fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment wrapText="1" vertical="top"/></xf><xf fontId="1" fillId="2" borderId="0" xfId="0" applyAlignment="1"><alignment wrapText="1" vertical="center"/></xf></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>',
        "xl/worksheets/sheet1.xml": ET.tostring(sheet, encoding="utf-8", xml_declaration=True).replace(b"\r", b"&#13;"),
    }
    with path.open("xb") as stream, ZipFile(stream, "w", ZIP_DEFLATED) as archive:
        for name, content in parts.items():
            archive.writestr(name, content)


def verify_csv_xlsx(csv_path, xlsx_path):
    """Compare saved headers and every cell, including explicit blanks and dates."""
    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        expected = list(csv.reader(stream, delimiter=";"))
    with ZipFile(xlsx_path) as archive:
        sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
        actual = []
        for i, row in enumerate(sheet.findall(f"{{{SHEET_NS}}}sheetData/{{{SHEET_NS}}}row"), 1):
            values = []
            for j, cell in enumerate(row.findall(f"{{{SHEET_NS}}}c"), 1):
                if cell.get("r") != f"{column_name(j)}{i}" or cell.get("t") != "inlineStr":
                    raise ValueError("CSV_XLSX_MISMATCH")
                text = cell.find(f"{{{SHEET_NS}}}is/{{{SHEET_NS}}}t")
                values.append(text.text or "" if text is not None else "")
            actual.append(values)
    if not expected or expected[0] != FIELDS or actual != expected:
        raise ValueError("CSV_XLSX_MISMATCH")
    return True


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def make_forms(queries, gold, chunks, run_a, run_b, seed):
    entries = [(q["id"], run) for q in queries for run in ("A", "B")]
    rng = random.Random(seed)
    rng.shuffle(entries)
    forms, key = [], []
    by_id = {q["id"]: q for q in queries}
    for query_id, run in entries:
        blind_id = "T30_" + f"{rng.getrandbits(64):016x}"
        q, g = by_id[query_id], gold[query_id]
        result = (run_a if run == "A" else run_b)[query_id]
        # Structured citations reveal Run B. Review them only after score lock.
        sources = g.get("citations", [])
        refs = "\n".join(f"{c['document_id']} | {c['article']} | {c.get('source_url', '')}" for c in sources)
        gold_text = "\n\n".join(f"{cid}\n{chunks[cid]['chunk_text']}" for cid in g["gold_context_ids"])
        row = dict.fromkeys(FIELDS, "")
        row.update({"Blind ID": blind_id, "Question": q["question"], "As of Date": q["as_of_date"],
                    "Gold Answer": g["answer"], "Gold Explanation": g["explanation"], "Gold Sources": refs,
                    "Gold Text": gold_text, "Answer": result["answer"]})
        forms.append(row)
        key.append({"blind_id": blind_id, "query_id": query_id, "run": run,
                    "answer_sha256": hashlib.sha256(result["answer"].encode()).hexdigest()})
    if len({r["Blind ID"] for r in forms}) != len(forms):
        raise ValueError("DUPLICATE_BLIND_ID")
    return forms, key


def reconstruct_contexts(root, queries, run_b):
    """Stop at prompt construction, before the Gateway; require original prompt SHA."""
    from generation.prompt_builder import build_controlled_rag_prompt, get_prompt_hash
    from orchestration.rag_pipeline import build_pipeline

    class Captured(Exception):
        pass

    class NoModelGateway:
        config = SimpleNamespace(model="qwen2.5:7b", num_ctx=8192, num_predict=1024)
        def generate(self, *args, **kwargs):
            raise AssertionError("MODEL_CALL_FORBIDDEN")

    pipeline = build_pipeline(precomputed=root / "evaluation/results/precompute/test30_s12_001/reranked.json",
                              generator=NoModelGateway())
    captured = {}
    def capture(payload):
        hashed = get_prompt_hash(build_controlled_rag_prompt(payload))
        expected = run_b[payload.query_id]["retrieval_trace"].get("prompt_sha256")
        if hashed != expected:
            raise ValueError("RECONSTRUCTED_PROMPT_HASH_MISMATCH")
        captured[payload.query_id] = {"prompt_sha256": hashed, "prompt_hash_verified": True,
                                      "payload": payload.model_dump(mode="json")}
        raise Captured()
    pipeline.prompt_builder = capture
    for q in queries:
        try:
            result = pipeline.run(query_id=q["id"], query=q["question"], as_of_date=q["as_of_date"], as_of_date_source="benchmark")
        except Captured:
            continue
        if run_b[q["id"]].get("llm_calls") != 0 or result.record.llm_calls != 0:
            raise ValueError("MISSING_RECONSTRUCTED_CONTEXT")
    return captured


def require_ignored_directory(root, path):
    path = path.resolve()
    # Fail closed for tracked paths and never accidentally publish coordinator material.
    if not path.is_relative_to(root.resolve()):
        raise ValueError("PACKET_PATH_MUST_BE_IGNORED")
    relative = path.relative_to(root.resolve()).as_posix()
    tracked = subprocess.check_output(["git", "ls-files", "--", relative], cwd=root)
    ignored = subprocess.run(["git", "check-ignore", "-q", "--", relative + "/"], cwd=root, check=False)
    if tracked or ignored.returncode != 0:
        raise ValueError("PACKET_PATH_MUST_BE_IGNORED")
    return path


def prepare(root, output, private, *, preparer, independent=False):
    if not isinstance(preparer, str) or not preparer.strip() or type(independent) is not bool:
        raise ValueError("PREPARER_REQUIRED")
    output = require_ignored_directory(root, output)
    private = require_ignored_directory(root, private)
    if private == output or private.is_relative_to(output) or output.is_relative_to(private):
        raise ValueError("PRIVATE_AND_PACKET_PATHS_OVERLAP")
    if output.exists() or (private / "mapping.json").exists():
        raise FileExistsError("REFUSE_OVERWRITE")
    acceptance = verify(root)
    queries = read_json(root / "data/benchmark/queries_test.json")
    gold = {r["id"]: r for r in read_json(root / "data/benchmark/ground_truth.json")}
    selected_gold = [gold[q["id"]] for q in queries]
    if _canonical_sha256({"questions": queries, "test_ground_truth": selected_gold}) != read_json(root / "docs/test_gold_freeze.json")["sha256"]:
        raise ValueError("GOLD_FREEZE_HASH_MISMATCH")
    chunks = {r["chunk_id"]: r for r in map(json.loads, (root / "data/chunking_output/chunks.jsonl").read_text(encoding="utf-8").splitlines())}
    run_a = {r["query_id"]: r for r in map(json.loads, (root / RUN_A / "20261128_zero_shot_qwen25_test30.jsonl").read_text(encoding="utf-8").splitlines())}
    run_b = {r["query_id"]: r["result"] for r in map(json.loads, (root / RUN_B / "results.jsonl").read_text(encoding="utf-8").splitlines())}
    contexts = reconstruct_contexts(root, queries, run_b)
    seed = secrets.randbits(256)
    forms, key = make_forms(queries, gold, chunks, run_a, run_b, seed)
    private.mkdir(parents=True, exist_ok=True)
    coordinator = {"seed": seed, "mapping": key, "preparer": preparer.strip(), "independent_preparer": independent,
                   "contexts": contexts, "structured_citations_b": {
                       qid: row.get("citations", []) for qid, row in run_b.items()}}
    with (private / "mapping.json").open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(coordinator, stream, ensure_ascii=False, indent=2)
    output.mkdir(parents=True)
    target = output / "test30_blind_scoring_v2.csv"
    with target.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, FIELDS, delimiter=";", lineterminator="\n")
        writer.writeheader()
        writer.writerows(forms)
    xlsx = output / "test30_blind_scoring_v2.xlsx"
    write_xlsx(xlsx, [FIELDS, *[[r[f] for f in FIELDS] for r in forms]])
    verify_csv_xlsx(target, xlsx)
    manifest = {"packet_version": "test30.blind_form.v2", "created_at": datetime.now(timezone.utc).isoformat(),
        "git_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
        "preparer": preparer.strip(), "independent_preparer": independent,
        "independence_is_operator_declaration": True,
        "rows": len(forms), "queries": len(queries), "columns": FIELDS,
        "blank_score_fields": SCORE_FIELDS, "answer_text_unchanged": True,
        "gold_freeze_sha256": read_json(root / "docs/test_gold_freeze.json")["sha256"],
        "inputs_sha256": acceptance["checksums"], "csv_sha256": digest(target), "xlsx_sha256": digest(xlsx),
        "csv_xlsx_values_verified": True,
        "seed_storage": "coordinator local only; not committed", "mapping_storage": "coordinator local only; not committed",
        "reconstructed_contexts": len(contexts), "reconstructed_contexts_prompt_sha_verified": len(contexts),
        "model_calls": 0, "official_scoring_complete": False}
    (output / "packet_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", type=Path, default=ROOT / ".local/blind_packets/test30_v2")
    ap.add_argument("--private-dir", type=Path, default=ROOT / ".local/blind_keys/test30_v2")
    ap.add_argument("--preparer", required=True, help="Actual coordinator identity; no implied sign-off")
    ap.add_argument("--independent", action="store_true", help="Operator declaration; requires external review")
    args = ap.parse_args(argv)
    try:
        manifest = prepare(ROOT, args.output, args.private_dir, preparer=args.preparer, independent=args.independent)
        print(json.dumps({"rows": manifest["rows"], "contexts_prompt_hash_verified": manifest["reconstructed_contexts"], "model_calls": 0}))
        return 0
    except (ValueError, KeyError, OSError, TypeError, subprocess.SubprocessError):
        print("PACKET FAILED: check sealed inputs, Gold freeze, context prompt hashes and unused output/private paths.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
