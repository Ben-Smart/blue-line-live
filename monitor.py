import os
import re
import json
import requests
from bs4 import BeautifulSoup
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urljoin, quote

SOURCE = (
    "https://www.travelsouthyorkshire.com"
    "/en-gb/supertram/travel-alerts"
)

HEADERS = {"User-Agent": "BlueLineLive/1.0"}
STATE = Path("docs/status.json")

UNAVAILABLE = (
    "Blue Route disruption detected. "
    "Detailed information is temporarily unavailable. "
    "Tap Official service update to view the latest "
    "information and amended timetable."
)


def fetch(url):
    response = requests.get(
        url, headers=HEADERS, timeout=30
    )
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    page_text = soup.get_text(" ", strip=True).lower()

    blocked = any(phrase in page_text for phrase in [
        "made us think that you are a bot",
        "cannot process your request",
        "access denied",
        "verify you are human"
    ])

    if blocked:
        raise RuntimeError("Website blocked automated access")

    return soup


def notify(message, url):
    topic = os.environ["NTFY_TOPIC"]
    response = requests.post(
        "https://ntfy.sh/" + quote(topic, safe=""),
        data=message.encode("utf-8"),
        headers={
            "Title": "Blue Line Live",
            "Priority": "4",
            "Tags": "tram",
            "Click": url,
        },
        timeout=30,
    )
    response.raise_for_status()


def check():
    soup = fetch(SOURCE)
    pattern = re.compile(r"^Blue route\s*:", re.I)

    heading = next(
        (
            tag for tag in soup.find_all(
                ["h1", "h2", "h3", "h4", "h5", "a", "p"]
            )
            if pattern.match(tag.get_text(" ", strip=True))
        ),
        None,
    )

    if heading is None:
        raise RuntimeError("Blue Route status not found")

    status = heading.get_text(" ", strip=True)
    url = SOURCE
    details = status

    normal = re.search(
        r"^Blue route\s*:\s*(good service|normal service)\s*[.!]?$",
        status,
        re.I
    )

    if not normal:
        details = UNAVAILABLE

        link = heading.find("a", href=True)

        if not link:
            link = heading.find_parent("a", href=True)

        if not link:
            for anchor in soup.find_all("a", href=True):
                if "blue-route-status" in anchor["href"].lower():
                    link = anchor
                    break

        if link:
            url = urljoin(SOURCE, link["href"])

            try:
                article = fetch(url)
                title = article.find("h1")

                if title:
                    lines = []

                    for tag in title.find_all_next(
                        ["p", "li", "h2", "h3"]
                    ):
                        text = tag.get_text(" ", strip=True)

                        if re.search(
                            r"nearest bus stops|use your tram ticket|"
                            r"get help|contact us|footer",
                            text,
                            re.I
                        ):
                            break

                        if text:
                            lines.append(text)

                        if len(lines) >= 20:
                            break

                    details = "\n".join(lines) or UNAVAILABLE

            except (requests.RequestException, RuntimeError) as error:
                print("Article unavailable:", error)
                details = UNAVAILABLE

    previous = {}

    if STATE.exists():
        previous = json.loads(
            STATE.read_text(encoding="utf-8")
        )

    changed = (
        previous.get("status") != status
        or previous.get("details") != details
        or previous.get("url") != url
    )

    if changed:
        notify(
            "Blue Route update\n"
            "Your journey: Malin Bridge - Sheffield Station\n\n"
            + status + "\n\n" + details[:2500],
            url,
        )

    STATE.parent.mkdir(exist_ok=True)

    STATE.write_text(
        json.dumps({
            "status": status,
            "details": details,
            "url": url,
            "checked": datetime.now(timezone.utc).isoformat(),
        }, indent=2),
        encoding="utf-8",
    )

    print(status)
    print("Check complete. Changed:", changed)


if __name__ == "__main__":
    check()
