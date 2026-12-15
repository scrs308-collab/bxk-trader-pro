"""Fixed hosted staging identity and private DB guard; no network calls."""
from urllib.parse import urlsplit

PROJECT = "5a53cdde-cb92-4988-b22a-12d4023854fd"
ENVIRONMENT = "90bed8e4-ad9c-4c35-8174-5b8242e13678"
SERVICE = "e057221b-b547-410e-b4ff-09676e03568e"
DB_HOST = "regime-preview-db.railway.internal"
DB_NAME = "railway"


def hosted_boundary(env, database_url):
    try:
        db = urlsplit(database_url)
        return (
            env.get("RAILWAY_PROJECT_ID") == PROJECT
            and env.get("RAILWAY_ENVIRONMENT_ID") == ENVIRONMENT
            and env.get("RAILWAY_ENVIRONMENT_NAME") == "staging"
            and env.get("RAILWAY_SERVICE_ID") == SERVICE
            and db.scheme in {"postgres", "postgresql", "postgresql+psycopg"}
            and db.hostname == DB_HOST and db.path == "/" + DB_NAME
            and db.port in (None, 5432) and bool(db.username) and bool(db.password)
            and not db.query and not db.fragment
        )
    except (ValueError, TypeError):
        return False
