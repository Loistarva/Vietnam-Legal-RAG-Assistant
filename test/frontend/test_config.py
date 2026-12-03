import pytest

from frontend.config import load_config


@pytest.mark.req("IR1.7-AC1")
@pytest.mark.parametrize(
    ("api_url", "local_alias", "expected_local"),
    [
        (" http://127.0.0.1:8012/api/v1/ask ", "http://localhost:8013", "http://127.0.0.1:8012/api/v1/ask"),
        (" ", "http://localhost:8013", "http://localhost:8013"),
        (None, None, "http://127.0.0.1:8000/api/v1/ask"),
    ],
)
def test_local_and_cloud_urls_are_configured_independently(
    monkeypatch, api_url, local_alias, expected_local
):
    for name, value in (
        ("LEGAL_RAG_API_URL", api_url),
        ("LEGAL_RAG_LOCAL_API_URL", local_alias),
    ):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    monkeypatch.delenv("LEGAL_RAG_CLOUD_API_URL", raising=False)

    config = load_config()
    assert config.local_api_url == expected_local
    assert config.cloud_api_url == ""

    monkeypatch.setenv("LEGAL_RAG_CLOUD_API_URL", " https://cloud.example/api/v1/ask ")
    config = load_config()
    assert config.local_api_url == expected_local
    assert config.cloud_api_url == "https://cloud.example/api/v1/ask"
