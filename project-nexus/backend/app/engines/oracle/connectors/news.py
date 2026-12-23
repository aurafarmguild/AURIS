
import hashlib
import html
import os
import re

from datetime import datetime, timedelta, timezone

import feedparser
import httpx

from app.schemas.oracle.event import OracleEvent


KOZHIKODE_NEWS_FEED = (
    "https://janabhoominews.com/rss/category/kozhikode-14"
)

NEWS_MAX_AGE_HOURS = float(
    os.getenv("ORACLE_NEWS_MAX_AGE_HOURS", "24")
)

FUTURE_TOLERANCE_MINUTES = 5

# Conservative location dictionary for Kozhikode city and district.
# Specific localities are checked before the general Kozhikode terms.
KOZHIKODE_LOCALITIES = {
    "Beypore": ["beypore", "ബേപ്പൂർ"],
    "Vadakara": ["vadakara", "vatakara", "വടകര"],
    "Koyilandy": ["koyilandy", "quilandy", "കൊയിലാണ്ടി"],
    "Feroke": ["feroke", "ഫറോക്ക്"],
    "Ramanattukara": ["ramanattukara", "രാമനാട്ടുകര"],
    "Chevayoor": ["chevayoor", "chevayur", "ചേവായൂർ"],
    "Kakkattil": ["kakkattil", "കക്കട്ടിൽ"],
    "Chakkittapara": ["chakkittapara", "ചക്കിട്ടപ്പാറ"],
    "Thiruvambady": ["thiruvambady", "തിരുവമ്പാടി"],
    "Balussery": ["balussery", "ബാലുശ്ശേരി"],
    "Perambra": ["perambra", "പേരാമ്പ്ര"],
    "Thamarassery": ["thamarassery", "താമരശ്ശേരി"],
    "Mukkam": ["mukkam", "മുക്കം"],
    "Koduvally": ["koduvally", "കൊടുവള്ളി"],
    "Elathur": ["elathur", "എലത്തൂർ"],
    "Kunnamangalam": ["kunnamangalam", "കുന്നമംഗലം"],
    "Nadapuram": ["nadapuram", "നാദാപുരം"],
    "Payyoli": ["payyoli", "പയ്യോളി"],
    "Meppayur": ["meppayur", "മേപ്പയ്യൂർ"],
    "Ulliyeri": ["ulliyeri", "ഉള്ളിയേരി"],
    "Atholi": ["atholi", "അത്തോളി"],
    "Kozhikode": ["kozhikode", "calicut", "കോഴിക്കോട്"],
}

OUTSIDE_DISTRICT_TERMS = [
    "wayanad",
    "വയനാട്",
]


def clean_text(value: str) -> str:
    value = html.unescape(value or "")
    value = re.sub(r"<[^>]+>", " ", value)
    return " ".join(value.split())


def parse_date(entry):
    """Parse RSS dates using FeedParser's normalized UTC timestamps."""
    parsed = (
        entry.get("published_parsed")
        or entry.get("updated_parsed")
    )

    if not parsed:
        return None

    try:
        return datetime(
            *parsed[:6],
            tzinfo=timezone.utc
        )
    except (TypeError, ValueError, OverflowError):
        return None


def find_kozhikode_location(text: str):
    """
    Return (matched_location, geographic_scope) only when
    the article text contains a recognized Kozhikode location.
    """
    normalized = (text or "").casefold()

    # Reject clearly outside-district stories conservatively.
    if any(term.casefold() in normalized for term in OUTSIDE_DISTRICT_TERMS):
        return None

    for location, terms in KOZHIKODE_LOCALITIES.items():
        if any(term.casefold() in normalized for term in terms):
            scope = "city" if location == "Kozhikode" else "district"
            return location, scope

    return None


class KozhikodeNewsConnector:

    source_id = "janabhoomi_kozhikode"
    source_name = "Janabhoomi Kozhikode"
    source_type = "news"

    def __init__(self):
        self.last_fetch_stats = {}

    async def fetch_events(self) -> list[OracleEvent]:

        async with httpx.AsyncClient(
            timeout=20,
            follow_redirects=True,
            headers={"User-Agent": "PROJECT-NEXUS/0.1"}
        ) as client:
            response = await client.get(KOZHIKODE_NEWS_FEED)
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
                        "feed_url": KOZHIKODE_NEWS_FEED,
                        "freshness_window_hours": NEWS_MAX_AGE_HOURS,
                        "geographic_match": location_text,
                        "geographic_validation": "keyword_match",
                    },
                )
            )

        stats["accepted"] = len(events)
        self.last_fetch_stats = stats

        return events
