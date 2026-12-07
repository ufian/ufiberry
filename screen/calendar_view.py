"""Квадрат с календарём родительского плана (pplan): запрос данных по HTTP и рисование недель.

Стиль тёмной темы по образцу Google Calendar и Material Design: почти чёрный фон с лёгким синим оттенком,
приглушённые пастельные акценты (тон 200), числа без рамок, точки событий под числом, сегодня в белом кружке,
тонкие линии между неделями и приподнятая карточка с повесткой внизу.
"""
import datetime
import functools
import glob
import json
import math
import os
import threading
import time
import urllib.request

from PIL import Image, ImageDraw, ImageFont

URL = os.environ.get("CALENDAR_URL", "http://192.168.1.99:8090/screen/calendar?weeks=6")
TOKEN_FILE = os.environ.get("CALENDAR_TOKEN_FILE", "/run/secrets/calendar_token")
REFRESH = int(os.environ.get("CALENDAR_REFRESH", "300"))  # план меняется редко
RETRY = 60
ROWS = int(os.environ.get("CALENDAR_ROWS", "4"))  # недель в сетке; ниже остаётся место для выезда и событий
# Цветом выделены только дни этого родителя (ID в pplan), остальные дни без заливки и без подписей.
PARENT = os.environ.get("CALENDAR_PARENT", "misha")
# В будни, когда вечером дети с PARENT, считаем время до выезда за ними.
PICKUP = os.environ.get("PICKUP_TIME", "17:10")

MONTHS = ("январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь")
SHORT = ("янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек")
WEEKDAYS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")

BACKGROUND, SURFACE, HAIRLINE = (18, 19, 24), (31, 33, 42), (42, 44, 56)
TEXT, MUTED, MUTED_PAST, WEEK_TEXT = (232, 234, 244), (168, 173, 190), (98, 102, 118), (122, 127, 146)
WEEKDAY, WEEKEND, TODAY, INK = (150, 155, 172), (242, 139, 130), (255, 255, 255), (10, 36, 52)
PAST_INK = (190, 205, 228)
CALM, CALM_INK, WARN, WARN_INK, ALERT = (52, 56, 76), (203, 213, 255), (250, 204, 92), (60, 40, 10), (211, 47, 47)
RADIUS = 16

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


def now():
    return datetime.datetime.now()


def pickup_left(data, moment=None):
    """Секунд до выезда за детьми; None, если сегодня не будний день с детьми у PARENT или время вышло."""
    moment = moment or now()
    if not data or moment.weekday() >= 5:
        return None
    day = next((x for x in data["days"] if x["date"] == moment.date().isoformat()), None)
    if not day or PARENT not in day["after"].values():
        return None
    hour, minute = map(int, PICKUP.split(":"))
    left = (moment.replace(hour=hour, minute=minute, second=0, microsecond=0) - moment).total_seconds()
    return math.ceil(left) if left > 0 else None


def short_date(day, today):
    delta = (day - today).days
    return "сегодня" if delta == 0 else "завтра" if delta == 1 else f"{day.day} {SHORT[day.month - 1]}"


def when(start, end, today):
    if start <= today:
        return "сегодня" if end == today else "до " + short_date(end, today)
    if start == end:
        return short_date(start, today)
    if (start.month, start.year) == (end.month, end.year) and (start - today).days > 1:
        return f"{start.day}–{end.day} {SHORT[end.month - 1]}"
    return f"{short_date(start, today)} – {short_date(end, today)}"


def upcoming(data, today):
    """Ближайшие события: подпись когда, название и цвет; уже закончившиеся пропускаются."""
    result = []
    for event in (data or {}).get("upcoming_events", []):
        start, end = datetime.date.fromisoformat(event["start"]), datetime.date.fromisoformat(event["end"])
        if end >= today:
            result.append({"when": when(start, end, today), "title": event["title"], "color": event["color"]})
    return result



