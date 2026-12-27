"""Settings. Every value comes from an environment variable (or a local .env file)."""

from functools import cached_property
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://twiggy:twiggy@127.0.0.1:5440/twiggy"
    # Render sets RENDER_EXTERNAL_URL to the site's own address.
    public_url: str = Field(
        default="http://localhost:8000",
        validation_alias=AliasChoices("PUBLIC_URL", "RENDER_EXTERNAL_URL"),
    )
    allowed_origins: str = "http://localhost:6274,http://localhost:5173"
    sim_speed: float = 1.0
    port: int = 8000  # Render sets PORT

    # Genie's model. The fallbacks (comma separated) are used in order when it is out of quota
    # or down. Each has its own free quota: 500 requests a day for 3.5 Flash-Lite, 20 for Flash.
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_fallback_model: str = "gemini-3.1-flash-lite,gemini-3.8-flash"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"

    weather_url: str = "https://api.open-meteo.com/v1/forecast"

    # After a failure, prefer the other model for this long, so users do not wait again.
    model_rest_seconds: float = 30

    @cached_property
    def models(self) -> list[str]:
        names = f"{self.gemini_model},{self.gemini_fallback_model}".split(",")
        return [name.strip() for name in names if name.strip()]

    @cached_property
    def own_mcp_url(self) -> str:
        """Genie runs inside this app, so it reaches /mcp without leaving the machine."""
        return f"http://127.0.0.1:{self.port}/mcp"

    @cached_property
    def async_database_url(self) -> str:
        return to_async_url(self.database_url)

    @cached_property
    def origins(self) -> list[str]:
        listed = [o.strip() for o in self.allowed_origins.split(",") if o.strip()]
        return [*listed, self.public_url]

    @cached_property
    def hosts(self) -> list[str]:
        """Host headers /mcp accepts. Localhost stays because Genie calls our own /mcp."""
        return [urlsplit(self.public_url).netloc, "127.0.0.1:*", "localhost:*"]


def to_async_url(url: str) -> str:
    """Turn a normal Postgres URL into one for asyncpg.

    Hosts such as Neon hand out `postgresql://...?sslmode=require&channel_binding=require`.
    asyncpg calls the first option `ssl` and does not know the second.
    """
    parts = urlsplit(url)
    options = dict(parse_qsl(parts.query))
    options.pop("channel_binding", None)
    if "sslmode" in options:
        options["ssl"] = options.pop("sslmode")
    return urlunsplit(("postgresql+asyncpg", *parts[1:3], urlencode(options), ""))


settings = Settings()
