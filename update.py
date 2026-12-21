import os, re, json, html, datetime, urllib.request
import xml.etree.ElementTree as ET

FEEDS = ["https://techcrunch.com/category/artificial-intelligence/feed/",
         "https://feeds.arstechnica.com/arstechnica/technology-lab"]
URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-latest:generateContent"

def fetch(url, data=None, headers=None, retries=3):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    for attempt in range(retries):
        try:
            return urllib.request.urlopen(req, timeout=180).read()
        except (urllib.error.HTTPError, TimeoutError, urllib.error.URLError) as e:
            if isinstance(e, urllib.error.HTTPError) and e.code not in (429, 500, 502, 503, 504):
                raise
            if attempt < retries - 1:
                time.sleep(5 * (attempt + 1))
            else:
                raise

items = []
for feed in FEEDS:
    try:
        for i in ET.fromstring(fetch(feed)).findall(".//item")[:8]:
            text = re.sub("<[^>]+>", " ", i.findtext("description", ""))
            items.append({"title": i.findtext("title"), "text": text[:400], "link": i.findtext("link")})
    except Exception as e:
        print("Feed failed:", feed, e)
if not items:
    raise SystemExit("No news found. Page left unchanged.")

prompt = ("Pick the 6 most interesting stories. For each give id, headline (curiosity-raising, "
          "under 12 words, truthful) and summary (2 simple sentences). Use only the facts given. "
          'Return JSON: [{"id":0,"headline":"","summary":""}]\n' +
          json.dumps([{"id": n, "title": x["title"], "text": x["text"]} for n, x in enumerate(items)]))
body = {"contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"}}
res = json.loads(fetch(URL, json.dumps(body).encode(),
    {"Content-Type": "application/json", "x-goog-api-key": os.environ["GEMINI_API_KEY"]}))
picks = json.loads(res["candidates"][0]["content"]["parts"][0]["text"])

e = html.escape
news = "".join(
    f'<details><summary>{e(p["headline"])}</summary><p>{e(p["summary"])}</p>'
    f'<a href="{e(items[p["id"]]["link"])}" target="_blank" rel="noopener">Source</a></details>\n'
    for p in picks[:6])

page = open("index.html", encoding="utf-8").read()
start, end = "<h2>Today’s jolts</h2>", "<h2>Find an AI tool</h2>"
head, rest = page.split(start)
tail = rest.split(end)[1]
today = datetime.datetime.now(datetime.timezone.utc).strftime("%d %B %Y")
head = re.sub(r"Updated [^<]*\.", f"Updated {today}.", head)
open("index.html", "w", encoding="utf-8").write(f"{head}{start}\n{news}\n{end}{tail}")
