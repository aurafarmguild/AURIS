
import asyncio
import feedparser
import httpx

URL = "https://janabhoominews.com/rss/category/kozhikode-14"


async def main():
    async with httpx.AsyncClient(
        timeout=30,
        follow_redirects=True
    ) as client:
        response = await client.get(URL)

        print("=" * 60)
        print("ORACLE | RSS ENCODING DIAGNOSTIC")
        print("=" * 60)

        print("\nHTTP STATUS:")
        print(response.status_code)

        print("\nCONTENT-TYPE:")
        print(response.headers.get("content-type"))

        print("\nHTTPX DETECTED ENCODING:")
        print(response.encoding)

        print("\nXML DECLARATION:")
        print(response.content[:250])

        print("\nRAW FEEDPARSER RESULT:")
        parsed = feedparser.parse(response.content)
        print("Feed encoding:", parsed.encoding)

        if parsed.entries:
            print("First title:", parsed.entries[0].get("title"))

        print("\nEXPLICIT UTF-8 PARSE:")
        try:
            decoded = response.content.decode("utf-8")
            parsed_utf8 = feedparser.parse(decoded)

            print("Feed encoding:", parsed_utf8.encoding)

            if parsed_utf8.entries:
                print("First title:", parsed_utf8.entries[0].get("title"))

        except UnicodeDecodeError as error:
            print("UTF-8 decoding failed:", error)


if __name__ == "__main__":
    asyncio.run(main())
