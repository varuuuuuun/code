
import os
import re
import json
import html
import time
import socket
import datetime
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET

# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

FEEDS = [
    "https://techcrunch.com/category/artificial-intelligence/feed/",
    "https://feeds.arstechnica.com/arstechnica/technology-lab"
]

GEMINI_URL = (
    "https://generativelanguage.googleapis.com/v1beta/"
    "models/gemini-flash-latest:generateContent"
)

INPUT_FILE = "index.html"

START_MARKER = "<h2>Today’s jolts</h2>"
END_MARKER = "<h2>Find an AI tool</h2>"

MAX_STORIES_PER_FEED = 8
MAX_STORIES_TO_DISPLAY = 6

REQUEST_TIMEOUT = 60
MAX_RETRIES = 4


# --------------------------------------------------
# HTTP REQUEST WITH RETRY HANDLING
# --------------------------------------------------

def fetch(url, data=None, headers=None, retries=MAX_RETRIES):

    headers = headers or {}

    for attempt in range(retries):

        try:
            request = urllib.request.Request(
                url,
                data=data,
                headers=headers,
                method="POST" if data else "GET"
            )

            with urllib.request.urlopen(
                request,
                timeout=REQUEST_TIMEOUT
            ) as response:

                return response.read()

        except urllib.error.HTTPError as error:

            # Retry only temporary server errors
            if error.code not in (429, 500, 502, 503, 504):
                raise

            print(
                f"HTTP {error.code}. "
                f"Attempt {attempt + 1}/{retries}"
            )

            if attempt == retries - 1:
                raise

            retry_after = error.headers.get("Retry-After")

            try:
                delay = int(retry_after) if retry_after else 5 * (2 ** attempt)
            except ValueError:
                delay = 5 * (2 ** attempt)

            time.sleep(min(delay, 60))

        except (
            urllib.error.URLError,
            TimeoutError,
            socket.timeout,
            ConnectionError
        ) as error:

            print(
                f"Network error: {error}. "
                f"Attempt {attempt + 1}/{retries}"
            )

            if attempt == retries - 1:
                raise

            delay = min(5 * (2 ** attempt), 60)

            print(f"Retrying in {delay} seconds...")
            time.sleep(delay)


# --------------------------------------------------
# FETCH NEWS FROM RSS FEEDS
# --------------------------------------------------

def get_news():

    items = []

    for feed in FEEDS:

        print(f"\nFetching feed: {feed}")

        try:

            xml_data = fetch(feed)

            root = ET.fromstring(xml_data)

            feed_items = root.findall(".//item")

            count = 0

            for item in feed_items[:MAX_STORIES_PER_FEED]:

                title = item.findtext("title", "").strip()
                description = item.findtext("description", "")
                link = item.findtext("link", "").strip()

                if not title or not link:
                    continue

                # Remove HTML tags from descriptions
                description = re.sub(
                    r"<[^>]+>",
                    " ",
                    description
                )

                description = html.unescape(description)

                description = re.sub(
                    r"\s+",
                    " ",
                    description
                ).strip()

                items.append({
                    "title": title,
                    "text": description[:500],
                    "link": link
                })

                count += 1

            print(f"Successfully fetched {count} stories.")

        except Exception as error:

            print(f"Feed failed: {feed}")
            print(f"Reason: {error}")

            continue

    print(f"\nTotal stories collected: {len(items)}")

    return items


# --------------------------------------------------
# GENERATE AI NEWS USING GEMINI
# --------------------------------------------------

def generate_news(items):

    api_key = os.environ.get("GEMINI_API_KEY")

    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY environment variable is missing."
        )

    prompt = (
        "Pick the 6 most interesting AI and technology stories.\n\n"

        "For each story provide:\n"
        "1. id: Original story ID.\n"
        "2. headline: Curiosity-raising headline under 12 words.\n"
        "3. summary: Two simple, informative sentences.\n\n"

        "Rules:\n"
        "- Headlines must be truthful.\n"
        "- Use only the facts provided.\n"
        "- Do not invent information.\n"
        "- Do not repeat stories.\n"
        "- Return valid JSON only.\n\n"

        'Required format:\n'
        '[{"id":0,"headline":"","summary":""}]\n\n'

        "Available stories:\n" +

        json.dumps(
            [
                {
                    "id": index,
                    "title": story["title"],
                    "text": story["text"]
                }
                for index, story in enumerate(items)
            ],
            ensure_ascii=False
        )
    )

    body = {
        "contents": [
            {
                "parts": [
                    {
                        "text": prompt
                    }
                ]
            }
        ],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.5
        }
    }

    print("\nSending stories to Gemini...")

    response = fetch(
        GEMINI_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key
        }
    )

    result = json.loads(response.decode("utf-8"))

    candidates = result.get("candidates", [])

    if not candidates:
        raise RuntimeError(
            f"Gemini returned no candidates: {result}"
        )

    parts = candidates[0].get("content", {}).get("parts", [])

    if not parts or not parts[0].get("text"):
        raise RuntimeError(
            f"Gemini returned an empty response: {result}"
        )

    picks = json.loads(parts[0]["text"])

    if not isinstance(picks, list):
        raise ValueError("Gemini response is not a JSON list.")

    print(f"Gemini selected {len(picks)} stories.")

    return picks


