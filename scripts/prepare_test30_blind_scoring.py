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

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evaluation.test_run_freeze import _canonical_sha256  # noqa: E402
from scripts.check_test30_handoff import RUN_A, RUN_B, verify  # noqa: E402

FIELDS = ["Blind ID", "Question", "As of Date", "Gold Answer", "Gold Explanation", "Gold Sources",
          "Gold Text", "Answer", "Citations", "Answer Relevance", "Legal Correctness", "Hallucination",
          "Response Action", "Rationale", "Grader"]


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
        # Display source references uniformly, without evidence_index, run names,
        # raw chunk IDs in answer citations, or prompt/model/transport metadata.
        citations = []
        for citation in result.get("citations", []):
            c = chunks[citation["chunk_id"]]
            citations.append(f"{c.get('document_number') or c['document_id']} | {c.get('article_ref') or c['article_id']} | {c.get('clause_ref') or c['clause_id']}")
        sources = g.get("citations", [])
        refs = "\n".join(f"{c['document_id']} | {c['article']} | {c.get('source_url', '')}" for c in sources)
        gold_text = "\n\n".join(f"{cid}\n{chunks[cid]['chunk_text']}" for cid in g["gold_context_ids"])
        row = dict.fromkeys(FIELDS, "")
        row.update({"Blind ID": blind_id, "Question": q["question"], "As of Date": q["as_of_date"],
                    "Gold Answer": g["answer"], "Gold Explanation": g["explanation"], "Gold Sources": refs,
                    "Gold Text": gold_text, "Answer": result["answer"], "Citations": "\n".join(citations)})
        forms.append(row)
        key.append({"blind_id": blind_id, "query_id": query_id, "run": run,
                    "answer_sha256": hashlib.sha256(result["answer"].encode()).hexdigest()})
    assert len({r["Blind ID"] for r in forms}) == len(forms)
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


def prepare(root, output, private):
    # Coordinator material must remain under the already ignored local .venv.
    private = private.resolve()
    if not private.is_relative_to((root / ".venv").resolve()):
        raise ValueError("PRIVATE_KEY_MUST_BE_UNDER_IGNORED_VENV")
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
    coordinator = {"seed": seed, "mapping": key, "preparer": "Codex AI", "independent_preparer": False,
                   "mapping_known_to_preliminary_scorer": True, "contexts": contexts}
    with (private / "mapping.json").open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(coordinator, stream, ensure_ascii=False, indent=2)
    output.mkdir(parents=True)
    target = output / "test30_blind_scoring_v1.csv"
    with target.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, FIELDS, delimiter=";", lineterminator="\n")
        writer.writeheader()
        writer.writerows(forms)
    # Workbook authoring intermediate stays local, not an extra public artifact.
    (private / "packet_workbook.json").write_text(json.dumps({"headers": FIELDS, "rows": [[r[f] for f in FIELDS] for r in forms]}, ensure_ascii=False), encoding="utf-8")
    manifest = {"packet_version": "test30.blind_form.v1", "created_at": datetime.now(timezone.utc).isoformat(),
        "git_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
        "preparer": "Codex AI", "independent_preparer": False, "preliminary_scorer_knows_mapping": True,
        "rows": len(forms), "queries": len(queries), "blank_score_fields": FIELDS[9:], "answer_text_unchanged": True,
        "gold_freeze_sha256": read_json(root / "docs/test_gold_freeze.json")["sha256"],
        "inputs_sha256": acceptance["checksums"], "csv_sha256": digest(target),
        "seed_storage": "coordinator local only; not committed", "mapping_storage": "coordinator local only; not committed",
        "reconstructed_contexts": len(contexts), "reconstructed_contexts_prompt_sha_verified": len(contexts),
        "model_calls": 0, "official_scoring_complete": False}
    (output / "packet_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", type=Path, default=ROOT / "evaluation/results/test/blind_scoring_test30_v1")
    ap.add_argument("--private-dir", type=Path, default=ROOT / ".venv/test30_blind_private_v1")
    args = ap.parse_args(argv)
    try:
        manifest = prepare(ROOT, args.output, args.private_dir)
        print(json.dumps({"rows": manifest["rows"], "contexts_prompt_hash_verified": manifest["reconstructed_contexts"], "model_calls": 0}))
        return 0
    except (ValueError, KeyError, OSError, TypeError):
        print("PACKET FAILED: check sealed inputs, Gold freeze, context prompt hashes and unused output/private paths.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
