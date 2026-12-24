#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Забирает отзывы и рейтинг с Яндекс Карт и обновляет reviews-data.js.

Запускается автоматически из GitHub Actions (.github/workflows/update-reviews.yml)
по расписанию, но можно запустить и руками:

    python3 scripts/fetch_reviews.py

Если Яндекс не ответил или отдал неожиданную разметку — файл не трогается,
скрипт завершается с кодом 0, сайт продолжает жить на прошлых данных.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

ORG_ID = "222354954982"
URL = "https://yandex.ru/maps-reviews-widget/%s?comments" % ORG_ID

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_FILE = os.path.join(REPO_ROOT, "reviews-data.js")

MSK = timezone(timedelta(hours=3))  # Москва, без перехода на летнее время

MONTHS = [
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
]

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


def fetch_html():
    """Скачивает HTML официального виджета отзывов."""
    request = urllib.request.Request(URL, headers={
        "User-Agent": USER_AGENT,
        "Accept-Language": "ru-RU,ru;q=0.9",
    })
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            if response.status != 200:
                print("Яндекс ответил статусом %s" % response.status)
                return None
            return response.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, urllib.error.HTTPError, OSError) as error:
        print("Не удалось скачать виджет: %s" % error)
        return None


def plain_text(value):
    """Убирает теги, раскрывает HTML-сущности, схлопывает пробелы."""
    value = re.sub(r"<br\s*/?>", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"<[^>]+>", " ", value)
    value = (
        value.replace("&nbsp;", " ")
        .replace("&laquo;", "«").replace("&raquo;", "»")
        .replace("&mdash;", "—").replace("&ndash;", "–")
        .replace("&quot;", '"').replace("&#39;", "'")
        .replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    )
    return re.sub(r"\s+", " ", value).strip()


def first_match(pattern, subject):
    match = re.search(pattern, subject, re.DOTALL)
    if not match:
        return ""
    return match.group(1) if match.groups() else match.group(0)


def human_date(value):
    """«5 дней назад» -> «19 декабря»."""
    now = datetime.now(MSK)
    match = re.match(r"^(\d+)\s+(?:день|дня|дней)\s+назад$", value)
    if match:
        shifted = now - timedelta(days=int(match.group(1)))
        return "%d %s" % (shifted.day, MONTHS[shifted.month - 1])
    if value == "вчера":
        shifted = now - timedelta(days=1)
        return "%d %s" % (shifted.day, MONTHS[shifted.month - 1])
    if value == "сегодня":
        return "%d %s" % (now.day, MONTHS[now.month - 1])
    return value


def parse(html):
    """Разбирает HTML виджета в структуру для сайта."""
    rating = plain_text(first_match(r'<p class="mini-badge__stars-count">(.*?)</p>', html))
    if not rating:
        print("Не нашёл рейтинг в разметке — похоже, Яндекс изменил вёрстку")
        return None

    counts_label = plain_text(first_match(r'<a class="mini-badge__rating"[^>]*>(.*?)</a>', html))

    blocks = re.findall(
        r'<div class="comment">(.*?)(?=<div class="comment">|<div class="badge__more-reviews-link-wrap"|</body>)',
        html,
        re.DOTALL,
    )

    reviews = []
    for block in blocks:
        name = plain_text(first_match(r'<p class="comment__name">(.*?)</p>', block))
        if not name:
            continue
        date = plain_text(first_match(r'<p class="comment__date">(.*?)</p>', block))
        stars_block = first_match(r'<div class="comment__stars">.*?</div>', block)
        text = plain_text(first_match(r'<p class="comment__text">(.*?)</p>', block))

        reviews.append({
            "name": name,
            "date": human_date(date),
            "stars": stars_block.count("stars-list__star"),
            "text": text,
        })

    if not reviews:
        print("Не нашёл отзывы в разметке — похоже, Яндекс изменил вёрстку")
        return None

    reviews_count = 0
    ratings_count = 0
    found = re.search(r"(\d+)\s*отзыв", counts_label)
    if found:
        reviews_count = int(found.group(1))
    found = re.search(r"(\d+)\s*оцен", counts_label)
    if found:
        ratings_count = int(found.group(1))

    now = datetime.now(MSK)

    return {
        "ok": True,
        "rating": rating,
        "ratingValue": float(rating.replace(",", ".")),
        "countsLabel": counts_label,
        "reviewsCount": reviews_count or len(reviews),
        "ratingsCount": ratings_count,
        "updatedLabel": "%d %s, %s" % (now.day, MONTHS[now.month - 1], now.strftime("%H:%M")),
        "updatedISO": now.isoformat(timespec="minutes"),
        "source": "https://yandex.ru/maps/org/gastrobar_leto/%s/reviews/" % ORG_ID,
        "reviews": reviews,
    }


def main():
    html = fetch_html()
    if not html:
        print("Оставляю reviews-data.js без изменений")
        return 0

    payload = parse(html)
    if not payload:
        print("Оставляю reviews-data.js без изменений")
        return 0

    body = json.dumps(payload, ensure_ascii=False, indent=2)
    content = (
        "/* Файл создаётся автоматически: scripts/fetch_reviews.py "
        "(GitHub Actions, .github/workflows/update-reviews.yml).\n"
        "   Руками не правим — при следующем запуске перезапишется. */\n"
        "window.LETO_REVIEWS = " + body + ";\n"
    )

    with open(OUT_FILE, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)

    print("Готово: рейтинг %s, отзывов %d, оценок %d, обновлено %s" % (
        payload["rating"],
        payload["reviewsCount"],
        payload["ratingsCount"],
        payload["updatedLabel"],
    ))
    return 0


if __name__ == "__main__":
    sys.exit(main())
