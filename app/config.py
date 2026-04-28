import os
from dotenv import load_dotenv

load_dotenv()


def _getBool(name, default):
    value = os.getenv(name)
    if value is None:
        return default
    value = value.strip().lower()
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    raise RuntimeError(f"Invalid boolean environment variable {name}={value!r}; expected true/false")


def _getInt(name, default, minimum=None, maximum=None, aliases=None):
    raw = None
    for key in [name] + list(aliases or []):
        raw = os.getenv(key)
        if raw is not None:
            name = key
            break
    if raw is None or raw == "":
        value = default
    else:
        try:
            value = int(raw)
        except ValueError as exc:
            raise RuntimeError(f"Invalid integer environment variable {name}={raw!r}") from exc
    if minimum is not None:
        value = max(minimum, value)
    if maximum is not None:
        value = min(maximum, value)
    return value


def _getFloat(name, default, minimum=None, maximum=None):
    raw = os.getenv(name)
    if raw is None or raw == "":
        value = default
    else:
        try:
            value = float(raw)
        except ValueError as exc:
            raise RuntimeError(f"Invalid float environment variable {name}={raw!r}") from exc
    if minimum is not None:
        value = max(minimum, value)
    if maximum is not None:
        value = min(maximum, value)
    return value

ENVIRONMENT = (
    os.getenv("ENVIRONMENT")
    or os.getenv("APP_ENV")
    or os.getenv("ENV")
    or "development"
).lower()
IS_PRODUCTION = ENVIRONMENT in ("production", "prod")

# LINE Messaging API
LINE_CHANNEL_SECRET = os.getenv("Channel_Secret", "")
LINE_CHANNEL_ACCESS_TOKEN = os.getenv("Channel_Access_Token", "")

# OpenAI
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
MODEL = os.getenv("MODEL", "gpt-5.4-nano")
AI_TOOL_CALLING_ENABLED = _getBool("AI_TOOL_CALLING_ENABLED", False)
AI_TOOL_MAX_CALLS = _getInt("AI_TOOL_MAX_CALLS", 2)

# SQLite
DATABASE_PATH = os.getenv("DATABASE_PATH", "./data/twse_bot.db")

# 管理員控制：是否啟用主動推播
ENABLE_PUSH = _getBool("ENABLE_PUSH", True)
ENABLE_SCHEDULER = _getBool("ENABLE_SCHEDULER", True)

# Server
PORT = _getInt("PORT", 8000, aliases=["port"])
RELOAD = _getBool("RELOAD", False)
PUBLIC_BASE_URL = (
    os.getenv("PUBLIC_BASE_URL")
    or os.getenv("BASE_URL")
    or os.getenv("Webhook_url", "").removesuffix("/callback")
).rstrip("/")

# Data retention
FEATURE_RETENTION_DAYS = _getInt("FEATURE_RETENTION_DAYS", 400, minimum=30)
RECOMMENDATION_RETENTION_DAYS = _getInt("RECOMMENDATION_RETENTION_DAYS", 180, minimum=30)
PUSH_LOG_RETENTION_DAYS = _getInt("PUSH_LOG_RETENTION_DAYS", 90, minimum=7)
AI_SESSION_RETENTION_DAYS = _getInt("AI_SESSION_RETENTION_DAYS", 7, minimum=1)
CHAT_SESSION_RETENTION_DAYS = _getInt("CHAT_SESSION_RETENTION_DAYS", 30, minimum=7)

# Historical backfill runs in the background in every environment.
HISTORICAL_BACKFILL_ENABLED = _getBool("HISTORICAL_BACKFILL_ENABLED", True)
HISTORICAL_BACKFILL_TARGET_DAYS = _getInt("HISTORICAL_BACKFILL_TARGET_DAYS", 260, minimum=60)
HISTORICAL_BACKFILL_BATCH_SIZE = _getInt("HISTORICAL_BACKFILL_BATCH_SIZE", 3, minimum=1)
HISTORICAL_BACKFILL_INTERVAL_MINUTES = _getInt("HISTORICAL_BACKFILL_INTERVAL_MINUTES", 15, minimum=1)
HISTORICAL_BACKFILL_UNIVERSE_LIMIT = _getInt("HISTORICAL_BACKFILL_UNIVERSE_LIMIT", 800, minimum=10)
HISTORICAL_BACKFILL_SLEEP_SECONDS = _getFloat("HISTORICAL_BACKFILL_SLEEP_SECONDS", 1.0, minimum=0.0)
MARKET_BASELINE_MIN_SYMBOLS = _getInt("MARKET_BASELINE_MIN_SYMBOLS", 1000, minimum=100)
TECHNICAL_COVERAGE_ENABLED = _getBool("TECHNICAL_COVERAGE_ENABLED", True)
TECHNICAL_COVERAGE_BATCH_SIZE = _getInt("TECHNICAL_COVERAGE_BATCH_SIZE", 20, minimum=1)
TECHNICAL_COVERAGE_INTERVAL_MINUTES = _getInt("TECHNICAL_COVERAGE_INTERVAL_MINUTES", 30, minimum=5)
TECHNICAL_COVERAGE_SLEEP_SECONDS = _getFloat("TECHNICAL_COVERAGE_SLEEP_SECONDS", 0.5, minimum=0.0)

# Optional FinMind enrichment
FINMIND_CASHFLOW_ENABLED = _getBool("FINMIND_CASHFLOW_ENABLED", True)
FINMIND_API_URL = os.getenv("FINMIND_API_URL", "https://api.finmindtrade.com/api/v3/data")
FINMIND_USER_ID = os.getenv("FINMIND_USER_ID", "")
FINMIND_PASSWORD = os.getenv("FINMIND_PASSWORD", "")
CASHFLOW_COVERAGE_ENABLED = _getBool("CASHFLOW_COVERAGE_ENABLED", True)
CASHFLOW_COVERAGE_BATCH_SIZE = _getInt("CASHFLOW_COVERAGE_BATCH_SIZE", 5, minimum=1)
CASHFLOW_COVERAGE_INTERVAL_MINUTES = _getInt("CASHFLOW_COVERAGE_INTERVAL_MINUTES", 60, minimum=15)
CASHFLOW_COVERAGE_SLEEP_SECONDS = _getFloat("CASHFLOW_COVERAGE_SLEEP_SECONDS", 1.0, minimum=0.0)

# Optional public OSINT enrichment from MOPS material information.
MOPS_MATERIAL_ENABLED = _getBool("MOPS_MATERIAL_ENABLED", True)
MOPS_MATERIAL_MONTHS = _getInt("MOPS_MATERIAL_MONTHS", 2, minimum=1, maximum=12)
MOPS_MATERIAL_LIMIT = _getInt("MOPS_MATERIAL_LIMIT", 3, minimum=1, maximum=10)
MOPS_MATERIAL_CACHE_TTL_SECONDS = _getInt("MOPS_MATERIAL_CACHE_TTL_SECONDS", 21600, minimum=300)


def validateRequiredConfig():
    if not IS_PRODUCTION:
        return

    required = {
        "Channel_Secret": LINE_CHANNEL_SECRET,
        "Channel_Access_Token": LINE_CHANNEL_ACCESS_TOKEN,
        "OPENAI_API_KEY": OPENAI_API_KEY,
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        names = ", ".join(missing)
        raise RuntimeError(f"Production config missing required environment variables: {names}")
