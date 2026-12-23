
from fastapi import APIRouter, Query

from app.engines.oracle.engine import oracle_engine
from app.engines.oracle.scheduler import get_scheduler_status
from app.engines.oracle.store import event_store


router = APIRouter(
    prefix="/api/v1/oracle",
    tags=["ORACLE - Event Intelligence"],
)


@router.get("/status")
async def oracle_status():

    status = oracle_engine.get_status()

    status["scheduler"] = get_scheduler_status()

    return status


@router.get("/events")
async def get_events(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):

    events = event_store.get_live_events(
        limit=limit,
        offset=offset,
    )

    return {
        "scope": "live",
        "total": event_store.count_live_events(),
        "limit": limit,
        "offset": offset,
        "returned": len(events),
        "events": [
            event.model_dump(mode="json")
            for event in events
        ],
    }


@router.post("/collect")
async def collect_events():
    return await oracle_engine.collect()
