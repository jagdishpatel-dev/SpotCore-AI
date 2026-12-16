from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    census_api_key: str = ""
    google_geocoding_api_key: str = ""
    nominatim_user_agent: str = "SpotCoreAI/1.0 (contact@example.com)"
    overpass_user_agent: str = "SpotCoreAI/1.0 (site-analysis; contact@example.com)"
    overpass_referer: str = "http://127.0.0.1:5173/"
    overpass_url: str = "https://overpass.kumi.systems/api/interpreter"
    overpass_radius_m: int = 500
    census_year: str = "2022"
    use_mock_on_failure: bool = True

    photon_suggest_url: str = "https://photon.komoot.io/api"
    # Optional bias for NYC metro suggestions: minLon,minLat,maxLon,maxLat (set empty to disable)
    address_suggest_bbox: str = "-74.35,40.49,-73.70,40.93"
    address_suggest_cache_max: int = 200
    address_suggest_min_chars: int = 3

    # LLM Configuration for Intelligence Layer (OpenRouter — OpenAI-compatible, free-tier models only)
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    ai_model: str = "openrouter/free"
    # Per-request bounds so a stalled free-tier provider fails fast and
    # _chat_completion can fail over to the next model (SDK default is 600s x 2 retries).
    llm_timeout_s: float = 45.0
    llm_max_retries: int = 1

    embedding_model: str = "nvidia/llama-nemotron-embed-vl-1b-v2:free"

    # --- Persistence -------------------------------------------------------
    # Both stores are optional: with the URLs unset the API behaves exactly as
    # before (anonymous, stateless analysis). Postgres holds relational identity
    # data (users, refresh tokens); MongoDB holds document data (reports, cache,
    # audit log) whose shape follows the analysis response as it evolves.
    database_url: str = ""  # e.g. postgresql+asyncpg://spotcore:spotcore@localhost:5432/spotcore
    mongodb_url: str = ""  # e.g. mongodb://localhost:27017
    mongodb_db: str = "spotcore"

    # --- Auth --------------------------------------------------------------
    jwt_secret: str = ""  # required (>= 32 chars) to enable auth
    jwt_issuer: str = "spotcore-ai"
    access_token_ttl_min: int = 15
    refresh_token_ttl_days: int = 14
    admin_emails: str = ""  # comma-separated; these emails get role=admin on registration
    trust_proxy_headers: bool = False  # honor X-Forwarded-For for rate limiting (only behind a trusted proxy)
    cors_origins: str = "*"  # comma-separated; credentials are only allowed for explicit origins

    # --- Reports / cache ---------------------------------------------------
    analysis_cache_ttl_s: int = 6 * 3600
    share_link_ttl_days: int = 7

    # --- Rate limits (per user id, else per client IP) ---------------------
    rate_limit_login_per_5min: int = 10
    rate_limit_register_per_hour: int = 10
    rate_limit_analyze_per_hour: int = 60

    @property
    def postgres_enabled(self) -> bool:
        return bool(self.database_url)

    @property
    def mongo_enabled(self) -> bool:
        return bool(self.mongodb_url)

    @property
    def auth_enabled(self) -> bool:
        return self.postgres_enabled and len(self.jwt_secret) >= 32

    @property
    def admin_email_set(self) -> set[str]:
        return {e.strip().lower() for e in self.admin_emails.split(",") if e.strip()}

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()] or ["*"]


settings = Settings()
