
import time

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from app.engines.sentinel.engine import get_sentinel_engine


router = APIRouter(
    prefix="/api/v1/sentinel",
    tags=["SENTINEL"],
)


@router.get("/status")
def get_sentinel_status():

    engine = get_sentinel_engine()

    status = engine.get_status()

    status["database_records"] = (
        engine.store.get_measurement_count()
    )

    status["stream_frames_available"] = (
        engine.frame_sequence > 0
    )

    return status


@router.get("/latest")
def get_latest_measurement():

    engine = get_sentinel_engine()

    records = engine.store.get_recent_measurements(1)

    if not records:
        raise HTTPException(
            status_code=404,
            detail="No SENTINEL measurements available yet.",
        )

    return records[0]


@router.get("/history")
def get_measurement_history(
    limit: int = Query(default=50, ge=1, le=1000)
):

    engine = get_sentinel_engine()

    records = engine.store.get_recent_measurements(limit)

    return {
        "total_returned": len(records),
        "measurements": records,
    }


@router.get("/stream")
def stream_sentinel_video():

    engine = get_sentinel_engine()

    def generate_frames():

        last_sequence = 0

        while True:

            with engine.frame_condition:

                engine.frame_condition.wait_for(
                    lambda: (
                        engine.frame_sequence != last_sequence
                        or engine.status != "RUNNING"
                    ),
                    timeout=10
                )

                frame = engine.latest_frame_jpeg
                sequence = engine.frame_sequence
                status = engine.status

            if frame is not None and sequence != last_sequence:

                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    b"Cache-Control: no-cache\r\n\r\n"
                    + frame
                    + b"\r\n"
                )

                last_sequence = sequence

            elif status != "RUNNING":

                break

    return StreamingResponse(
        generate_frames(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "X-Accel-Buffering": "no",
        }
    )
