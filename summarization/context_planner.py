"""Conservative byte upper bound, not a claimed measurement of model token usage.

Qwen's byte-level tokenizer cannot emit more ordinary tokens than UTF-8 bytes.
Special-token overhead is reserved separately. Dev 2 must verify the model/tokenizer
assumption before official runs. All prompts, including verification, are checked.
"""
import re

from schemas.models import ContextBatch, ContextPlan, ParsedDocument, SourceRef
from summarization.config import SummaryConfig
from summarization.errors import SummaryError


def token_upper_bound(text: str) -> int:
    return len(text.encode("utf-8"))


def plan_context(doc: ParsedDocument, cfg: SummaryConfig, *, fixed_prompt_bytes: int = 0) -> ContextPlan:
    if fixed_prompt_bytes + cfg.output_tokens + cfg.safety_tokens >= cfg.context_tokens:
        raise SummaryError("DOCUMENT_LIMIT_EXCEEDED")
    limit = min(cfg.batch_bytes, cfg.context_tokens - cfg.output_tokens - cfg.safety_tokens - fixed_prompt_bytes)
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
                part = rest[:end]
                cost = token_upper_bound(part)
                if sources and size + cost > limit:
                    batches.append(ContextBatch(batch_id=f"B{len(batches):04}", sources=sources))
                    sources, size = [], 0
                sources.append(SourceRef(document_id=doc.document_id, paragraph_id=p.paragraph_id,
                                         start=start, end=start + len(part), quote=part))
                start += len(part)
                size += cost
                rest = rest[end:]
        if start != len(p.text):
            raise SummaryError("DOCUMENT_PARSE_FAILED")
    if sources:
        batches.append(ContextBatch(batch_id=f"B{len(batches):04}", sources=sources))
    if sum(token_upper_bound(p.text) for p in doc.paragraphs) <= limit:
        batches = [ContextBatch(batch_id="B0000", sources=[r for b in batches for r in b.sources])]
    n = len(batches)
    # Extract N + inventory N + generation 1 + verify N, reserve repair + reverify N.
    calls = 3 * n + 1 + (1 + n if cfg.max_repair_attempts else 0)
    if calls > cfg.max_llm_calls:
        raise SummaryError("DOCUMENT_LIMIT_EXCEEDED")
    return ContextPlan(path="FAST_PATH" if n == 1 else "LONG_PATH", batches=batches,
                       source_coverage_status="COMPLETE", estimated_calls=calls)
