
import logging
import os

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.engines.oracle.engine import oracle_engine


logger = logging.getLogger("ORACLE.scheduler")

COLLECTION_INTERVAL_MINUTES = int(
    os.getenv("ORACLE_COLLECTION_INTERVAL_MINUTES", "5")
)

if COLLECTION_INTERVAL_MINUTES < 1:
    raise ValueError(
        "ORACLE_COLLECTION_INTERVAL_MINUTES must be at least 1"
    )


scheduler = AsyncIOScheduler(timezone="UTC")


async def run_scheduled_collection():

    logger.info("ORACLE scheduled collection started.")

    try:
        results = await oracle_engine.collect()

        logger.info(
            "ORACLE scheduled collection completed: %s",
            results,
        )

    except Exception:
        logger.exception(
            "ORACLE scheduled collection failed."
        )


def start_scheduler():

    if scheduler.running:
        logger.warning("ORACLE scheduler is already running.")
        return

    scheduler.add_job(
        run_scheduled_collection,
        trigger="interval",
        minutes=COLLECTION_INTERVAL_MINUTES,
        id="oracle_collection_job",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=60,
    )

    scheduler.start()

    logger.info(
        "ORACLE scheduler started. Collection interval: %s minutes.",
        COLLECTION_INTERVAL_MINUTES,
    )


def stop_scheduler():

    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("ORACLE scheduler stopped.")


def get_scheduler_status():

    job = scheduler.get_job("oracle_collection_job")

    next_run = None

    if scheduler.running and job is not None:
        next_run_time = getattr(job, "next_run_time", None)

        if next_run_time is not None:
            next_run = next_run_time.isoformat()

    return {
        "running": scheduler.running,
        "interval_minutes": COLLECTION_INTERVAL_MINUTES,
        "job_id": "oracle_collection_job",
        "next_collection_at": next_run,
    }
