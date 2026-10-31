import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

# SQLite cannot create its own folder: without this, a fresh copy of the
# project (for example on Render) fails with "unable to open database file".
DATABASE_DIR = os.path.join(BASE_DIR, "database")
os.makedirs(DATABASE_DIR, exist_ok=True)


def _database_uri():
    """Use DATABASE_URL if the host provides a database, else a local file."""

    url = os.environ.get("DATABASE_URL", "").strip()

    if url:
        # Some hosts hand out "postgres://"; SQLAlchemy needs "postgresql://".
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://"):]
        return url

    return "sqlite:///" + os.path.join(DATABASE_DIR, "firescout.db")


class Config:

    # Set SECRET_KEY in the host's environment variables. The fallback is
    # only for running on your own PC; anyone who knows it can forge a login.
    SECRET_KEY = os.environ.get("SECRET_KEY", "firescout_secret_key")

    SQLALCHEMY_DATABASE_URI = _database_uri()

    SQLALCHEMY_TRACK_MODIFICATIONS = False
