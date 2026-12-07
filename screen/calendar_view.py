"""Квадрат с календарём родительского плана (pplan): запрос данных по HTTP и рисование недель."""
import datetime
import json
import os
import threading
import time
import urllib.request

from PIL import Image, ImageDraw

URL = os.environ.get("CALENDAR_URL", "http://192.168.1.99:8090/screen/calendar?weeks=6")
TOKEN_FILE = os.environ.get("CALENDAR_TOKEN_FILE", "/run/secrets/calendar_token")
REFRESH = int(os.environ.get("CALENDAR_REFRESH", "300"))  # план меняется редко
RETRY = 60

MONTHS = ("январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь")
SHORT = ("янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек")
WEEKDAYS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")

BACKGROUND, EMPTY, WEEK_TEXT = (14, 22, 30), (44, 56, 66), (130, 145, 155)
INK, TODAY = (22, 45, 61), (255, 255, 255)

feed = {"data": None, "at": None, "error": None}
lock = threading.Lock()


def fetch(url=URL, token_file=TOKEN_FILE):
    with open(token_file) as f:
        token = f.read().strip()
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def poll(stop):
    """Обновляет календарь в фоне; при ошибке остаётся последнее удачное."""
    while not stop.is_set():
        try:
            data = fetch()
            with lock:
                feed.update(data=data, at=time.monotonic(), error=None)
            pause = REFRESH
        except (OSError, ValueError) as e:
            with lock:
                feed["error"] = str(e)
            print("календарь:", e, flush=True)
            pause = RETRY
        stop.wait(pause)


def current():
    with lock:
        return feed["data"]


def hex_color(text):
    return tuple(int(text[i:i + 2], 16) for i in (1, 3, 5))


def dim(color, share=0.45):
    """Прошедшие дни приглушены: цвет смешивается с фоном."""
    return tuple(round(c * share + b * (1 - share)) for c, b in zip(color, BACKGROUND))


def draw(size, data, font):
    img = Image.new("RGB", (size, size), BACKGROUND)
    d = ImageDraw.Draw(img)
    if not data:
        d.text((size / 2, size / 2), "Календарь: нет данных", font=font(26, True), fill=WEEK_TEXT, anchor="mm")
        return img

    today = datetime.date.fromisoformat(data["today"])
    colors = {p: hex_color(c) for p, c in data["parent_colors"].items()}
    children = list(data["children"])
    margin, week_col, title_h, head_h = 4, 26, 32, 20
    cell_w = (size - 2 * margin - week_col) // 7
    pitch = (size - margin - title_h - head_h - 6) // (len(data["days"]) // 7)
    cell_h = pitch - 4
    left, grid_top = margin + week_col, margin + title_h + head_h

    # Заголовок: месяц и подписи цветов родителей.
    d.text((margin, margin + title_h / 2), f"{MONTHS[today.month - 1].capitalize()} {today.year}",
           font=font(22, True), fill=(255, 255, 255), anchor="lm")
    x = size - margin
    for parent, name in reversed(list(data["parents"].items())):
        chip = font(15, True)
        width = int(d.textlength(name, font=chip)) + 16
        d.rounded_rectangle((x - width, margin + 5, x, margin + title_h - 5), radius=6, fill=colors[parent])
        d.text((x - width / 2, margin + title_h / 2), name, font=chip, fill=INK, anchor="mm")
        x -= width + 6
    for column, name in enumerate(WEEKDAYS):
        d.text((left + column * cell_w + cell_w / 2, margin + title_h + head_h / 2), name, font=font(14, True),
               fill=WEEK_TEXT if column < 5 else (230, 160, 90), anchor="mm")

    for index, day_data in enumerate(data["days"]):
        row, column = divmod(index, 7)
        day = datetime.date.fromisoformat(day_data["date"])
        x0, y0 = left + column * cell_w, grid_top + row * pitch
        x1, y1 = x0 + cell_w - 4, y0 + cell_h
        if column == 0:
            d.text((margin + week_col / 2 - 2, y0 + cell_h / 2), str(day.isocalendar()[1]), font=font(13), fill=WEEK_TEXT, anchor="mm")
        past = day < today

        def color(parent):
            if parent is None:
                return EMPTY
            return dim(colors[parent]) if past else colors[parent]

        def split(top, bottom, before, after):
            middle = (x0 + x1) // 2
            d.rectangle((x0, top, middle, bottom), fill=color(before))
            d.rectangle((middle + 1, top, x1, bottom), fill=color(after))

        pairs = [(day_data["before"][c], day_data["after"][c]) for c in children]
        together = len(set(pairs)) == 1
        if together:
            split(y0, y1, *pairs[0])
        else:
            # Дети различаются: каждому своя полоса по порядку из настроек pplan.
            band = (cell_h + 1) // len(children)
            for i, (before, after) in enumerate(pairs):
                split(y0 + i * band, min(y1, y0 + (i + 1) * band - 1), before, after)
                d.text((x1 - 3, y0 + i * band + band / 2), data["children"][children[i]][:1], font=font(12, True),
                       fill=INK, anchor="rm")
        d.text((x0 + 4, y0 + 1), str(day.day), font=font(20, True), fill=INK)
        if day.day == 1:
            d.text((x0 + 4, y1 - 3), SHORT[day.month - 1], font=font(12, True), fill=INK, anchor="ls")
        if day_data["events"]:
            d.rectangle((x0, y0, x1, y1), outline=hex_color(day_data["events"][0]), width=3)
        if day == today:
            inset = 3 if day_data["events"] else 0
            d.rectangle((x0 + inset, y0 + inset, x1 - inset, y1 - inset), outline=TODAY, width=2)
    return img
