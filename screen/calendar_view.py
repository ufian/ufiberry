"""Квадрат с календарём родительского плана (pplan): запрос данных по HTTP и милое рисование недель."""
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
# Цветом выделены только дни этого родителя (ID в pplan), остальные клетки нейтральные и без подписей.
PARENT = os.environ.get("CALENDAR_PARENT", "misha")
# В будни, когда вечером дети с PARENT, считаем время до выезда за ними.
PICKUP = os.environ.get("PICKUP_TIME", "17:10")

MONTHS = ("январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь")
SHORT = ("янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек")
WEEKDAYS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")

# Ягодно-сливовый фон, цвета родителей разбавлены белым до пастельных, текст тёмно-сливовый.
BACKGROUND, EMPTY, PLUM = (34, 24, 52), (62, 48, 86), (74, 46, 102)
WEEK_TEXT, WEEKDAY, WEEKEND, TODAY = (150, 132, 182), (196, 182, 232), (255, 160, 196), (255, 255, 255)
RADIUS = 14

MUTED, MUTED_PAST, PAST_INK = (150, 132, 182), (104, 90, 134), (190, 205, 228)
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


def soft(color, share=0.4):
    """Пастельный вариант цвета родителя: разбавлен белым."""
    return tuple(round(c + (255 - c) * share) for c in color)


def fade(color, share=0.5):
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
    margin, week_col, title_h, head_h = 4, 26, 32, 20
    cell_w = (size - 2 * margin - week_col) // 7
    pitch = 66
    rows = min(ROWS, len(data["days"]) // 7)
    cell_h = pitch - 4
    width = cell_w - 3
    left, grid_top = margin + week_col, margin + title_h + head_h

    # Заголовок: только месяц, без подписей родителей.
    d.text((margin + 4, margin + title_h / 2), f"{MONTHS[today.month - 1].capitalize()} {today.year}",
           font=font(24), fill=(255, 255, 255), anchor="lm")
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
        past = day < today

        def color(parent):
            if parent != PARENT:
                return EMPTY
            return fade(mine) if past else mine

        pairs = [(day_data["before"][c], day_data["after"][c]) for c in children]
        together = len(set(pairs)) == 1
        # Клетка собирается в отдельной картинке, чтобы скруглить углы и добавить «конфетную» тень снизу.
        patch = Image.new("RGB", (width, cell_h))
        pd = ImageDraw.Draw(patch)
        band = (cell_h + 1) // len(children)
        for i, (before, after) in enumerate(pairs if not together else pairs[:1]):
            top, bottom = (0, cell_h - 1) if together else (i * band, min(cell_h - 1, (i + 1) * band - 1))
            pd.rectangle((0, top, width // 2 - 1, bottom), fill=color(before))
            pd.rectangle((width // 2, top, width - 1, bottom), fill=color(after))
        shade = patch.crop((0, cell_h - 3, width, cell_h)).point(lambda v: int(v * 0.8))
        patch.paste(shade, (0, cell_h - 3))
        mask = Image.new("L", (width, cell_h), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, width - 1, cell_h - 1), radius=RADIUS, fill=255)
        img.paste(patch, (x0, y0), mask)

        bounds = (x0, y0, x0 + width - 1, y0 + cell_h - 1)
        # Число крупно и по центру; на тёмных нейтральных клетках оно приглушено.
        center = (x0 + width / 2, y0 + cell_h / 2)
        owners = {parent for pair in pairs for parent in pair}
        mixed = PARENT in owners and len(owners) > 1  # в клетке и цветная, и нейтральная часть
        ink = (PAST_INK if past else PLUM) if PARENT in owners else MUTED_PAST if past else MUTED
        if day == today:
            d.ellipse((center[0] - 23, center[1] - 23, center[0] + 23, center[1] + 23), fill=TODAY)
            ink, mixed = PLUM, False
        # Белое число с тёмной каймой читается и на цветной, и на тёмной половине.
        d.text(center, str(day.day), font=font(30), fill=TODAY if mixed else ink, anchor="mm",
               stroke_width=3 if mixed else 0, stroke_fill=PLUM)
        if day.day == 1:
            d.text((center[0], y0 + cell_h - 4), SHORT[day.month - 1], font=font(11, 700), fill=ink, anchor="ms")
        if day_data["events"]:
            d.rounded_rectangle(bounds, radius=RADIUS, outline=hex_color(day_data["events"][0]), width=2)
        if day == today:
            d.rounded_rectangle(bounds, radius=RADIUS, outline=TODAY, width=3)
    
    # Подвал: плашка выезда за детьми (по будням) и ближайшие события.
    moment = now()
    y = grid_top + rows * pitch + 2
    left_s = pickup_left(data, moment)
    if left_s:
        # Чем ближе выезд, тем тревожнее цвет плашки.
        fill, ink = ((215, 35, 35), TODAY) if left_s <= 20 * 60 else ((255, 200, 90), (60, 40, 20)) if left_s <= 60 * 60 else ((236, 228, 250), PLUM)
        remaining = f"{left_s // 3600} ч {left_s % 3600 // 60:02d} мин" if left_s >= 3600 else "%02d:%02d" % divmod(left_s, 60)
        text = f"В {PICKUP} за детьми · {remaining}"
        d.rounded_rectangle((margin, y, size - margin, y + 38), radius=14, fill=fill)
        chosen = font(22)
        while d.textlength(text, font=chosen) > size - 2 * margin - 20 and chosen.size > 12:
            chosen = font(chosen.size - 1)
        d.text((size / 2, y + 19), text, font=chosen, fill=ink, anchor="mm")
        y += 44
    events = upcoming(data, moment.date())
    line = 30
    capacity = max(0, (size - margin - y) // line)
    shown = events[:capacity] if len(events) <= capacity else events[:max(0, capacity - 1)]
    for event in shown:
        label = f"{event['when']} · {event['title']}"
        while d.textlength(label, font=font(22)) > size - 2 * margin - 34 and len(label) > 8:
            label = label[:-2].rstrip() + "…"
        d.ellipse((margin + 5, y + line / 2 - 7, margin + 19, y + line / 2 + 7), fill=event["color"])
        d.text((margin + 28, y + line / 2), label, font=font(22), fill=(232, 224, 250), anchor="lm")
        y += line
    if len(shown) < len(events):
        d.text((margin + 28, y + line / 2), f"и ещё {len(events) - len(shown)}", font=font(20, 700), fill=WEEK_TEXT, anchor="lm")
    return img
