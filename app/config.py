"""All settings come from environment variables. Missing secrets stop the app at startup."""
import os


def _flag(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes"}


def _required(name: str, min_len: int = 1) -> str:
    value = os.getenv(name, "")
    if len(value) < min_len:
        raise RuntimeError(f"Environment variable {name} must be set (min {min_len} characters)")
    return value


def _db_url() -> str:
    url = _required("DATABASE_URL")
    # Neon/Render hand out postgres:// URLs; SQLAlchemy needs the psycopg driver named.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


DATABASE_URL = _db_url()
REDIS_URL = _required("REDIS_URL")
JWT_SECRET = _required("JWT_SECRET", 32)
PAYMENT_WEBHOOK_SECRET = _required("PAYMENT_WEBHOOK_SECRET", 8)

EVAL_ENABLED = _flag("ENABLE_EVAL_ACTORS")
RUN_WORKER = _flag("RUN_WORKER")  # run the dispatch worker inside the web process
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
DEMO_PASSWORD = os.getenv("DEMO_PASSWORD", "")  # if set, demo logins are seeded
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "claude-haiku-5-5")

OFFER_TTL_SECONDS = int(os.getenv("OFFER_TTL_SECONDS", "30"))
OFFLINE_AFTER_SECONDS = int(os.getenv("OFFLINE_AFTER_SECONDS", "60"))
DISPATCH_RADIUS_KM = float(os.getenv("DISPATCH_RADIUS_KM", "5"))
REOFFER_AFTER_SECONDS = int(os.getenv("REOFFER_AFTER_SECONDS", "120"))
WEBHOOK_TOLERANCE_SECONDS = int(os.getenv("WEBHOOK_TOLERANCE_SECONDS", "300"))
RATE_LIMIT_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "60"))
