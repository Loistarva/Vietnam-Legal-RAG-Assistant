"""Dev v2 Negative (BO-04) through the LiteLLM cloud chain, same runner/scoring as the 07/12 Qwen run.

Patches only the service builder of scripts/run_dev_v2_negative_live.py: the official builder pins
litellm_url=None (FR6.3-AC5); this demo measurement routes generation through the proxy instead.
Run with cwd = repo worktree; env LEGAL_RAG_LITELLM_URL / _API_KEY / _CLIENT_CONFIG must be set.
Only supports --metadata-extraction config (the default the 07/12 run used).
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
import scripts.run_dev_v2_negative_live as neg  # noqa: E402
from orchestration.wiring import ServiceSettings, build_ask_service  # noqa: E402
from scripts.run_test_v2_official import METADATA  # noqa: E402


def build_service_via_litellm(args, freeze, stack):
    if freeze["metadata_extraction"] != "config":
        raise ValueError("only --metadata-extraction config is supported here")
    return build_ask_service(ServiceSettings(
        mode="live", cache_enabled=False, regeneration_enabled=True,
        litellm_url=os.environ["LEGAL_RAG_LITELLM_URL"], litellm_api_key=os.environ["LEGAL_RAG_LITELLM_API_KEY"],
        litellm_client_config=os.environ["LEGAL_RAG_LITELLM_CLIENT_CONFIG"],
        metadata_extraction_config=str(METADATA), clarification_catalog=str(args.clarification_catalog),
        elasticsearch_url=args.elasticsearch_url, qdrant_url=args.qdrant_url, qdrant_path=args.qdrant_path,
    ))


neg.build_service = build_service_via_litellm
raise SystemExit(neg.main())
