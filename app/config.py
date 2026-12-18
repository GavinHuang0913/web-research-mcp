from pathlib import Path
import os, yaml
from pydantic import BaseModel

class Settings(BaseModel):
    server: dict
    search: dict
    fetch: dict
    browser: dict
    pdf: dict
    cache: dict
    audit: dict
    security: dict

def load_settings():
    path = Path(os.getenv("WEB_RESEARCH_CONFIG", "/opt/web-research-mcp/config/config.yaml"))
    return Settings.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))

settings = load_settings()
