from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path

class Settings(BaseSettings):
    app_name: str = "DocuMind AI"
    app_env: str = "development"
    app_debug: bool = False
    database_url: str = "sqlite:///./documind_dev.db"
    jwt_secret_key: str = ""
    jwt_access_token_expire_minutes: int = 30
    redis_url: str = "redis://localhost:6379/0"
    llm_provider: str = "disabled"
    llm_api_key: str = ""
    llm_model: str = ""
    upload_dir: str = "./storage/uploads"
    max_upload_size_mb: int = 20
    vector_db_path: str = "./storage/vector_db"
    ocr_language: str = "eng"
    frontend_url: str = "http://localhost:5173"
    model_config = SettingsConfigDict(env_file=".env", case_sensitive=False, extra="ignore")

settings = Settings()
Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
Path(settings.vector_db_path).mkdir(parents=True, exist_ok=True)
if not settings.jwt_secret_key:
    import secrets
    settings.jwt_secret_key = secrets.token_urlsafe(48)
