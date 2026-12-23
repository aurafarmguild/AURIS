
import asyncio
from datetime import datetime, timezone

from app.engines.oracle.connectors.news import (
    KozhikodeNewsConnector,
)
from app.engines.oracle.connectors.manorama import (
    ManoramaNewsConnector,
)
from app.engines.oracle.connectors.sachet import (
    SachetConnector,
)
from app.engines.oracle.store import event_store


class OracleEngine:

    def __init__(self):
        self.connectors = [
            KozhikodeNewsConnector(),
            ManoramaNewsConnector(),
            SachetConnector(),
        ]

        self.source_status = {}
        self._collection_lock = asyncio.Lock()

        self.last_collection_started_at = None
        self.last_collection_completed_at = None
        self.last_collection_result = None

    async def collect(self):

        async with self._collection_lock:

            self.last_collection_started_at = (
                datetime.now(timezone.utc).isoformat()
            )

            results = {
                "sources_checked": 0,
                "events_fetched": 0,
                "events_saved": 0,
                "events_filtered_out": 0,
                "lifecycle_messages_processed": 0,
                "lifecycle_references_processed": 0,
                "lifecycle_references_ignored_out_of_order": 0,
                "errors": [],
            }

            for connector in self.connectors:

                results["sources_checked"] += 1

                try:
                    events = await connector.fetch_events()

                    # Process CAP lifecycle messages before
                    # saving newly fetched events.
                    lifecycle_messages = getattr(
                        connector,
                        "last_lifecycle_messages",
                        [],
                    )

                    lifecycle_messages_processed = 0
                    lifecycle_references_processed = 0
                    lifecycle_references_ignored_out_of_order = 0

                    for message in lifecycle_messages:

                        lifecycle_result = (
                            event_store.process_cap_message(
                                source_id=message["source_id"],
                                sender=message["sender"],
                                identifier=message["identifier"],
                                sent=message["sent"],
                                message_type=message["message_type"],
                                status=message["status"],
                                references=message["references"],
                            )
                        )

                        if lifecycle_result["recorded"]:
                            lifecycle_messages_processed += 1

                        lifecycle_references_processed += (
                            lifecycle_result["references_processed"]
                        )
                        lifecycle_references_ignored_out_of_order += (
                            lifecycle_result.get(
                                "references_ignored_out_of_order", 0
                            )
                        )

                    # Save the newly fetched events after
                    # lifecycle transitions have been applied.
                    saved = 0

                    for event in events:
                        if event_store.save_event(event):
                            saved += 1

                    stats = getattr(
                        connector,
                        "last_fetch_stats",
                        {},
                    )

                    # News feeds use entries_seen; SACHET's HTML index
                    # exposes feed_entries_seen. Support both schemas.
                    entries_seen = stats.get(
                        "entries_seen",
                        stats.get("feed_entries_seen", len(events)),
                    )

                    filtered_out = max(
                        0,
                        entries_seen - len(events),
                    )

                    results["events_fetched"] += len(events)
                    results["events_saved"] += saved
                    results["events_filtered_out"] += filtered_out

                    results["lifecycle_messages_processed"] += (
                        lifecycle_messages_processed
                    )

                    results["lifecycle_references_processed"] += (
                        lifecycle_references_processed
                    )
                    results["lifecycle_references_ignored_out_of_order"] += (
                        lifecycle_references_ignored_out_of_order
                    )

                    self.source_status[connector.source_id] = {
                        "status": "healthy",
                        "events_fetched": len(events),
                        "events_saved": saved,
                        "lifecycle_messages_processed": (
                            lifecycle_messages_processed
                        ),
                        "lifecycle_references_processed": (
                            lifecycle_references_processed
                        ),
                        "lifecycle_references_ignored_out_of_order": (
                            lifecycle_references_ignored_out_of_order
                        ),
                        "filter_details": stats,
                        "error": None,
                    }

                except Exception as exc:

                    error_message = str(exc)

                    self.source_status[connector.source_id] = {
                        "status": "error",
                        "events_fetched": 0,
                        "events_saved": 0,
                        "lifecycle_messages_processed": 0,
                        "lifecycle_references_processed": 0,
                        "lifecycle_references_ignored_out_of_order": 0,
                        "filter_details": {},
                        "error": error_message,
                    }

                    results["errors"].append({
                        "source": connector.source_id,
                        "error": error_message,
                    })

            self.last_collection_completed_at = (
                datetime.now(timezone.utc).isoformat()
            )

            self.last_collection_result = results

            return results

    def get_status(self):
        return {
            "engine": "ORACLE",
            "status": "operational",
            "sources": self.source_status,
            "stored_events": event_store.count_events(),
            "last_collection_started_at": (
                self.last_collection_started_at
            ),
            "last_collection_completed_at": (
                self.last_collection_completed_at
            ),
            "last_collection_result": self.last_collection_result,
        }


oracle_engine = OracleEngine()
