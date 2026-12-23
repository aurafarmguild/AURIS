from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel, Field


class OracleEvent(BaseModel):
    event_id: str
    source_id: str
    source_name: str
    source_type: str

    external_id: str
    title: str
    description: Optional[str] = None

    event_type: str = "unknown"
    information_type: str = "reported_information"

    severity: str = "unknown"
    confidence: float = 0.5
    verification_status: str = "unverified"

    location_text: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    geographic_scope: str = "unknown"

    published_at: Optional[datetime] = None
    collected_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    source_url: Optional[str] = None
    raw_metadata: dict[str, Any] = Field(default_factory=dict)