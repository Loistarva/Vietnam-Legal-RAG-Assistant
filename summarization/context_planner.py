"""Conservative byte upper bound, not a claimed measurement of model token usage.

Qwen's byte-level tokenizer cannot emit more ordinary tokens than UTF-8 bytes.
Special-token overhead is reserved separately. Dev 2 must verify the model/tokenizer
assumption before official runs. All prompts, including verification, are checked.
"""
import re
import json

from schemas.models import ContextBatch, ContextPlan, ParsedDocument, SourceRef
from summarization.config import SummaryConfig
from summarization.errors import SummaryError


def token_upper_bound(text: str) -> int:
    return len(text.encode("utf-8"))


def source_payload(sources: list[SourceRef], sections: dict[str, str]) -> dict:
    """The exact source envelope used by extraction and independent inventory."""
    return {"sources": [r.model_dump() for r in sources],
            "sections": {r.paragraph_id: sections[r.paragraph_id] for r in sources}}


def plan_context(doc: ParsedDocument, cfg: SummaryConfig, *, fixed_prompt_bytes: int = 0) -> ContextPlan:
    if fixed_prompt_bytes + cfg.output_tokens + cfg.safety_tokens >= cfg.context_tokens:
        raise SummaryError("DOCUMENT_LIMIT_EXCEEDED")
    available = cfg.context_tokens - cfg.output_tokens - cfg.safety_tokens - fixed_prompt_bytes
    full_sources = [SourceRef(document_id=doc.document_id, paragraph_id=p.paragraph_id,
                              start=0, end=len(p.text), quote=p.text) for p in doc.paragraphs]
    sections = {p.paragraph_id: p.section for p in doc.paragraphs}

    def payload_cost(refs):
        return token_upper_bound(json.dumps(source_payload(refs, sections), ensure_ascii=False))

    # Count IDs, offsets, JSON escaping and section labels as well as source text.
    # batch_bytes remains the source-text cap; available caps the serialized envelope.
    fast = payload_cost(full_sources) <= available
    limit = cfg.batch_bytes
    batches: list[ContextBatch] = []
    sources: list[SourceRef] = []
    size = 0
    previous_section = None
    for p in doc.paragraphs:
        if sources and previous_section != p.section:
            batches.append(ContextBatch(batch_id=f"B{len(batches):04}", sources=sources))
            sources, size = [], 0
        previous_section = p.section
        start = 0
        # Split at sentence ends where possible; never drop whitespace/spans. A very
        # long sentence is split by codepoint with original paragraph offsets.
        for sentence in re.findall(r".*?(?:[.!?;](?:\s+|$)|$)", p.text, flags=re.S):
            if not sentence:
                continue
            rest = sentence
            while rest:
                end = len(rest)
                while end and token_upper_bound(rest[:end]) > limit:
                    end = end // 2
                if not end:
                    raise SummaryError("DOCUMENT_LIMIT_EXCEEDED")
                while True:
                    part = rest[:end]
                    cost = token_upper_bound(part)
                    proposed = list(sources)
                    if proposed and proposed[-1].paragraph_id == p.paragraph_id and proposed[-1].end == start:
                        proposed[-1] = proposed[-1].model_copy(update={
                            "end": start + len(part), "quote": proposed[-1].quote + part})
                    else:
                        proposed.append(SourceRef(document_id=doc.document_id, paragraph_id=p.paragraph_id,
                                                  start=start, end=start + len(part), quote=part))
                    if size + cost <= limit and payload_cost(proposed) <= available:
                        break
                    if sources:
                        batches.append(ContextBatch(batch_id=f"B{len(batches):04}", sources=sources))
                        sources, size = [], 0
                    elif end > 1:
                        end //= 2
                    else:
                        raise SummaryError("DOCUMENT_LIMIT_EXCEEDED")
                sources = proposed
                start += len(part)
                size += cost
                rest = rest[end:]
        if start != len(p.text):
            raise SummaryError("DOCUMENT_PARSE_FAILED")
    if sources:
        batches.append(ContextBatch(batch_id=f"B{len(batches):04}", sources=sources))
    if fast:
        batches = [ContextBatch(batch_id="B0000", sources=full_sources)]
    n = len(batches)
    # Extract N + inventory N + generation 1 + verify N, reserve repair + reverify N.
    calls = 3 * n + 1 + (1 + n if cfg.max_repair_attempts else 0)
    if calls > cfg.max_llm_calls:
        raise SummaryError("DOCUMENT_LIMIT_EXCEEDED")
    return ContextPlan(path="FAST_PATH" if fast else "LONG_PATH", batches=batches,
                       source_coverage_status="COMPLETE", estimated_calls=calls)
