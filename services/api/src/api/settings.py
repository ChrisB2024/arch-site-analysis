"""Configuration comes only from the environment (spec S7). Secrets are SecretStr so they
never print in logs or tracebacks."""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: SecretStr  # app_api role: no DDL (spec §10.3)
    redis_url: SecretStr
    s3_endpoint_url: str
    s3_bucket: str
    s3_access_key: SecretStr  # read-only on the bucket (spec §10.3)
    s3_secret_key: SecretStr
    s3_region: str = "us-east-1"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from env
