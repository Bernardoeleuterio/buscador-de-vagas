"""Configurações vindas do ambiente (ou do arquivo .env, que nunca vai para o Git)."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    # extra="ignore": o GitHub Actions injeta dezenas de variáveis (GITHUB_*, RUNNER_*)
    # que não são do app e não podem derrubar a inicialização.
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Desenvolvimento: arquivo SQLite local. Produção: Postgres do Supabase.
    database_url: str = "sqlite:///vagas.db"


def carregar_config() -> Config:
    return Config()
