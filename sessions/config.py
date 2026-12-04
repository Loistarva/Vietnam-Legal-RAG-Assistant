from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, PositiveInt

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "configs" / "sessions.yaml"
# Anchored at the repository root so the API and scripts/purge_expired.py use the same file
# whatever the working directory (the git-ignored /data/runtime/, NFR7.1 retention).
DEFAULT_DB = ROOT / "data" / "runtime" / "sessions.sqlite3"


class SessionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    enabled: bool = True
    backend: Literal["sqlite", "memory"] = "sqlite"
    session_ttl_days: PositiveInt = 30
    log_retention_days: PositiveInt = 30
    max_clarification_rounds: PositiveInt = 2
    title_max_chars: PositiveInt = 80
    max_lookup_ids: PositiveInt = 50


def load_session_config(path: Path = CONFIG_PATH) -> SessionConfig:
    return SessionConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
