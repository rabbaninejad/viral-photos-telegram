import json
import os
import random
import sys
import time

import requests

UNSPLASH_KEY = os.environ.get("UNSPLASH_ACCESS_KEY", "")
PEXELS_KEY = os.environ.get("PEXELS_API_KEY", "")
BOT_TOKEN = os.environ["ART_BOT_TOKEN"]
CHAT_ID = os.environ["ART_CHAT_ID"]

TARGET = 100             # photos per run
ALBUM_SIZE = 10          # Telegram max per album
UNSPLASH_MAX_REQ = 20    # per run (hourly cap is 50)
PEXELS_MAX_REQ = 20
PAGES_PER_QUERY = 4
STATE_FILE = "sent_concept.json"
MAX_STATE = 200000

# (english query, persian label)
QUERIES = [
    ("existential art", "هنر وجودگرا"),
    ("surreal minimalist", "سورئال مینیمال"),
    ("loneliness conceptual", "تنهایی"),
    ("mask identity surreal", "ماسک و هویت"),
    ("time and mortality", "زمان و فناپذیری"),
    ("dark humor conceptual", "طنز تلخ"),
    ("negative space minimalist", "فضای خالی"),
    ("deadpan portrait", "پوکر فیس"),
    ("psychological surrealism", "سورئالیسم روان‌شناختی"),
    ("symbolic minimalist", "نمادگرایی مینیمال"),
    ("surreal digital art", "هنر دیجیتال سورئال"),
    ("conceptual photography", "عکاسی مفهومی"),
    ("dreamlike surreal", "فضای رویایی"),
    ("absurdist art", "آبسورد"),
    ("lonely figure fog", "تنهایی در مه"),
    ("surreal collage", "کلاژ سورئال"),
    ("shadow silhouette moody", "سایه و سیلوئت"),
    ("broken mirror reflection", "انعکاس و آینه"),
    ("clock time surreal", "ساعت و زمان"),
    ("crowd alone contrast", "تنها در جمع"),
    ("overthinking mind abstract", "ذهن و فکر زیاد"),
    ("man alone empty room", "تنهایی در اتاق خالی"),
    ("surreal portrait", "پرتره سورئال"),
    ("minimal metaphor photography", "استعاره بصری"),
]

counters = {"unsplash": 0, "pexels": 0}


def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def save_state(ids):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(ids[-MAX_STATE:], f)


def unsplash_page(query, label, page):
    if not UNSPLASH_KEY or counters["unsplash"] >= UNSPLASH_MAX_REQ:
        return None
    counters["unsplash"] += 1
    r = requests.get(
        "https://api.unsplash.com/search/photos",
        params={
            "query": query,
            "orientation": "portrait",
            "order_by": "latest",
            "per_page": 30,
            "page": page,
        },
        headers={"Authorization": f"Client-ID {UNSPLASH_KEY}"},
        timeout=30,
    )
    r.raise_for_status()
    return [
        {
            "id": "u:" + p["id"],
            "url": p["urls"]["regular"],
            "author": p["user"]["name"],
            "label": label,
        }
        for p in r.json().get("results", [])
    ]


def pexels_page(query, label, page):
    if not PEXELS_KEY or counters["pexels"] >= PEXELS_MAX_REQ:
        return None
    counters["pexels"] += 1
    r = requests.get(
        "https://api.pexels.com/v1/search",
        params={
            "query": query,
            "orientation": "portrait",
            "per_page": 80,
            "page": page,
        },
        headers={"Authorization": PEXELS_KEY},
        timeout=30,
    )
    r.raise_for_status()
    return [
        {
            "id": "p:" + str(p["id"]),
            "url": p["src"]["large"],
            "author": p["photographer"],
            "label": label,
        }
        for p in r.json().get("photos", [])
    ]


def collect(sent_set):
    queries = QUERIES[:]
    random.shuffle(queries)
    pool = {}
    for query, label in queries:
        for fn in (unsplash_page, pexels_page):
            for page in range(1, PAGES_PER_QUERY + 1):
                try:
                    res = fn(query, label, page)
                except Exception as e:
                    print(f"source error ({fn.__name__}, {query}, p{page}): {e}", file=sys.stderr)
                    break
                if res is None or not res:
                    break
                fresh = [c for c in res if c["id"] not in sent_set and c["id"] not in pool]
                for c in fresh:
                    pool[c["id"]] = c
                if len(pool) >= TARGET * 2:
                    break
            if len(pool) >= TARGET * 2:
                break
        if len(pool) >= TARGET * 2:
            break
    items = list(pool.values())
    random.shuffle(items)
    return items[:TARGET]


def post_album(media):
    return requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMediaGroup",
        json={"chat_id": CHAT_ID, "media": media},
        timeout=120,
    )


def send_album(album):
    media = [
        {
            "type": "photo",
            "media": a["url"],
            "caption": f"{a['label']} — {a['author']}",
        }
        for a in album
    ]
    resp = post_album(media)
    if resp.status_code == 429:
        wait = resp.json().get("parameters", {}).get("retry_after", 10)
        time.sleep(min(int(wait) + 1, 60))
        resp = post_album(media)
    if not resp.ok:
        print("telegram error:", resp.text, file=sys.stderr)
    return resp.ok


def main():
    sent = load_state()
    items = collect(set(sent))

    if not items:
        print("no new photos available this run; nothing sent (no repeats allowed)")
        return

    ok_count = 0
    for i in range(0, len(items), ALBUM_SIZE):
        album = items[i : i + ALBUM_SIZE]
        if send_album(album):
            sent += [a["id"] for a in album]
            ok_count += len(album)
            save_state(sent)
        time.sleep(4)

    print(f"sent {ok_count} new photos")
    if ok_count == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