@functools.lru_cache(maxsize=None)
def font(size, weight=800):
    """Круглый Nunito нужной жирности; без него обычный DejaVu."""
    for path in glob.glob("/usr/share/fonts/nunito/nunito-wght.*"):
        chosen = ImageFont.truetype(path, size)
        chosen.set_variation_by_axes([weight])
        return chosen
    for root in ("/usr/share/fonts/truetype/dejavu/", "/usr/share/fonts/dejavu/"):
        if os.path.isdir(root):
            return ImageFont.truetype(root + ("DejaVuSans-Bold.ttf" if weight >= 600 else "DejaVuSans.ttf"), size)
    return ImageFont.load_default(size=size)


def hex_color(text):
    return tuple(int(text[i:i + 2], 16) for i in (1, 3, 5))


def soft(color, share=0.5):
    """Акцент в тоне 200: цвет родителя разбавлен белым, чтобы не «вибрировать» на тёмном фоне."""
    return tuple(round(c + (255 - c) * share) for c in color)


def fade(color, share=0.45):
    """Прошедшие дни приглушены: цвет смешивается с фоном."""
    return tuple(round(c * share + b * (1 - share)) for c, b in zip(color, BACKGROUND))


def draw(size, data):
    img = Image.new("RGB", (size, size), BACKGROUND)
    d = ImageDraw.Draw(img)
    if not data:
        d.text((size / 2, size / 2), "Календарь:\nнет данных", font=font(26), fill=WEEK_TEXT, anchor="mm", align="center")
        return img

    today = datetime.date.fromisoformat(data["today"])
    mine = soft(hex_color(data["parent_colors"][PARENT])) if PARENT in data["parent_colors"] else (196, 182, 232)
    children = list(data["children"])
    margin, week_col, title_h, head_h = 4, 26, 36, 20
    cell_w = (size - 2 * margin - week_col) // 7
    width, pitch = cell_w - 3, 62
    cell_h = pitch - 4
    rows = min(ROWS, len(data["days"]) // 7)
    left, grid_top = margin + week_col, margin + title_h + head_h

    # Заголовок: месяц крупно, год приглушённо.
    month = MONTHS[today.month - 1].capitalize()
    d.text((margin + 4, margin + title_h / 2), month, font=font(28), fill=TEXT, anchor="lm")
    d.text((margin + 12 + d.textlength(month, font=font(28)), margin + title_h / 2 + 3), str(today.year),
           font=font(22, 700), fill=WEEK_TEXT, anchor="lm")
    for column, name in enumerate(WEEKDAYS):
        d.text((left + column * cell_w + width / 2, margin + title_h + head_h / 2), name, font=font(14),
               fill=WEEKDAY if column < 5 else WEEKEND, anchor="mm")

    for index, day_data in enumerate(data["days"][:rows * 7]):
        row, column = divmod(index, 7)
        day = datetime.date.fromisoformat(day_data["date"])
        x0, y0 = left + column * cell_w, grid_top + row * pitch
        if column == 0:
            d.text((margin + week_col / 2 - 2, y0 + cell_h / 2), str(day.isocalendar()[1]), font=font(12, 700),
                   fill=WEEK_TEXT, anchor="mm")
            d.line((margin, y0 + cell_h + 2, left + 7 * cell_w - 4, y0 + cell_h + 2), fill=HAIRLINE, width=1)
        past = day < today
        pairs = [(day_data["before"][c], day_data["after"][c]) for c in children]
        together = len(set(pairs)) == 1
        owners = {parent for pair in pairs for parent in pair}

        # Заливка только там, где ребёнок с PARENT: половины клетки показывают передачу, полосы разных детей.
        mask = Image.new("L", (width, cell_h), 0)
        md = ImageDraw.Draw(mask)
        band = (cell_h + 1) // len(children)
        for i, (before, after) in enumerate(pairs[:1] if together else pairs):
            top, bottom = (0, cell_h - 1) if together else (i * band, min(cell_h - 1, (i + 1) * band - 1))
            if before == PARENT:
                md.rectangle((0, top, width // 2 - 1, bottom), fill=255)
            if after == PARENT:
                md.rectangle((width // 2, top, width - 1, bottom), fill=255)
        rounded = Image.new("L", (width, cell_h), 0)
        ImageDraw.Draw(rounded).rounded_rectangle((0, 0, width - 1, cell_h - 1), radius=RADIUS, fill=255)
        mask = Image.composite(mask, Image.new("L", mask.size, 0), rounded)
        img.paste(fade(mine) if past else mine, (x0, y0), mask)

        center = (x0 + width / 2, y0 + cell_h / 2 - 2)
        mixed = PARENT in owners and len(owners) > 1  # и залитая, и пустая часть: число должно читаться на обеих
        ink = (PAST_INK if past else INK) if PARENT in owners else MUTED_PAST if past else MUTED
        if day == today:
            d.ellipse((center[0] - 22, center[1] - 22, center[0] + 22, center[1] + 22), fill=TODAY)
            ink, mixed = INK, False
        d.text(center, str(day.day), font=font(28, 700), fill=TODAY if mixed else ink, anchor="mm",
               stroke_width=3 if mixed else 0, stroke_fill=INK)
        if day.day == 1:
            d.text((x0 + 6, y0 + 3), SHORT[day.month - 1], font=font(11, 700), fill=ink, anchor="la")
        # События: цветные точки под числом.
        colors = day_data["events"][:3]
        for i, color in enumerate(colors):
            cx = x0 + width / 2 + (i - (len(colors) - 1) / 2) * 11
            d.ellipse((cx - 4, y0 + cell_h - 13, cx + 4, y0 + cell_h - 5), fill=hex_color(color), outline=BACKGROUND)

    # Повестка: приподнятая карточка с плашкой выезда за детьми (по будням) и ближайшими событиями.
    moment = now()
    left_s = pickup_left(data, moment)
    events = upcoming(data, moment.date())
    if left_s or events:
        pad, line = 8, 28
        top = grid_top + rows * pitch + 2
        d.rounded_rectangle((margin, top, size - margin - 1, size - margin - 1), radius=RADIUS, fill=SURFACE)
        y = top + pad
        if left_s:
            # Чем ближе выезд, тем тревожнее цвет плашки.
            fill, ink = (ALERT, TODAY) if left_s <= 20 * 60 else (WARN, WARN_INK) if left_s <= 60 * 60 else (CALM, CALM_INK)
            remaining = f"{left_s // 3600} ч {left_s % 3600 // 60:02d} мин" if left_s >= 3600 else "%02d:%02d" % divmod(left_s, 60)
            text = f"В {PICKUP} за детьми · {remaining}"
            d.rounded_rectangle((margin + pad, y, size - margin - pad - 1, y + 36), radius=12, fill=fill)
            chosen = font(22)
            while d.textlength(text, font=chosen) > size - 2 * (margin + pad) - 20 and chosen.size > 12:
                chosen = font(chosen.size - 1)
            d.text((size / 2, y + 18), text, font=chosen, fill=ink, anchor="mm")
            y += 44
        capacity = max(0, (size - margin - pad - y) // line)
        shown = events[:capacity] if len(events) <= capacity else events[:max(0, capacity - 1)]
        for event in shown:
            label = f"{event['when']} · {event['title']}"
            while d.textlength(label, font=font(22, 700)) > size - 2 * (margin + pad) - 34 and len(label) > 8:
                label = label[:-2].rstrip() + "…"
            d.ellipse((margin + pad + 4, y + line / 2 - 6, margin + pad + 16, y + line / 2 + 6), fill=hex_color(event["color"]))
            d.text((margin + pad + 28, y + line / 2), label, font=font(22, 700), fill=TEXT, anchor="lm")
            y += line
        if len(shown) < len(events):
            d.text((margin + pad + 28, y + line / 2), f"и ещё {len(events) - len(shown)}", font=font(20, 700), fill=WEEK_TEXT, anchor="lm")
    return img
