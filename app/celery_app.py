from celery import Celery

from app.config.log_config import configure_logging
from app.config.settings import settings

configure_logging()

# Same Redis instance as the cache, on a separate DB index (CELERY_BROKER_DB).
_redis_url = f"redis://{settings.REDIS_HOST}:{settings.REDIS_PORT}/{settings.CELERY_BROKER_DB}"

celery_app = Celery(
    "i_dolly",
    broker=_redis_url,
    backend=_redis_url,
    include=["app.tasks.example", "app.tasks.lottery", "app.tasks.email", "app.tasks.maintenance", "app.tasks.analytics"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    # Run by the Beat scheduler embedded in the worker (`celery worker -B`, see the Dockerfile):
    # there is one worker, so there is one scheduler. A second one would only run the sweep twice,
    # which is harmless (it skips locked rows and only acts on tickets still pending payment).
    beat_schedule={
        "expire-unpaid-lottery-wins": {
            "task": "app.tasks.maintenance.expire_unpaid_lottery_wins",
            "schedule": float(settings.LOTTERY_SWEEP_INTERVAL_SECONDS),
        },
        "analytics-etl": {
            "task": "app.tasks.analytics.run_etl",
            "schedule": float(settings.ANALYTICS_ETL_INTERVAL_SECONDS),
        },
        "prune-audit-events": {
            "task": "app.tasks.maintenance.prune_audit_events",
            "schedule": float(settings.AUDIT_PRUNE_INTERVAL_SECONDS),
        },
        "complete-past-concerts": {
            "task": "app.tasks.maintenance.complete_past_concerts",
            "schedule": float(settings.CONCERT_COMPLETION_INTERVAL_SECONDS),
        },
        "reconcile-paypal-payments": {
            "task": "app.tasks.maintenance.reconcile_paypal_payments",
            "schedule": float(settings.PAYPAL_RECONCILE_INTERVAL_SECONDS),
        },
        # Does nothing unless DEMO_AUTO_SCHEDULE is on.
        "schedule-demo-shows": {
            "task": "app.tasks.maintenance.schedule_demo_shows",
            "schedule": float(settings.DEMO_SCHEDULE_INTERVAL_SECONDS),
        },
    },
)
