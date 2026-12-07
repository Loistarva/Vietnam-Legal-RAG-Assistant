import hashlib
import json

import httpx
import pytest

from scripts import measure_cache_latency as cache

pytestmark = pytest.mark.req("NFR2.2-AC1")


def test_nearest_rank():
    values = list(range(20, 0, -1))
    assert cache.percentile(values, 50) == 10
    assert cache.percentile(values, 95) == 19
    assert cache.percentile([8], 95) == 8
    assert cache.percentile([], 50) is None
    with pytest.raises(ValueError):
        cache.percentile(values, 0)


def test_dev30_pass_order_http_error_and_private_report(tmp_path, monkeypatch):
    monkeypatch.setenv("LEGAL_RAG_API_KEY", "mock-private-key")
    manifest = json.loads(cache.MANIFEST.read_text(encoding="utf-8"))
    ids = manifest["question_ids"]
    queries = json.loads((cache.ROOT / manifest["query_file"]).read_text(encoding="utf-8"))
    by_id = {q["id"]: q for q in queries}
    calls = []

    def respond(request):
        body = json.loads(request.content)
        qid = body["query_id"]
        assert request.method == "POST"
        assert str(request.url) == "http://127.0.0.1:8000/api/v1/ask"
        assert request.headers["X-API-Key"] == "mock-private-key"
        assert body == {"query_id": qid, "query": by_id[qid]["question"], "as_of_date": by_id[qid]["as_of_date"]}
        calls.append(qid)
        if len(calls) == 31:
            return httpx.Response(500, json={"error_code": "INTERNAL_ERROR", "message": "private diagnostic"})
        return httpx.Response(200, json={
            "query_id": qid, "session_id": "private-session", "as_of_date": body["as_of_date"],
            "as_of_date_source": "user_input", "status": "ABSTAIN", "grounding_status": "ABSTAIN",
            "abstention_message": "private response", "route": "LEGAL_IN_SCOPE",
            "error_code": "LOW_CONFIDENCE", "disclaimer": "test", "timings": {"total_ms": len(calls)},
        })

    # Binary fractions keep the expected times exact on every platform.
    clock = iter(t for i in range(60) for t in (i, i + (i + 1) / 1024))
    monkeypatch.setattr(cache, "perf_counter", lambda: next(clock))
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert cache.main(["--out", str(tmp_path)], client) == 1
    assert calls == ids * 2
    raw = (tmp_path / "cache_latency.json").read_text(encoding="utf-8")
    report = json.loads(raw)
    assert report["ids"] == ids
    assert report["ids_sha256"] == hashlib.sha256(json.dumps(ids, separators=(",", ":")).encode()).hexdigest()
    assert [r["turn"] for r in report["records"]] == [1] * 30 + [2] * 30
    assert report["records"][30]["error"] == "http_500"
    assert report["records"][30]["error_code"] == "INTERNAL_ERROR"
    assert report["records"][30]["http_status"] == 500
    assert report["records"][0]["session_present"] is True
    assert report["records"][0]["route"] == "LEGAL_IN_SCOPE"
    for i, errors in [(0, 0), (30, 1)]:
        assert report["summary"][f"pass{1 + i // 30}"] == {
            "count": 30, "errors": errors, "p50_ms": (i + 15) * 1000 / 1024,
            "p95_ms": (i + 29) * 1000 / 1024, "max_ms": (i + 30) * 1000 / 1024,
            "server_total_ms_p95": i + 29,
        }
    assert report["summary"]["nfr22_pass"] is False
    for private in ["mock-private-key", "private-session", "private diagnostic", "private response",
                    *(q["question"] for q in queries)]:
        assert private not in raw


@pytest.mark.parametrize(("seconds", "passed"), [(0.199, True), (0.2, False)])
def test_threshold_depends_only_on_second_pass(tmp_path, monkeypatch, seconds, passed):
    monkeypatch.setenv("LEGAL_RAG_API_KEY", "test-key")
    clock = iter([0, 1, 0, seconds])
    monkeypatch.setattr(cache, "perf_counter", lambda: next(clock))
    calls = []

    def respond(request):
        calls.append(request)
        if len(calls) == 1:
            raise httpx.ReadTimeout("private diagnostic")
        return httpx.Response(200, json={
            "query_id": "HN_001", "as_of_date": "2026-10-15", "as_of_date_source": "user_input",
            "status": "SUCCESS", "grounding_status": "NOT_RUN", "route": "NON_LEGAL",
            "answer": "private answer", "disclaimer": "test",
        })

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result = cache.main(["--out", str(tmp_path), "--ids", "HN_001"], client)
    assert result == (0 if passed else 1)
    raw = (tmp_path / "cache_latency.json").read_text(encoding="utf-8")
    report = json.loads(raw)
    assert len(calls) == 2
    assert report["records"][0]["error"] == "ReadTimeout"
    assert report["summary"]["pass1"]["errors"] == 1
    assert report["summary"]["nfr22_pass"] is passed
    assert "private answer" not in raw and "private diagnostic" not in raw


def test_missing_key(monkeypatch, capsys):
    monkeypatch.delenv("LEGAL_RAG_API_KEY", raising=False)
    assert cache.main(["--out", "."]) == 2
    assert "Chưa đặt biến môi trường LEGAL_RAG_API_KEY" in capsys.readouterr().err


def test_interval_waits_before_each_request_outside_the_timer(monkeypatch):
    events = []
    monkeypatch.setattr(cache, "sleep", lambda seconds: events.append(("sleep", seconds)))
    monkeypatch.setattr(cache, "perf_counter", lambda: events.append(("timer", None)) or 0.0)
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(429)))
    args = type("Args", (), {"base_url": "http://api.test/api/v1", "timeout": 5.0, "interval": 3.5})()
    request = cache.AskRequest(query_id="HN_001", query="Câu hỏi?", as_of_date="2026-12-01")
    row, session = cache.post_ask(client, args, "key", 2, request)
    assert events[0] == ("sleep", 3.5) and events[1:] == [("timer", None)] * 2
    assert (row["http_status"], row["error"], session) == (429, "http_429", None)
