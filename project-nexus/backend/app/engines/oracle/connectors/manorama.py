
import hashlib
import os

from datetime import datetime, timedelta, timezone

import feedparser
import httpx

from app.schemas.oracle.event import OracleEvent
from app.engines.oracle.connectors.news import (
    NEWS_MAX_AGE_HOURS,
    FUTURE_TOLERANCE_MINUTES,
    clean_text,
    parse_date,
    find_kozhikode_location,
)


MANORAMA_KOZHIKODE_FEED = (
    "https://www.manoramaonline.com/"
    "district-news/kozhikode.feeds.rss.xml"
)


class ManoramaNewsConnector:

    source_id = "manorama_kozhikode"
    source_name = "Manorama Online Kozhikode"
    source_type = "news"

    def __init__(self):
        self.last_fetch_stats = {}

    async def fetch_events(self) -> list[OracleEvent]:

        async with httpx.AsyncClient(
            timeout=20,
            follow_redirects=True,
            headers={"User-Agent": "PROJECT-NEXUS/0.1"}
        ) as client:
            response = await client.get(MANORAMA_KOZHIKODE_FEED)
            response.raise_for_status()

        feed = feedparser.parse(response.content)

        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(hours=NEWS_MAX_AGE_HOURS)
        future_limit = now + timedelta(
            minutes=FUTURE_TOLERANCE_MINUTES
        )

        events = []

        stats = {
            "entries_seen": len(feed.entries),
            "accepted": 0,
            "skipped_missing_date": 0,
            "skipped_old": 0,
            "skipped_future": 0,
            "skipped_nonlocal": 0,
        }

        for entry in feed.entries:

            title = clean_text(entry.get("title", ""))

            if not title:
                continue

            published_at = parse_date(entry)

            if published_at is None:
                stats["skipped_missing_date"] += 1
                continue

            if published_at < cutoff:
                stats["skipped_old"] += 1
                continue

            if published_at > future_limit:
                stats["skipped_future"] += 1
                continue

            description = clean_text(entry.get("summary", ""))

            location_match = find_kozhikode_location(
                f"{title} {description}"
            )

            if location_match is None:
                stats["skipped_nonlocal"] += 1
                continue

            location_text, geographic_scope = location_match
            link = entry.get("link", "")

            external_id = (
                entry.get("id")
                or link
                or hashlib.sha256(
                    title.encode("utf-8")
                ).hexdigest()
            )

            event_id = hashlib.sha256(
                f"{self.source_id}:{external_id}".encode()
            ).hexdigest()

            events.append(
                OracleEvent(
                    event_id=event_id,
                    source_id=self.source_id,
                    source_name=self.source_name,
                    source_type=self.source_type,
                    external_id=external_id,
                    title=title,
                    description=description[:1500],
                    event_type="news_update",
                    information_type="reported_information",
                    severity="unknown",
                    confidence=0.5,
                    verification_status="unverified",
                    location_text=location_text,
                    geographic_scope=geographic_scope,
                    published_at=published_at,
                    source_url=link or None,
                    raw_metadata={
                        "feed_url": MANORAMA_KOZHIKODE_FEED,
                        "freshness_window_hours": NEWS_MAX_AGE_HOURS,
                        "geographic_match": location_text,
                        "geographic_validation": "keyword_match",
                    },
                )
            )

        stats["accepted"] = len(events)
        self.last_fetch_stats = stats

        return events
