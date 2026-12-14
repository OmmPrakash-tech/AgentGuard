from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):

    app_name: str = "AgentGuard"
    app_env: str = "development"
    debug: bool = True

    database_url: str = (
        "postgresql+psycopg://agentguard:"
        "agentguard_dev_only@localhost:5432/agentguard"
    )

    execution_api_key: str | None = None
    approver_api_key: str | None = None
    approver_identity: str = "local-admin"
    provider_by_action_type: dict[str, str] = {}

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )


settings = Settings()