
import hashlib
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import httpx
import xml.etree.ElementTree as ET

from app.schemas.oracle.event import OracleEvent


class SachetFeedParser(HTMLParser):
    """Extract individual CAP alert links from the SACHET HTML feed."""

    def __init__(self):
        super().__init__()
        self.links = []
        self.current_link = None

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "a":
            return

        href = dict(attrs).get("href", "")

        if "FetchXMLFile" in href:
            self.current_link = {
                "url": href,
                "title": "",
            }

    def handle_data(self, data):
        if self.current_link is not None:
            self.current_link["title"] += data

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self.current_link is not None:
            self.links.append(self.current_link)
            self.current_link = None


class SachetConnector:

    source_id = "ndma_sachet_kerala"
    source_name = "NDMA SACHET Kerala"
    source_type = "official_alert"

    FEED_URL = (
        "https://sachet.ndma.gov.in/"
        "cap_public_website/rss/rss_kerala.xml"
    )

    BASE_URL = "https://sachet.ndma.gov.in"

    CAP_NAMESPACE = {
        "cap": "urn:oasis:names:tc:emergency:cap:1.2"
    }

    def __init__(self):
        self.feed_etag = None
        self.cached_feed = None
        self.cap_cache = {}
        self.cap_etags = {}

        self.last_fetch_stats = {}
        self.last_lifecycle_messages = []

    @staticmethod
    def parse_cap_date(value):
        if not value:
            return None

        try:
            parsed = datetime.fromisoformat(
                value.strip().replace("Z", "+00:00")
            )

            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)

            return parsed.astimezone(timezone.utc)

        except (TypeError, ValueError, OverflowError):
            return None

    @staticmethod
    def get_text(element, name):
        node = element.find(f"cap:{name}", SachetConnector.CAP_NAMESPACE)

        if node is None or node.text is None:
            return None

        return node.text.strip()
    
    @staticmethod
    def parse_cap_lifecycle_message(xml_content, source_url):
        """
        Extract CAP lifecycle information independently
        of normal event parsing.
        """
        root = ET.fromstring(xml_content)

        def get_value(name):
            node = root.find(
                f"cap:{name}",
                SachetConnector.CAP_NAMESPACE
            )

            if node is None or node.text is None:
                return None

            return node.text.strip()

        sender = get_value("sender")
        identifier = get_value("identifier")
        sent = get_value("sent")
        status = get_value("status")
        message_type = get_value("msgType")

        if (
            not sender
            or not identifier
            or not sent
            or SachetConnector.parse_cap_date(sent) is None
            or not status
        ):
            return None

        message_type = (message_type or "").strip().lower()

        if message_type not in {"alert", "update", "cancel"}:
            return None

        references_text = get_value("references") or ""
        references = []

        for reference in references_text.split():
            parts = reference.split(",", 2)

            if len(parts) != 3:
                continue

            ref_sender, ref_identifier, ref_sent = parts

            if not all(value.strip() for value in parts):
                continue

            references.append({
                "sender": ref_sender.strip(),
                "identifier": ref_identifier.strip(),
                "sent": ref_sent.strip(),
            })

        return {
            "source_id": SachetConnector.source_id,
            "sender": sender,
            "identifier": identifier,
            "sent": sent,
            "message_type": message_type,
            "status": status,
            "references": references,
            "source_url": source_url,
        }


    @staticmethod
    def get_koz_hikode_match(text):
        """
        Check whether an alert explicitly mentions Kozhikode.

        Supports English, Malayalam and the KZD abbreviation.
        """
        if not text:
            return False

        patterns = [
            r"\bkozhikode\b",
            r"\bcalicut\b",
            r"\bkzd\b",
            "കോഴിക്കോട്",
        ]

        return any(
            re.search(pattern, text, re.IGNORECASE)
            for pattern in patterns
        )

    @staticmethod
    def get_alert_links(html):
        parser = SachetFeedParser()
        parser.feed(html)

        links = []
        seen = set()

        for item in parser.links:
            url = urljoin(
                SachetConnector.BASE_URL,
                item["url"]
            )

            parsed = urlparse(url)

            # Only accept CAP documents hosted by SACHET.
            if parsed.hostname != "sachet.ndma.gov.in":
                continue

            if not parsed.path.endswith("FetchXMLFile"):
                continue

            if url not in seen:
                links.append({
                    "url": url,
                    "title": item["title"].strip(),
                })
                seen.add(url)

        return links

    async def fetch_feed(self, client):
        headers = {}

        if self.feed_etag:
            headers["If-None-Match"] = self.feed_etag

        response = await client.get(
            self.FEED_URL,
            headers=headers,
        )

        if response.status_code == 304:
            if self.cached_feed is None:
                raise RuntimeError(
                    "SACHET returned HTTP 304 without cached feed data"
                )

            return self.cached_feed

        response.raise_for_status()

        self.cached_feed = response.text
        self.feed_etag = response.headers.get("ETag")

        return self.cached_feed

    async def fetch_cap_document(self, client, url):
        headers = {}

        etag = self.cap_etags.get(url)

        if etag:
            headers["If-None-Match"] = etag

        response = await client.get(
            url,
            headers=headers,
        )

        if response.status_code == 304:
            cached = self.cap_cache.get(url)

            if cached is None:
                raise RuntimeError(
                    "SACHET returned HTTP 304 without cached CAP data"
                )

            return cached

        response.raise_for_status()

        xml_content = response.content

        # Validate XML before updating the cache.
        ET.fromstring(xml_content)

        self.cap_cache[url] = xml_content

        new_etag = response.headers.get("ETag")

        if new_etag:
            self.cap_etags[url] = new_etag

        return xml_content

    def parse_cap_document(self, xml_content, source_url, now, stats):
        root = ET.fromstring(xml_content)

        sender = self.get_text(root, "sender")
        identifier = self.get_text(root, "identifier")
        status = self.get_text(root, "status")
        message_type = self.get_text(root, "msgType")
        sent = self.get_text(root, "sent")

        if not sender:
            stats["skipped_missing_sender"] += 1
            return None

        if not identifier:
            stats["skipped_missing_identifier"] += 1
            return None

        if not sent or self.parse_cap_date(sent) is None:
            stats["skipped_missing_or_invalid_sent"] += 1
            return None

        if not status:
            stats["skipped_missing_status"] += 1
            return None

        if not message_type:
            stats["skipped_missing_message_type"] += 1
            return None

        if status.lower() != "actual":
            stats["skipped_non_actual"] += 1
            return None

        if message_type.lower() not in {"alert", "update"}:
            stats["skipped_cancelled"] += 1
            return None

        published_at = self.parse_cap_date(sent)

        infos = root.findall(
            "cap:info",
            self.CAP_NAMESPACE,
        )

        if not infos:
            stats["skipped_missing_info"] += 1
            return None

        # Prefer the original Malayalam headline when available.
        # Otherwise fall back to English or the first available language.
        selected_info = next(
            (
                info for info in infos
                if self.get_text(info, "language") == "ML"
            ),
            None,
        )

        if selected_info is None:
            selected_info = next(
                (
                    info for info in infos
                    if self.get_text(info, "language") == "en-IN"
                ),
                infos[0],
            )

        headline = self.get_text(selected_info, "headline")
        description = self.get_text(selected_info, "description")
        instruction = self.get_text(selected_info, "instruction")

        severity = self.get_text(selected_info, "severity")
        urgency = self.get_text(selected_info, "urgency")
        certainty = self.get_text(selected_info, "certainty")
        cap_event = self.get_text(selected_info, "event")
        category = self.get_text(selected_info, "category")

        expires = self.get_text(selected_info, "expires")
        onset = (
            self.get_text(selected_info, "onset")
            or self.get_text(selected_info, "effective")
        )

        expires_at = self.parse_cap_date(expires)
        onset_at = self.parse_cap_date(onset)

        if expires_at is None:
            stats["skipped_missing_expiry"] += 1
            return None

        if expires_at < now:
            stats["skipped_expired"] += 1
            return None

        if onset_at and onset_at > now:
            stats["skipped_not_started"] += 1
            return None

        areas = []

        for info in infos:
            for area in info.findall(
                "cap:area",
                self.CAP_NAMESPACE,
            ):
                area_desc = self.get_text(area, "areaDesc")

                if area_desc and area_desc not in areas:
                    areas.append(area_desc)

        # Search every language version and geographic description.
        searchable_text = " ".join([
            headline or "",
            description or "",
            cap_event or "",
            *areas,
        ])

        if not self.get_koz_hikode_match(searchable_text):
            stats["skipped_nonlocal"] += 1
            return None

        if not headline:
            headline = cap_event or "SACHET Weather Alert"

        external_id = identifier.strip()

        event_id = hashlib.sha256(
            f"{self.source_id}:{external_id}".encode("utf-8")
        ).hexdigest()

        return OracleEvent(
            event_id=event_id,
            source_id=self.source_id,
            source_name=self.source_name,
            source_type=self.source_type,
            external_id=external_id,
            title=headline,
            description=description or instruction,
            event_type="weather_or_disaster_warning",
            information_type="warning",
            severity=(severity or "unknown").lower(),
            confidence=1.0,
            verification_status="official_source",
            location_text="; ".join(areas) or "Kozhikode district",
            geographic_scope="district_or_multi_district",
            published_at=published_at,
            source_url=source_url,
            raw_metadata={
                "cap_identifier": external_id,
                "cap_sender": sender,
                "cap_status": status,
                "cap_message_type": message_type,
                "cap_event": cap_event,
                "cap_category": category,
                "cap_severity": severity,
                "cap_urgency": urgency,
                "cap_certainty": certainty,
                "cap_language": self.get_text(
                    selected_info, "language"
                ),
                "cap_areas": areas,
                "district_match": "Kozhikode",
                "expires_at": expires_at.isoformat(),
                "onset_at": (
                    onset_at.isoformat()
                    if onset_at else None
                ),
                "instruction": instruction,
                "feed_url": self.FEED_URL,
                "alert_url": source_url,
            },
        )

    async def fetch_events(self) -> list[OracleEvent]:

        now = datetime.now(timezone.utc)
        self.last_lifecycle_messages = []

        stats = {
            "feed_entries_seen": 0,
            "cap_documents_fetched": 0,
            "lifecycle_messages_seen": 0,
            "accepted": 0,
            "skipped_nonlocal": 0,
            "skipped_expired": 0,
            "skipped_not_started": 0,
            "skipped_missing_expiry": 0,
            "skipped_missing_sender": 0,
            "skipped_missing_identifier": 0,
            "skipped_missing_or_invalid_sent": 0,
            "skipped_missing_status": 0,
            "skipped_missing_message_type": 0,
            "skipped_missing_info": 0,
            "skipped_non_actual": 0,
            "skipped_cancelled": 0,
            "document_errors": 0,
        }

        events = []

        async with httpx.AsyncClient(
            timeout=30,
            follow_redirects=True,
            headers={
                "User-Agent": "PROJECT-NEXUS/1.0"
            },
        ) as client:

            html = await self.fetch_feed(client)

            links = self.get_alert_links(html)

            stats["feed_entries_seen"] = len(links)

            for item in links:
                try:
                    xml_content = await self.fetch_cap_document(
                        client,
                        item["url"],
                    )

                    stats["cap_documents_fetched"] += 1

                    # Capture CAP lifecycle messages before normal event parsing.
                    # Cancel messages may not contain an info section.
                    lifecycle_message = self.parse_cap_lifecycle_message(
                        xml_content,
                        item["url"],
                    )

                    if lifecycle_message is not None:
                        self.last_lifecycle_messages.append(
                            lifecycle_message
                        )
                        stats["lifecycle_messages_seen"] += 1

                    event = self.parse_cap_document(
                        xml_content,
                        item["url"],
                        now,
                        stats,
                    )

                    if event is not None:
                        events.append(event)

                except Exception as exc:
                    stats["document_errors"] += 1

                    # Continue processing the other alerts.
                    print(
                        f"ORACLE SACHET alert error "
                        f"({item['url']}): {exc}"
                    )

        stats["accepted"] = len(events)

        self.last_fetch_stats = stats

        return events