# --------------------------------------------------
# VALIDATE AND BUILD HTML
# --------------------------------------------------

def build_html(picks, items):

    news = []

    used_ids = set()

    for story in picks:

        if not isinstance(story, dict):
            continue

        story_id = story.get("id")

        if not isinstance(story_id, int) or isinstance(story_id, bool):
            continue

        if story_id < 0 or story_id >= len(items):
            continue

        if story_id in used_ids:
            continue

        headline = story.get("headline", "").strip()
        summary = story.get("summary", "").strip()

        if not headline or not summary:
            continue

        used_ids.add(story_id)

        source_url = items[story_id]["link"]

        # Escape content before inserting into HTML
        headline = html.escape(headline)
        summary = html.escape(summary)
        source_url = html.escape(source_url, quote=True)

        news.append(
            f'<details>'
            f'<summary>{headline}</summary>'
            f'<p>{summary}</p>'
            f'<a href="{source_url}" target="_blank" '
            f'rel="noopener noreferrer">Source</a>'
            f'</details>'
        )

        if len(news) >= MAX_STORIES_TO_DISPLAY:
            break

    if not news:
        raise RuntimeError(
            "Gemini did not return any valid stories. "
            "Existing page will not be modified."
        )

    return "\n".join(news)


# --------------------------------------------------
# UPDATE WEBSITE
# --------------------------------------------------

def update_page(news):

    if not os.path.exists(INPUT_FILE):
        raise FileNotFoundError(
            f"{INPUT_FILE} was not found."
        )

    with open(INPUT_FILE, "r", encoding="utf-8") as file:
        page = file.read()

    if page.count(START_MARKER) != 1:
        raise RuntimeError(
            "Could not find exactly one Today’s jolts marker."
        )

    if page.count(END_MARKER) != 1:
        raise RuntimeError(
            "Could not find exactly one Find an AI tool marker."
        )

    start_position = page.index(START_MARKER)
    end_position = page.index(END_MARKER)

    if end_position <= start_position:
        raise RuntimeError(
            "HTML section markers are in the wrong order."
        )

    today = datetime.datetime.now(
        datetime.timezone.utc
    ).strftime("%d %B %Y")

    # Update the date in the existing page header
    header = page[:start_position]

    header = re.sub(
        r"Updated [^<]*\.",
        f"Updated {today}.",
        header
    )

    # Preserve everything outside the news section
    updated_page = (
        header
        + START_MARKER
        + "\n"
        + news
        + "\n"
        + page[end_position:]
    )

    # Write to a temporary file first
    temp_file = INPUT_FILE + ".tmp"

    try:

        with open(temp_file, "w", encoding="utf-8") as file:
            file.write(updated_page)

        # Replace original only after successful write
        os.replace(temp_file, INPUT_FILE)

    finally:

        if os.path.exists(temp_file):
            os.remove(temp_file)

    print("\nWebsite updated successfully!")


# --------------------------------------------------
# MAIN EXECUTION
# --------------------------------------------------

def main():

    print("=" * 45)
    print("AI NEWS WEBSITE UPDATER")
    print("=" * 45)

    try:

        # Step 1: Fetch news
        items = get_news()

        if not items:
            raise RuntimeError(
                "No news found. Existing page left unchanged."
            )

        # Step 2: Generate AI summaries
        picks = generate_news(items)

        # Step 3: Build HTML
        news = build_html(picks, items)

        # Step 4: Update website
        update_page(news)

        print("\nUpdate completed successfully.")

    except Exception as error:

        print("\nUPDATE FAILED")
        print(f"Reason: {error}")

        raise


if __name__ == "__main__":
    main()
