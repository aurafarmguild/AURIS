
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.city import router as city_router
from app.api.infrastructure import (
    router as infrastructure_router,
    shutdown_infrastructure,
)
from app.api.oracle import router as oracle_router
from app.api.sentinel import router as sentinel_router

from app.engines.oracle.engine import oracle_engine
from app.engines.oracle.scheduler import (
    start_scheduler,
    stop_scheduler,
)

from app.engines.sentinel.engine import get_sentinel_engine


logging.basicConfig(level=logging.INFO)

logger = logging.getLogger("NEXUS")


@asynccontextmanager
async def lifespan(app: FastAPI):

    logger.info("PROJECT NEXUS backend starting...")

    # ORACLE startup
    try:
        logger.info("ORACLE initial collection starting.")

        initial_results = await oracle_engine.collect()

        logger.info(
            "ORACLE initial collection completed: %s",
            initial_results,
        )

    except Exception:
        logger.exception(
            "ORACLE initial collection failed."
        )

    start_scheduler()

    logger.info(
        "ORACLE event intelligence engine initialized."
    )

    # SENTINEL startup
    try:
        sentinel_engine = get_sentinel_engine()

        sentinel_engine.start()

        app.state.sentinel_engine = sentinel_engine

        logger.info(
            "SENTINEL traffic intelligence engine started."
        )

    except Exception:
        logger.exception(
            "SENTINEL startup failed."
        )

    try:
        yield

    finally:

        # Stop SENTINEL
        sentinel_engine = getattr(
            app.state,
            "sentinel_engine",
            None,
        )

        if sentinel_engine:

            logger.info(
                "Stopping SENTINEL traffic intelligence engine."
            )

            sentinel_engine.stop()

        # Stop ORACLE
        stop_scheduler()

        # Stop the INFRASTRUCTURE simulation clock
        shutdown_infrastructure()

        logger.info(
            "PROJECT NEXUS backend shutting down..."
        )


app = FastAPI(
    title="PROJECT NEXUS",
    description="The Nervous System of a City",
    version="0.2.0",
    lifespan=lifespan,
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(city_router)
app.include_router(oracle_router)
app.include_router(sentinel_router)
app.include_router(infrastructure_router)


@app.get("/")
async def root():

    return {
        "project": "PROJECT NEXUS",
        "message": "The Nervous System of a City",
        "status": "operational",
        "version": "0.2.0",
    }


@app.get("/api/v1/health")
async def health_check():

    sentinel_engine = getattr(
        app.state,
        "sentinel_engine",
        None,
    )

    return {
        "status": "healthy",
        "service": "nexus-backend",
        "engines": {
            "oracle": "initialized",
            "sentinel": (
                sentinel_engine.get_status()["status"]
                if sentinel_engine
                else "unavailable"
            ),
            "pulse": "initializing",
            "butterfly": "initializing",
        },
    }
