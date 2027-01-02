from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DATABASE_URL : str
    JWT_SECRET_KEY : str
    JWT_REFRESH_SECRET_KEY : str
    JWT_EMAIL_SECRET_KEY : str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES : int
    REFRESH_TOKEN_EXPIRE_DAYS : int
    EMAIL_TOKEN_EXPIRE_MINUTES : int
    REDIS_HOST : str
    REDIS_PORT : int
    REDIS_DB : int

    # Seconds before a cache/rate-limiter Redis call gives up (connect and each read/write). Not used
    # by Celery's broker connection.
    REDIS_SOCKET_TIMEOUT: float = 1.0

    # Celery uses the same Redis instance on a separate DB index from the cache/rate limiter.
    CELERY_BROKER_DB: int = 1
    # How often the worker's embedded Celery Beat runs the lottery-win expiry sweep.
    LOTTERY_SWEEP_INTERVAL_SECONDS: int = 300
    # How often the worker's embedded Celery Beat moves domain_events into the analytics facts.
    ANALYTICS_ETL_INTERVAL_SECONDS: int = 60
    # Audit events older than this are deleted, by a daily job on the worker's embedded Celery Beat.
    AUDIT_RETENTION_DAYS: int = 90
    AUDIT_PRUNE_INTERVAL_SECONDS: int = 86400
    # How often the worker's embedded Celery Beat marks concerts that are over as completed.
    CONCERT_COMPLETION_INTERVAL_SECONDS: int = 600
    # Demo sites only: when a seeded concert is over, the worker adds its next show. Never turn it on
    # for a real event list.
    DEMO_AUTO_SCHEDULE: bool = False
    DEMO_SCHEDULE_INTERVAL_SECONDS: int = 3600
    # How often the worker's embedded Celery Beat asks PayPal about captures that have no answer yet.
    PAYPAL_RECONCILE_INTERVAL_SECONDS: int = 300
    DATABASE_NAME : str
    DATABASE_USER : str
    DATABASE_PWD : str
    FROM_EMAIL : str
    RESEND_API_KEY : str

    # When true, send_email() prints emails (including tokens) to the console instead of sending.
    # Dev only; never enable in production. Defaults to off so a missing env var fails safe.
    DEBUG: bool = False

    # Level for the app's own loggers (app/config/log_config.py): DEBUG, INFO, WARNING or ERROR.
    LOG_LEVEL: str = "INFO"

    # Public URL of this API, used in links sent by email.
    BASE_URL: str = "http://localhost:8000"

    # Public URL of the frontend, used for PayPal return/cancel URLs.
    FRONTEND_BASE_URL: str = "http://localhost:8080"
    # How long an email invitation to join a company stays valid.
    INVITATION_EXPIRE_DAYS: int = 7

    # Reverse proxies in front of the app that append to X-Forwarded-For (app/cache/rate_limit.py
    # client_ip). 0 = none: the header is ignored and the peer address is used. Too high trusts an
    # entry the client wrote; too low puts every visitor in the proxy's bucket. Measure it per host
    # (docs/deployment.md).
    TRUSTED_PROXY_HOPS: int = 0
    # Requests worked on at once (app/middleware/concurrency_limit.py). Must stay below FastAPI's
    # worker-thread count (40) or a burst can deadlock the threads against the DB pool (bugs.md #38).
    MAX_CONCURRENT_REQUESTS: int = 32
    # How long a request may wait for a slot before it gets 503 server_busy.
    REQUEST_QUEUE_TIMEOUT_SECONDS: float = 10.0

    # Comma-separated origins allowed by CORS, e.g. "https://app.example.com,https://staging.example.com".
    CORS_ORIGINS: str = "http://localhost:8080"

    # --- image storage (app/utils/storage.py). "local" isn't durable on ephemeral hosts; use "s3".
    STORAGE_BACKEND: str = "local"  # "local" | "s3"
    LOCAL_UPLOAD_DIR: str = "uploads"
    LOCAL_UPLOAD_URL_PREFIX: str = "/uploads"

    # S3 or S3-compatible provider; required only when STORAGE_BACKEND=s3.
    S3_BUCKET_NAME: str | None = None
    S3_REGION: str | None = None
    S3_ENDPOINT_URL: str | None = None  # set for S3-compatible providers; unset for AWS
    S3_PUBLIC_URL_BASE: str | None = None  # CDN/custom domain; defaults to the bucket URL
    AWS_ACCESS_KEY_ID: str | None = None  # unset = boto3's default credential chain
    AWS_SECRET_ACCESS_KEY: str | None = None

    PAYPAL_CLIENT_ID: str | None = None
    PAYPAL_CLIENT_SECRET: str | None = None
    PAYPAL_MODE: str | None = None
    PAYPAL_WEBHOOK_ID: str | None = None

    # Enables AI answers on the contact page (POST /inquiries/instant-answer). Unset = feature off.
    ANTHROPIC_API_KEY: str | None = None

    class Config:
        env_file = ".env"

settings = Settings()
