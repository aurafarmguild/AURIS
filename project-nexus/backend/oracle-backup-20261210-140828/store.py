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


def normalize_cap_sent(value):
    parsed = to_utc(value)
    if parsed is None:
        raise ValueError("CAP sent must be a valid ISO-8601 timestamp")
    return parsed.isoformat()


class OracleEventStore:

    def __init__(self):
        DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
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

            connection.execute("""
                CREATE TABLE IF NOT EXISTS oracle_cap_messages (
                    source_id TEXT NOT NULL,
                    sender TEXT NOT NULL,
                    identifier TEXT NOT NULL,
                    sent TEXT NOT NULL,
                    message_type TEXT NOT NULL,
                    status TEXT,
                    references_json TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    PRIMARY KEY (source_id, sender, identifier, sent)
                )
            """)

            connection.execute("""
                CREATE TABLE IF NOT EXISTS oracle_cap_alert_state (
                    source_id TEXT NOT NULL,
                    sender TEXT NOT NULL,
                    identifier TEXT NOT NULL,
                    lifecycle_state TEXT NOT NULL,
                    superseded_by_sender TEXT,
                    superseded_by_identifier TEXT,
                    updated_at TEXT NOT NULL,
                    last_message_sent TEXT,
                    PRIMARY KEY (source_id, sender, identifier)
                )
            """)

            # Safe migration for databases created before timestamp ordering.
            columns = {
                row["name"]
                for row in connection.execute(
                    "PRAGMA table_info(oracle_cap_alert_state)"
                ).fetchall()
            }
            if "last_message_sent" not in columns:
                connection.execute("""
                    ALTER TABLE oracle_cap_alert_state
                    ADD COLUMN last_message_sent TEXT
                """)

            connection.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_oracle_cap_messages_identifier
                ON oracle_cap_messages (source_id, identifier)
            """)

    # ---------------------------------------------------------
    # EVENT STORAGE
    # ---------------------------------------------------------

    def save_event(self, event: OracleEvent) -> bool:
        payload = event.model_dump()
        metadata = payload.get("raw_metadata") or {}

        sender = metadata.get("cap_sender")
        identifier = metadata.get("cap_identifier")

        if sender and identifier:
            with self.connect() as connection:
                state = connection.execute("""
                    SELECT lifecycle_state
                    FROM oracle_cap_alert_state
                    WHERE source_id = ? AND sender = ? AND identifier = ?
                """, (event.source_id, sender, identifier)).fetchone()

            if state:
                metadata["lifecycle_state"] = state["lifecycle_state"]
                payload["raw_metadata"] = metadata

        serialized_payload = json.dumps(
            payload,
            ensure_ascii=False,
            default=lambda value: (
                value.isoformat() if isinstance(value, datetime) else str(value)
            ),
        )

        with self.connect() as connection:
            cursor = connection.execute("""
                INSERT OR IGNORE INTO oracle_events (
                    event_id, source_id, external_id, event_type,
                    information_type, verification_status, published_at,
                    collected_at, event_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                event.event_id,
                event.source_id,
                event.external_id,
                event.event_type,
                event.information_type,
                event.verification_status,
                event.published_at.isoformat() if event.published_at else None,
                event.collected_at.isoformat(),
                serialized_payload,
            ))
            return cursor.rowcount > 0

    # ---------------------------------------------------------
    # CAP LIFECYCLE
    # ---------------------------------------------------------

    @staticmethod
    def _update_event_lifecycle(
        connection,
        source_id,
        sender,
        identifier,
        lifecycle_state,
        superseded_by_sender=None,
        superseded_by_identifier=None,
    ):
        rows = connection.execute("""
            SELECT event_id, event_json
            FROM oracle_events
            WHERE source_id = ? AND external_id = ?
        """, (source_id, identifier)).fetchall()

        for row in rows:
            try:
                payload = json.loads(row["event_json"])
            except (TypeError, json.JSONDecodeError):
                continue

            metadata = payload.get("raw_metadata") or {}
            stored_sender = metadata.get("cap_sender")
            if stored_sender and stored_sender != sender:
                continue

            metadata["lifecycle_state"] = lifecycle_state
            if superseded_by_sender:
                metadata["superseded_by_sender"] = superseded_by_sender
            if superseded_by_identifier:
                metadata["superseded_by_identifier"] = superseded_by_identifier

            payload["raw_metadata"] = metadata
            connection.execute("""
                UPDATE oracle_events SET event_json = ? WHERE event_id = ?
            """, (json.dumps(payload, ensure_ascii=False), row["event_id"]))

    @staticmethod
    def _set_cap_state(
        connection,
        source_id,
        sender,
        identifier,
        lifecycle_state,
        received_at,
        message_sent,
        superseded_by_sender=None,
        superseded_by_identifier=None,
    ):
        """
        Apply a transition only if its CAP sent timestamp is newer than
        the last transition recorded for this alert.
        """
        existing = connection.execute("""
            SELECT last_message_sent
            FROM oracle_cap_alert_state
            WHERE source_id = ? AND sender = ? AND identifier = ?
        """, (source_id, sender, identifier)).fetchone()

        if existing and existing["last_message_sent"]:
            previous_sent = normalize_cap_sent(existing["last_message_sent"])
            if message_sent <= previous_sent:
                return False

        connection.execute("""
            INSERT INTO oracle_cap_alert_state (
                source_id, sender, identifier, lifecycle_state,
                superseded_by_sender, superseded_by_identifier,
                updated_at, last_message_sent
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (source_id, sender, identifier)
            DO UPDATE SET
                lifecycle_state = excluded.lifecycle_state,
                superseded_by_sender = excluded.superseded_by_sender,
                superseded_by_identifier = excluded.superseded_by_identifier,
                updated_at = excluded.updated_at,
                last_message_sent = excluded.last_message_sent
        """, (
            source_id,
            sender,
            identifier,
            lifecycle_state,
            superseded_by_sender,
            superseded_by_identifier,
            received_at,
            message_sent,
        ))

        OracleEventStore._update_event_lifecycle(
            connection,
            source_id,
            sender,
            identifier,
            lifecycle_state,
            superseded_by_sender,
            superseded_by_identifier,
        )
        return True

    def process_cap_message(
        self,
        source_id,
        sender,
        identifier,
        sent,
        message_type,
        status,
        references=None,
    ):
        """
        Store each CAP message once and apply only newer Actual lifecycle
        transitions. Unknown referenced alerts receive tombstone state so a
        later-arriving older alert cannot resurrect them.
        """
        if not source_id or not sender or not identifier:
            raise ValueError("CAP source_id, sender and identifier are required")

        message_sent = normalize_cap_sent(sent)
        message_type = (message_type or "").strip().lower()
        status = (status or "").strip()
        references = references or []

        if message_type not in {"alert", "update", "cancel"}:
            raise ValueError("Unsupported CAP message type")

        valid_references = []
        for reference in references:
            ref_sender = reference.get("sender")
            ref_identifier = reference.get("identifier")
            ref_sent = reference.get("sent")
            if ref_sender and ref_identifier and ref_sent:
                # Validate reference timestamp as well.
                normalized_ref_sent = normalize_cap_sent(ref_sent)
                valid_references.append({
                    "sender": ref_sender.strip(),
                    "identifier": ref_identifier.strip(),
                    "sent": normalized_ref_sent,
                })

        received_at = datetime.now(timezone.utc).isoformat()
        result = {
            "recorded": False,
            "duplicate": False,
            "references_processed": 0,
            "references_ignored_out_of_order": 0,
            "lifecycle_applied": False,
        }

        with self.connect() as connection:
            cursor = connection.execute("""
                INSERT OR IGNORE INTO oracle_cap_messages (
                    source_id, sender, identifier, sent, message_type,
                    status, references_json, received_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                source_id,
                sender,
                identifier,
                message_sent,
                message_type,
                status,
                json.dumps(valid_references, ensure_ascii=False),
                received_at,
            ))

            if cursor.rowcount == 0:
                result["duplicate"] = True
                return result

            result["recorded"] = True

            if status.casefold() != "actual":
                return result

            if message_type in {"alert", "update"}:
                own_state_applied = self._set_cap_state(
                    connection,
                    source_id,
                    sender,
                    identifier,
                    "active",
                    received_at,
                    message_sent,
                )
                result["lifecycle_applied"] = own_state_applied
                if not own_state_applied:
                    result["references_ignored_out_of_order"] += 1

            if message_type in {"update", "cancel"}:
                target_state = (
                    "superseded" if message_type == "update" else "cancelled"
                )

                for reference in valid_references:
                    applied = self._set_cap_state(
                        connection=connection,
                        source_id=source_id,
                        sender=reference["sender"],
                        identifier=reference["identifier"],
                        lifecycle_state=target_state,
                        received_at=received_at,
                        message_sent=message_sent,
                        superseded_by_sender=(
                            sender if message_type == "update" else None
                        ),
                        superseded_by_identifier=(
                            identifier if message_type == "update" else None
                        ),
                    )

                    if applied:
                        result["references_processed"] += 1
                        result["lifecycle_applied"] = True
                    else:
                        result["references_ignored_out_of_order"] += 1

        return result

    # ---------------------------------------------------------
    # LIVE EVENT FILTERING
    # ---------------------------------------------------------

    @staticmethod
    def is_live_event(event, now=None):
        now = now or datetime.now(timezone.utc)
        metadata = event.raw_metadata or {}
        lifecycle_state = str(
            metadata.get("lifecycle_state", "active")
        ).casefold()

        if lifecycle_state in {"cancelled", "superseded"}:
            return False

        if event.source_type == "news":
            published_at = to_utc(event.published_at)
            return bool(
                published_at
                and published_at >= now - timedelta(hours=NEWS_MAX_AGE_HOURS)
                and published_at <= now + timedelta(minutes=5)
            )

        if event.source_type == "official_alert":
            expires_at = to_utc(metadata.get("expires_at"))
            onset_at = to_utc(metadata.get("onset_at"))

            if expires_at is None or expires_at < now:
                return False
            if onset_at and onset_at > now:
                return False
            return True

        return False

    def get_live_events(self, limit: int = 50, offset: int = 0):
        with self.connect() as connection:
            rows = connection.execute("""
                SELECT event_json FROM oracle_events
                ORDER BY collected_at DESC
            """).fetchall()

        now = datetime.now(timezone.utc)
        live_events = []
        for row in rows:
            event = OracleEvent.model_validate_json(row["event_json"])
            if self.is_live_event(event, now):
                live_events.append(event)

        live_events.sort(
            key=lambda event: (
                to_utc(event.published_at) or to_utc(event.collected_at)
            ),
            reverse=True,
        )
        return live_events[offset:offset + limit]

    def count_live_events(self):
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT event_json FROM oracle_events"
            ).fetchall()

        now = datetime.now(timezone.utc)
        return sum(
            1 for row in rows
            if self.is_live_event(
                OracleEvent.model_validate_json(row["event_json"]),
                now,
            )
        )

    def get_events(self, limit: int = 100, offset: int = 0):
        with self.connect() as connection:
            rows = connection.execute("""
                SELECT event_json FROM oracle_events
                ORDER BY collected_at DESC LIMIT ? OFFSET ?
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
