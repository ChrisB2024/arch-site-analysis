"""Configuration comes only from the environment (spec S7). Secrets are SecretStr so they
never print in logs or tracebacks."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: SecretStr  # app_api role: no DDL (spec §10.3)
    s3_endpoint_url: str
    s3_bucket: str
    s3_access_key: SecretStr  # read-only on the bucket (spec §10.3)
    s3_secret_key: SecretStr
    s3_region: str = "us-east-1"
    # The data snapshot, mounted read-only. Its coverage region decides where a project
    # may be drawn (spec §5.2).
    snapshot_dir: Path

    # Signs email-verification and password-reset links. Rotating it voids pending links
    # only: sessions are random tokens in the database and don't depend on it.
    auth_secret: SecretStr = Field(min_length=32)
    # The one browser origin allowed to send writes (CSRF, spec §10.1 B1), and the base
    # of the links we email.
    web_origin: str = "http://localhost:3000"
    cookie_secure: bool = True
    # "console" prints links instead of sending mail: local development only (§16-25).
    mail_mode: Literal["none", "console"] = "none"
    # Local testing only, until a mail provider exists (§16-25): a new account is marked
    # verified at sign-up, so nobody has to fish a link out of the log. Never set this
    # where strangers can sign up: it lets anyone claim any email address.
    skip_email_verification: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from env
