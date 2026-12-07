"""Configuración centralizada de la aplicación y carga de SYSTEM_PROMPT.md."""

from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

# Cargar variables desde .env ubicado en la raíz o directorio padre
_CURRENT_DIR = Path(__file__).resolve().parent
_CANDIDATE_ENVS = [
    _CURRENT_DIR.parent / ".env",
    _CURRENT_DIR.parent.parent / ".env",
    Path("/app/.env"),
]
for _env_path in _CANDIDATE_ENVS:
    if _env_path.exists():
        load_dotenv(dotenv_path=_env_path, override=False)
        break


class Settings(BaseSettings):
    """Parámetros de configuración leídos desde variables de entorno."""

    APP_NAME: str = "FerreMax Distribuciones S.A.C. - Cotizador IA"
    APP_VERSION: str = "1.0.0"

    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.8-flash"

    DATABASE_URL: str = ""
    TELEGRAM_BOT_TOKEN: str = ""
    N8N_APPROVAL_WEBHOOK_URL: str = "http://n8n:5678/webhook/aprobacion-manual"

    CONFIDENCE_THRESHOLD: float = 0.85
    IGV_RATE: float = 0.18

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Retorna la instancia cacheada de configuración."""
    return Settings()


def load_system_prompt() -> str:
    """Lee las instrucciones del sistema desde SYSTEM_PROMPT.md."""
    candidates = [
        Path("/app/SYSTEM_PROMPT.md"),
        _CURRENT_DIR.parent / "SYSTEM_PROMPT.md",
        _CURRENT_DIR.parent.parent / "SYSTEM_PROMPT.md",
        Path.cwd() / "SYSTEM_PROMPT.md",
    ]
    for path in candidates:
        if path.exists():
            return path.read_text(encoding="utf-8")
    raise FileNotFoundError(
        "No se encontró SYSTEM_PROMPT.md en las rutas esperadas."
    )


def ahora_lima() -> datetime:
    """Retorna la fecha y hora actual en zona horaria de Perú (UTC-5)."""
    try:
        return datetime.now(ZoneInfo("America/Lima"))
    except ZoneInfoNotFoundError:
        return datetime.now(timezone(timedelta(hours=-5)))
