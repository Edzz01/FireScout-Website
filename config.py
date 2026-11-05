
import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

# ============================================================
# LOCAL SQLITE DATABASE
# ============================================================

DATABASE_DIR = os.path.join(BASE_DIR, "database")
os.makedirs(DATABASE_DIR, exist_ok=True)


def _database_uri():
    """
    Use Render PostgreSQL when DATABASE_URL is configured.
    Otherwise, use local SQLite for development.
    """

    url = os.environ.get("DATABASE_URL", "").strip()

    if url:
        # Convert legacy PostgreSQL URL format.
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://"):]

        # Use psycopg 3 as the PostgreSQL driver.
        if url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://"):]

        return url

    # Local development fallback.
    sqlite_path = os.path.join(DATABASE_DIR, "firescout.db")
    return "sqlite:///" + sqlite_path


# ============================================================
# APPLICATION CONFIGURATION
# ============================================================

class Config:

    # Secret key should be configured in Render Environment.
    SECRET_KEY = os.environ.get(
        "SECRET_KEY",
        "firescout_local_development_only"
    )

    # Database connection.
    SQLALCHEMY_DATABASE_URI = _database_uri()

    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # ========================================================
    # DATABASE CONNECTION POOL
    # ========================================================

    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": 300,
        "pool_size": 5,
        "max_overflow": 2,
        "pool_timeout": 30
    }

    # ========================================================
    # SESSION CONFIGURATION
    # ========================================================

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"

    # Render uses HTTPS in production.
    SESSION_COOKIE_SECURE = (
        os.environ.get("RENDER", "").lower() == "true"
        or os.environ.get("FLASK_ENV") == "production"
    )
