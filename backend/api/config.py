from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent

load_dotenv(BACKEND_DIR / ".env")
load_dotenv(REPO_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    db_server: str = os.getenv("DB_SERVER", r"DESKTOP-10AUGS1\SQLEXPRESS")
    db_name: str = os.getenv("DB_NAME", "MEyeProDB")
    db_driver: str = os.getenv("DB_DRIVER", "ODBC Driver 17 for SQL Server")
    db_trusted_connection: str = os.getenv("DB_TRUSTED_CONNECTION", "yes")
    db_trust_server_certificate: str = os.getenv("DB_TRUST_SERVER_CERTIFICATE", "yes")
    db_user: str = os.getenv("DB_USER", "")
    db_password: str = os.getenv("DB_PASSWORD", "")
    database_url_override: str = os.getenv("DATABASE_URL", "")

    jwt_secret_key: str = os.getenv("JWT_SECRET_KEY", "meyepro-local-dev-secret-key-2026")
    jwt_algorithm: str = os.getenv("JWT_ALGORITHM", "HS256")
    jwt_expire_minutes: int = int(os.getenv("JWT_EXPIRE_MINUTES", "1440"))

    @property
    def odbc_connection_string(self) -> str:
        parts = [
            f"DRIVER={{{self.db_driver}}}",
            f"SERVER={self.db_server}",
            f"DATABASE={self.db_name}",
            f"TrustServerCertificate={self.db_trust_server_certificate}",
        ]
        if self.db_trusted_connection.lower() in {"yes", "true", "1"} and not self.db_user:
            parts.append("Trusted_Connection=yes")
        else:
            parts.append(f"UID={self.db_user}")
            parts.append(f"PWD={self.db_password}")
        return ";".join(parts) + ";"

    @property
    def sqlalchemy_url(self) -> str:
        if self.database_url_override.strip():
            return self.database_url_override.strip()
        return f"mssql+pyodbc:///?odbc_connect={quote_plus(self.odbc_connection_string)}"


settings = Settings()
