"""Configurações vindas do ambiente (ou do arquivo .env, que nunca vai para o Git)."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    # extra="ignore": o GitHub Actions injeta dezenas de variáveis (GITHUB_*, RUNNER_*)
    # que não são do app e não podem derrubar a inicialização.
    # env_ignore_empty: "TELEGRAM_TOKEN=" vazio no .env vale como não definido.
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True
    )

    # Desenvolvimento: arquivo SQLite local. Produção: Postgres do Supabase.
    database_url: str = "sqlite:///vagas.db"

    # Bot do Telegram (Etapa 12). SecretStr: o token não aparece em log nem em print.
    # Vazio no .env conta como "não configurado".
    telegram_token: SecretStr | None = None
    telegram_chat_id: str | None = None
    # Segredo que o Telegram manda em cada chamada do webhook (Etapa 14): a função do
    # Supabase só responde quem conhece. Gerar com: python -c "import secrets; print(secrets.token_urlsafe(32))"
    telegram_webhook_secret: SecretStr | None = None

    @property
    def telegram_configurado(self) -> bool:
        return bool(self.telegram_token and self.telegram_token.get_secret_value() and self.telegram_chat_id)


def carregar_config() -> Config:
    return Config()
