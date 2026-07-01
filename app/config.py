from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    database_url: str
    redis_url: str
    idempotency_key_ttl_seconds: int

    class Config:
        env_file = ".env"

settings = Settings()