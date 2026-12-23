
import asyncio

from app.engines.oracle.connectors.news import KozhikodeNewsConnector
from app.engines.oracle.store import event_store


def inspect_title(label, title):
    print(f"\n{label}")
    print("Readable:", title)
    print("Unicode:", title.encode("unicode_escape").decode())


async def main():
    connector = KozhikodeNewsConnector()

    fresh_events = await connector.fetch_events()
    stored_events = event_store.get_events(limit=100, offset=0)

    print("=" * 60)
    print("ORACLE | ENCODING COMPARISON")
    print("=" * 60)

    if fresh_events:
        inspect_title("FRESH RSS EVENT", fresh_events[0].title)

        matching = next(
            (
                event for event in stored_events
                if event.external_id == fresh_events[0].external_id
            ),
            None,
        )

        if matching:
            inspect_title("STORED DATABASE EVENT", matching.title)
        else:
            print("\nMatching stored event not found.")

    else:
        print("No fresh RSS events received.")

    print("\nTotal fresh events:", len(fresh_events))
    print("Total stored events:", event_store.count_events())


if __name__ == "__main__":
    asyncio.run(main())

