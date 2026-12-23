
import json
import os
import sqlite3

from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.schemas.oracle.event import OracleEvent


DATABASE_PATH = (
    Path(__file__).resolve().parents[3]
    / "data"
    / "oracle"
    / "events.db"
)

NEWS_MAX_AGE_HOURS = float(
    os.getenv("ORACLE_NEWS_MAX_AGE_HOURS", "24")
)


def to_utc(value):
    if value is None:
        return None

    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(
                value.replace("Z", "+00:00")
            )
        except ValueError:
            return None

    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


class OracleEventStore:

    def __init__(self):
        DATABASE_PATH.parent.mkdir(
            parents=True,
            exist_ok=True
        )
        self.initialize()

    def connect(self):
        connection = sqlite3.connect(DATABASE_PATH)
        connection.row_factory = sqlite3.Row
        return connection

    def initialize(self):
        with self.connect() as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS oracle_events (
                    event_id TEXT PRIMARY KEY,
                    source_id TEXT NOT NULL,
                    external_id TEXT NOT NULL,
                    event_type TEXT,
                    information_type TEXT,
                    verification_status TEXT,
                    published_at TEXT,
                    collected_at TEXT NOT NULL,
                    event_json TEXT NOT NULL,
                    UNIQUE(source_id, external_id)
                )
            """)

    def save_event(self, event: OracleEvent) -> bool:

        payload = event.model_dump_json()

        with self.connect() as connection:
            cursor = connection.execute("""
                INSERT OR IGNORE INTO oracle_events (
                    event_id,
                    source_id,
                    external_id,
                    event_type,
                    information_type,
                    verification_status,
                    published_at,
                    collected_at,
                    event_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                event.event_id,
                event.source_id,
                event.external_id,
                event.event_type,
                event.information_type,
                event.verification_status,
                event.published_at.isoformat()
                if event.published_at else None,
                event.collected_at.isoformat(),
                payload,
            ))

            return cursor.rowcount > 0

    
    @staticmethod
    def is_live_event(event, now=None):

        now = now or datetime.now(timezone.utc)

        # Apply the freshness rule to all news sources.
        if event.source_type == "news":

            published_at = to_utc(event.published_at)

            if published_at is None:
                return False

            return (
                published_at >= now - timedelta(
                    hours=NEWS_MAX_AGE_HOURS
                )
                and published_at <= now + timedelta(minutes=5)
            )

        # Official alerts follow CAP validity rules.
        if event.source_type == "official_alert":

            metadata = event.raw_metadata or {}

            expires_at = to_utc(
                metadata.get("expires_at")
            )

            onset_at = to_utc(
                metadata.get("onset_at")
            )

            if expires_at is None or expires_at < now:
                return False

            if onset_at and onset_at > now:
                return False

            return True

        return False


    def get_live_events(
        self,
        limit: int = 50,
        offset: int = 0
    ):

        with self.connect() as connection:
            rows = connection.execute("""
                SELECT event_json
                FROM oracle_events
                ORDER BY collected_at DESC
            """).fetchall()

        now = datetime.now(timezone.utc)

        live_events = []

        for row in rows:

            event = OracleEvent.model_validate_json(
                row["event_json"]
            )

            if self.is_live_event(event, now):
                live_events.append(event)

        live_events.sort(
            key=lambda event: (
                to_utc(event.published_at)
                or to_utc(event.collected_at)
            ),
            reverse=True,
        )

        return live_events[offset:offset + limit]

    def count_live_events(self):

        with self.connect() as connection:
            rows = connection.execute("""
                SELECT event_json
                FROM oracle_events
            """).fetchall()

        now = datetime.now(timezone.utc)

        count = 0

        for row in rows:
            event = OracleEvent.model_validate_json(
                row["event_json"]
            )

            if self.is_live_event(event, now):
                count += 1

        return count

    def get_events(self, limit: int = 100, offset: int = 0):

        with self.connect() as connection:
            rows = connection.execute("""
                SELECT event_json
                FROM oracle_events
                ORDER BY collected_at DESC
                LIMIT ? OFFSET ?
            """, (limit, offset)).fetchall()

        return [
            OracleEvent.model_validate_json(row["event_json"])
            for row in rows
        ]

    def count_events(self):

        with self.connect() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM oracle_events"
            ).fetchone()

        return row["total"]


event_store = OracleEventStore()
