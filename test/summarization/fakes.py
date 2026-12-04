"""Synthetic structured provider; never used by API/official runner."""
import json
from types import SimpleNamespace


class FakeJsonGateway:
    is_mock = True
    model_digest = "synthetic-not-a-live-digest"
    ollama_version = "synthetic"

    def __init__(self, *, defect=None):
        self.config = SimpleNamespace(num_ctx=32768, num_predict=4096, model="synthetic")
        self.tasks = []
        self.defect = defect

    def generate_json(self, prompt, schema, *, before_attempt):
        before_attempt()
        task, serialized = prompt.rsplit("\nTASK ", 1)[1].split("\nDATA\n", 1)
        data = json.loads(serialized)
        self.tasks.append(task)
        if self.defect == "transport":
            raise ConnectionError("PRIVATE SOURCE SHOULD NEVER LEAK")
        if task in {"extract", "inventory"}:
            facts = []
            for i, ref in enumerate(data["sources"]):
                text = ref["quote"]
                if "Buộc" in text or "Chấp nhận" in text:
                    facts.append({"fact_id": f"F{i}", "text": text, "source_refs": [ref],
                                  "assertion_type": "COURT_DECISION", "importance": "CRITICAL"})
            result = {"facts": facts}
            if task == "inventory":
                result["complete"] = self.defect != "incomplete"
        elif task == "generate":
            facts = data.get("ledger", {}).get("facts", [])
            if not facts:
                refs = data.get("sources", [])
                facts = [{"fact_id": "baseline", "text": r["quote"], "source_refs": [r]} for r in refs if "Buộc" in r["quote"]]
            items = [{"item_id": f"S{i}", "text": f["text"], "fact_ids": [f["fact_id"]], "source_refs": f["source_refs"]}
                     for i, f in enumerate(facts)]
            result = {k: {"status": "NOT_STATED", "items": []} for k in ("facts", "legal_issues", "arguments", "court_reasoning")}
            result["decision"] = {"status": "PRESENT", "items": items}
            if self.defect == "number":
                result["decision"]["items"][-1]["text"] += " 9999999"
            if self.defect == "source":
                result["decision"]["items"][-1]["source_refs"][0]["document_id"] = "another-document"
        elif task == "verify":
            items = [i for f in data["summary"].values() for i in f["items"]]
            def covered(ref):
                positions = {pos for source in data["sources"] if source["document_id"] == ref["document_id"]
                             and source["paragraph_id"] == ref["paragraph_id"]
                             for pos in range(source["start"], source["end"])}
                return set(range(ref["start"], ref["end"])) <= positions
            supported = [i["item_id"] for i in items if all(covered(r) for r in i["source_refs"])]
            result = {"complete": self.defect != "incomplete", "supported_item_ids": supported,
                      "covered_fact_ids": [f["fact_id"] for f in data["inventory"]["facts"]], "issues": []}
            if self.defect == "omission":
                result["covered_fact_ids"] = []
        elif task == "repair":
            items = [i for f in data["summary"].values() for i in f["items"]]
            result = {"replacements": []}
            for item in items:
                if item["item_id"] in data["repair_targets"]:
                    item["text"] = item["source_refs"][0]["quote"]
                    result["replacements"].append({"target_id": item["item_id"], "replacement": item})
        elif task == "sections":
            current = "HEADER"
            labels = []
            for p in data["paragraphs"]:
                if "QUYẾT ĐỊNH" in p["text"]:
                    current = "DECISION"
                elif "NHẬN ĐỊNH" in p["text"]:
                    current = "COURT_REASONING"
                labels.append({"paragraph_id": p["paragraph_id"], "section": current})
            result = {"labels": labels}
        else:
            raise AssertionError(task)
        return {"data": result, "input_tokens": None, "output_tokens": None}
