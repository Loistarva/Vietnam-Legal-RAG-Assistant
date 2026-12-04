import json

import httpx

from scripts import measure_clarification_bo04 as bo04



def test_six_conversations_use_each_returned_session_and_reply(tmp_path, monkeypatch):
    monkeypatch.setenv("LEGAL_RAG_API_KEY", "test-key")
    replies = {r["id"]: r["reply"] for r in bo04.read_jsonl("clarification_replies_v1.jsonl")}
    questions = {r["id"]: r for r in bo04.read_jsonl("dev_negative_queries_v2.jsonl")}
    ids = list(replies)
    calls = []

    def respond(request):
        body = json.loads(request.content)
        qid = ids[len(calls) // 2]
        turn = 1 + len(calls) % 2
        calls.append((qid, turn))
        assert str(request.url) == "http://example.test/api/v1/ask"
        assert request.headers["X-API-Key"] == "test-key"
        assert request.extensions["timeout"]["read"] == 23
        assert body["query_id"] == qid
        assert body["as_of_date"] == questions[qid]["as_of_date"]
        data = {
            "query_id": qid, "session_id": f"private-session-{qid}", "as_of_date": body["as_of_date"],
            "as_of_date_source": "user_input", "disclaimer": "test", "route": "LEGAL_IN_SCOPE",
            "timings": {"total_ms": 15},
        }
        if turn == 1:
            assert "session_id" not in body
            assert body["query"] == questions[qid]["question"]
            return httpx.Response(200, json={**data, "status": "NEEDS_CLARIFICATION",
                                  "grounding_status": "NOT_RUN", "clarification": "private clarification"})
        assert body["session_id"] == data["session_id"]
        assert body["query"] == replies[qid]
        if qid == ids[0]:
            # A successful response without Gate PASS does not count toward BO-04.
            return httpx.Response(200, json={**data, "status": "SUCCESS", "route": "NON_LEGAL",
                                  "answer": "private answer", "grounding_status": "NOT_RUN"})
        citation = {"evidence_index": 1, "chunk_id": "c", "document_id": "d", "article_id": "a", "clause_id": "cl"}
        evidence = {**citation, "parent_clause_id": "p", "content": "private evidence", "validity_status": "valid"}
        return httpx.Response(200, json={**data, "status": "SUCCESS", "grounding_status": "PASS",
                              "answer": "private answer", "citations": [citation], "evidence": [evidence]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert bo04.main(["--out", str(tmp_path), "--base-url", "http://example.test/api/v1/",
                          "--timeout", "23"], client) == 0
    assert len(calls) == 12
    raw = (tmp_path / "clarification_bo04.json").read_text(encoding="utf-8")
    report = json.loads(raw)
    assert report["ids"] == ids
    assert report["summary"] == {"turn1_clarify": "6/6", "turn2_success_pass": "5/6", "turn1_clarify_then_turn2_pass": "5/6",
                                 "ids_turn2_failed": ids[:1], "errors": 0}
    assert [(r["id"], r["turn"]) for r in report["records"]] == calls
    assert all(r["session_present"] for r in report["records"])
    for private in ["private", "test-key", *replies.values(), *(questions[qid]["question"] for qid in ids)]:
        assert private not in raw


def test_missing_session_skips_request_and_counts_error(tmp_path, monkeypatch):
    monkeypatch.setenv("LEGAL_RAG_API_KEY", "test-key")
    calls = []

    def respond(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={
            "query_id": "NEG_DEV_019", "as_of_date": "2026-10-15", "as_of_date_source": "user_input",
            "route": "LEGAL_IN_SCOPE", "status": "NEEDS_CLARIFICATION", "grounding_status": "NOT_RUN",
            "clarification": "private clarification", "disclaimer": "test",
        })

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert bo04.main(["--ids", "NEG_DEV_019", "--out", str(tmp_path)], client) == 1
    assert len(calls) == 1
    report = json.loads((tmp_path / "clarification_bo04.json").read_text(encoding="utf-8"))
    assert report["summary"] == {"turn1_clarify": "1/1", "turn2_success_pass": "0/1", "turn1_clarify_then_turn2_pass": "0/1",
                                 "ids_turn2_failed": ["NEG_DEV_019"], "errors": 1}
    skipped = report["records"][1]
    assert skipped["error"] == "no_session_id"
    assert skipped["http_status"] is None and skipped["client_ms"] is None
    assert skipped["session_present"] is False


def test_missing_key(monkeypatch, capsys):
    monkeypatch.delenv("LEGAL_RAG_API_KEY", raising=False)
    assert bo04.main(["--out", "."]) == 2
    assert "Chưa đặt biến môi trường LEGAL_RAG_API_KEY" in capsys.readouterr().err
