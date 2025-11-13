import json
import math
import re
import requests
import time
import typing as t

from bs4 import BeautifulSoup
from rich.progress import Progress

import tag_resolver
from parser import Query
from cached import cached


REQUESTS_TIMEOUT = 20
SLEEP_BETWEEN_PAGES = 0.25

CRE_APPID = re.compile(r"steam/apps/(\d+)/")
CRE_TAGS = re.compile(r"InitAppTagModal\(\s+\d+,\n\t+(\[.+\])", re.IGNORECASE | re.MULTILINE)


def search(
    query: Query,
    per_page: int,
    max_pages: int,
    exclude: list[str],
    progress: Progress,
    progress_task_id: int,
) -> list[dict]:
    reviews_threshold = 0
    if "low_reviews" in exclude:
        reviews_threshold = 50
    elif "no_reviews" in exclude:
        reviews_threshold = 1

    include_ids: set[int] = set()
    exclude_ids: set[int] = set()

    for tag in query:
        tag_id = tag_resolver.resolve(tag.name)

        if tag.is_negative:
            exclude_ids.add(tag_id)
        else:
            include_ids.add(tag_id)

    url = "https://store.steampowered.com/search/results"
    params = {
        "json": 1,
        "page": 0,
        "hidef2p": 1 if "free" in exclude else 0,
        "count": per_page,
        "category1": "998",
    }
    if include_ids:
        params["tags"] = ",".join(str(t) for t in sorted(include_ids))
    if exclude_ids:
        params["untags"] = ",".join(str(t) for t in sorted(exclude_ids))

    results = []
    items = []
    for page in range(1, max_pages + 1):
        params["page"] = page

        response = requests.get(url, params=params, timeout=REQUESTS_TIMEOUT)
        response.raise_for_status()
        data = response.json()
        page_items = data.get("items") or []
        if not page_items:
            break

        items.extend(page_items)

        # heuristic: stop if last page (API doesn’t tell total pages)
        if len(page_items) < 25:
            break

        time.sleep(SLEEP_BETWEEN_PAGES)

    progress.update(progress_task_id, description=f"  Processing {len(items)} matches for {query}", total=len(items))

    for item in items:
        appid = _extract_appid(item.get("logo"))
        if not appid:
            progress.update(progress_task_id, advance=1)

            continue

        appdetails = _fetch_appdetails(appid)
        if not appdetails:
            progress.update(progress_task_id, advance=1)

            continue

        if appdetails["reviews_count"] < reviews_threshold:
            progress.update(progress_task_id, advance=1)

            continue

        results.append(
            {
                **appdetails,
                **{"url": f"https://store.steampowered.com/app/{appid}"},
            },
        )
        progress.update(progress_task_id, advance=1)

    return results


@cached(ttl=86400, subdir="apps", key_fn=lambda appid: str(appid))
def _fetch_appdetails(appid: int) -> dict[str, t.Any] | None:
    response = requests.get(f"https://store.steampowered.com/app/{appid}", timeout=REQUESTS_TIMEOUT)

    return _scrape_appdetails(appid, response.text)


def _scrape_appdetails(appid: int, content: str) -> dict[str, t.Any]:
    soup = BeautifulSoup(content, "html.parser")

    name = soup.select_one("div#appHubAppName_responsive").text.strip()
    description = soup.select_one("div.game_description_snippet").text.strip()

    developer_div = soup.select_one("div.dev_row:nth-of-type(1)")
    developer = None
    if developer_div is not None:
        developer = developer_div.a.text.strip()

    editor_div = soup.select_one("div.dev_row:nth-of-type(2)")
    editor = None
    if editor_div is not None:
        editor = editor_div.a.text.strip()

    release_date = soup.select_one("div.release_date > div.date").text.strip()

    positive_reviews_span = soup.select_one("label[for=review_type_positive] > span.user_reviews_count")
    positive_reviews_count = 0
    if positive_reviews_span is not None:
        positive_reviews_count = int(positive_reviews_span.text.strip("()").replace(",", ""))

    negative_reviews_span = soup.select_one("label[for=review_type_negative] > span.user_reviews_count")
    negative_reviews_count = 0
    if negative_reviews_span is not None:
        negative_reviews_count = int(negative_reviews_span.text.strip("()").replace(",", ""))

    sentiment_span = soup.select_one(
        "a[itemprop=aggregateRating] > div.summary.column > span.game_review_summary:not(.not_enough_reviews)"
    )
    sentiment = None
    if sentiment_span is not None:
        sentiment = sentiment_span.text.strip()

    copies_sold_range = [
        (positive_reviews_count + negative_reviews_count * 0.5) * 20,
        (positive_reviews_count + negative_reviews_count) * 40,
    ]

    url = f"https://store.steampowered.com/app/{appid}"

    match = CRE_TAGS.search(content)
    tags = json.loads(match.group(1)) if match else []

    return {
        "appid": appid,
        "name": name,
        "description": description,
        "developer": developer,
        "editor": editor,
        "release_date": release_date,
        "reviews_count": positive_reviews_count + negative_reviews_count,
        "positive_reviews_count": positive_reviews_count,
        "negative_reviews_count": negative_reviews_count,
        "sentiment": sentiment,
        "copies_sold_range": copies_sold_range,
        "url": url,
        "tags": tags,
    }


def _extract_appid(logo_url: str | None) -> int | None:
    if logo_url is None:
        return None

    match = CRE_APPID.search(logo_url)
    if not match:
        return None

    return int(match.group(1))
