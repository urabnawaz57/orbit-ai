from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache

class Settings(BaseSettings):
    APP_NAME: str = "ORBIT Trust Core"
    APP_VERSION: str = "2.0.0"
    ENVIRONMENT: str = "production"
    DEBUG: bool = False # ENTERPRISE FIX: Hardcoded to False

    SUPABASE_URL: str = ""
    SUPABASE_ANON_KEY: str = ""
    SUPABASE_SERVICE_KEY: str = ""
    RESEND_API_KEY: str = ""
    MAIL_FROM: str = "FalcTrust Support <support@falctrust.com>"

    JWT_SECRET: str = "secret"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 60 * 24 * 7

    PAYMENT_PROVIDER: str = "manual"
    MANUAL_BANK_NAME: str = "Meezan Bank"
    MANUAL_BANK_ACCOUNT: str = ""
    MANUAL_BANK_HOLDER: str = ""

    OPENROUTER_API_KEY: str = ""
    OPENROUTER_MODEL: str = "qwen/qwen-2.5-coder-32b-instruct"

    FRONTEND_URL: str = "http://localhost:3000"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", case_sensitive=True, extra="ignore")

@lru_cache()
def get_settings() -> Settings:
    return Settings()

settings = get_settings()
