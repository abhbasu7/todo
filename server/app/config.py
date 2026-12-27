import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    google_client_id: str
    google_client_secret: str
    github_client_id: str
    github_client_secret: str
    session_secret: str
    base_url: str = "https://todowiz.nanoapp.cc"


def get_settings() -> Settings:
    return Settings(
        database_url=os.environ.get("DATABASE_URL", ""),
        google_client_id=os.environ.get("GOOGLE_CLIENT_ID", ""),
        google_client_secret=os.environ.get("GOOGLE_CLIENT_SECRET", ""),
        github_client_id=os.environ.get("GITHUB_CLIENT_ID", ""),
        github_client_secret=os.environ.get("GITHUB_CLIENT_SECRET", ""),
        session_secret=os.environ.get("SESSION_SECRET", ""),
        base_url=os.environ.get("BASE_URL", "https://todowiz.nanoapp.cc"),
    )
