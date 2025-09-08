from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="QL_")

    database_url: str
    redis_url: str
    jwt_secret: str
    jwt_ttl_hours: int = 12
    cookie_secure: bool = False
    ws_tick_seconds: float = 30.0
    ws_send_timeout_seconds: float = 5.0
    # "Try the demo" one-click sign-in; off unless set (local/dev and demo deployments only)
    demo_enabled: bool = False
    # Abuse limits (spec §3). Tests turn rate limits off except where they test them.
    rate_limits_enabled: bool = True
    # Set to the proxy's client-IP header (e.g. "Fly-Client-IP") only behind a trusted proxy.
    client_ip_header: str | None = None
    max_sandboxes: int = 50
    # Built frontend to serve (production image); unset in dev, where Vite serves it.
    static_dir: str | None = None
    public_base_url: str = "http://localhost:5173"
    vapid_public_key: str | None = None
    vapid_private_key: str | None = None
    vapid_subject: str | None = None
    twilio_account_sid: str | None = None
    twilio_auth_token: str | None = None
    twilio_from: str | None = None
