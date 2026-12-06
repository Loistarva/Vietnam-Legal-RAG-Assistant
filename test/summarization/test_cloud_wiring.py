"""Summary-only configuration and factory selection, without live inference."""
import os
from types import SimpleNamespace

import pytest

from model_gateway.summary_cloud import SummaryCloudGateway, build_summary_cloud_gateway
from orchestration.summarization_service import build_summarization_service
from summarization.config import SummaryConfig, load_config, summary_environment

pytestmark = pytest.mark.req("FR10.7")
ENV = {"CLOUD_LLM_BASE_URL": "https://provider.invalid/v1", "CLOUD_LLM_API_KEY": "synthetic-secret",
       "CLOUD_LLM_MODEL": "chosen-model"}


def test_dotenv_is_summary_local_and_process_env_wins(tmp_path):
    path = tmp_path / ".env"
    path.write_text("CLOUD_LLM_MODEL=from-file\nCLOUD_LLM_API_KEY='literal-${NOT_EXPANDED}'\n", encoding="utf-8")
    previous = dict(os.environ)
    env = summary_environment({"CLOUD_LLM_MODEL": "from-process"}, env_file=path)
    assert env["CLOUD_LLM_MODEL"] == "from-process"
    assert env["CLOUD_LLM_API_KEY"] == "literal-${NOT_EXPANDED}"
    assert dict(os.environ) == previous


def test_factory_selects_cloud_only_for_summary(monkeypatch):
    monkeypatch.setattr("summarization.config.summary_environment", lambda: ENV)
    def no_ollama(*args, **kwargs):
        pytest.fail("cloud summary must not construct Ollama")
    monkeypatch.setattr("model_gateway.llm_gateway.QwenGateway", no_ollama)
    service = build_summarization_service()
    assert isinstance(service.gateway, SummaryCloudGateway)
    assert service.gateway.config.model == ENV["CLOUD_LLM_MODEL"]
    # Q&A selection still reads its own settings, without a cloud override.
    from orchestration.wiring import ServiceSettings
    assert ServiceSettings.from_env(ENV) == ServiceSettings.from_env({})


def test_factory_keeps_existing_local_gateway_when_cloud_is_unset(monkeypatch):
    monkeypatch.setattr("summarization.config.summary_environment", lambda: {})
    from model_gateway.llm_gateway import QwenGatewayConfig
    local = SimpleNamespace(config=QwenGatewayConfig())
    monkeypatch.setattr("model_gateway.llm_gateway.QwenGateway", lambda path: local)
    service = build_summarization_service()
    assert service.gateway is local
    assert local.config.num_ctx == 32768 and local.config.num_predict == 4096


@pytest.mark.parametrize("env", [{"CLOUD_LLM_API_KEY": "synthetic"},
    {**ENV, "CLOUD_LLM_API_KEY": ""}, {**ENV, "CLOUD_LLM_JSON_MODE": "invalid"},
    {**ENV, "CLOUD_LLM_MAX_RETRIES": "3"}, {**ENV, "CLOUD_LLM_TIMEOUT_SECONDS": "nan"}])
def test_incomplete_or_invalid_cloud_config_does_not_fall_back(env):
    with pytest.raises(ValueError):
        build_summary_cloud_gateway(env, SummaryConfig())


def test_batch_override_is_explicit_and_default_yaml_unchanged():
    assert load_config(env={}).batch_bytes == 3500
    cfg = load_config(env={"SUMMARIZATION_MAX_BATCH_TOKENS": "24000", "SUMMARIZATION_CONTEXT_TOKENS": "131072"})
    assert cfg.batch_bytes == 24000 and cfg.context_tokens == 131072
    assert load_config(env={}).context_tokens == 32768


@pytest.mark.parametrize("value", ["oops", "-1", "0"])
def test_invalid_batch_override_is_rejected(value):
    with pytest.raises(ValueError):
        load_config(env={"SUMMARIZATION_MAX_BATCH_TOKENS": value})
