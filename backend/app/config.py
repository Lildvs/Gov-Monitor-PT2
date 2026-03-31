from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    postgres_user: str = "govdash"
    postgres_password: str = ""
    postgres_db: str = "govdashboard"
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    redis_url: str = "redis://localhost:6379/0"
    redis_password: str = ""
    openstates_api_key: str = ""
    congress_api_key: str = ""
    legiscan_api_key: str = ""
    regulations_gov_api_key: str = ""
    courtlistener_token: str = ""
    sam_gov_api_key: str = ""

    @property
    def database_url(self) -> str:
        return f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"

    @property
    def sync_database_url(self) -> str:
        return f"postgresql://{self.postgres_user}:{self.postgres_password}@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()
