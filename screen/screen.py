"""Полноэкранный статус присутствия (MTD085-ZB + климат с ZG-204ZV): Zigbee2MQTT (WebSocket) -> широкий USB-экран 1920×462."""
import functools
import json
import math
import os
import signal
import threading
import time

import websocket
from PIL import Image, ImageDraw, ImageFont

import calendar_view
import trofeo

URL = os.environ.get("Z2M_URL", "ws://192.168.1.99:8080/api")
IEEE = os.environ.get("SENSOR", "0xa4c138760471a30d")  # присутствие: MTD085-ZB
# У MTD085-ZB нет температуры и влажности, их берём со старого ZG-204ZV.
CLIMATE = os.environ.get("CLIMATE_SENSOR", "0xa4c138563ed6a848")
# У экрана нет управления подсветкой, поэтому затемняется сама картинка: линейно между точками (лк, %).
LUX_MIN, LEVEL_MIN = 30, 25
LUX_MAX, LEVEL_MAX = 350, 85
LEVEL_STEP = 4  # не больше стольких % за секунду, чтобы яркость менялась плавно
# Приход днём после долгого перерыва включает подсветку, как при освещённости BOOST_LUX, пока человек не уйдёт.
BOOST_LUX = int(os.environ.get("BOOST_LUX", "500"))
BOOST_AFTER = int(os.environ.get("BOOST_AFTER_HOURS", "3")) * 3600
BOOST_FROM, BOOST_TO = int(os.environ.get("BOOST_FROM", "7")), int(os.environ.get("BOOST_TO", "21"))
# Сколько человек был на месте за сутки (сутки начинаются в 03:00); значение переживает перезапуск контейнера.
DAY_START_HOUR = 3
TOTAL_FILE = os.environ.get("TOTAL_FILE", "/state/total.json")
# Датчик ещё какое-то время «видит» ушедшего человека: при каждом долгом (дольше HOLD) пропадании вычитаем эти секунды.
PRESENCE_LAG = int(os.environ.get("PRESENCE_LAG_SECONDS", "30"))
# Временная ручная яркость: число в этом файле заменяет яркость по освещённости.
OVERRIDE = os.environ.get("OVERRIDE_FILE", "/tmp/brightness")
PERIOD = 0.5  # кадр нужно повторять, иначе панель возвращается к заставке
FLIP = os.environ.get("FLIP") == "1"
LIMIT = int(os.environ.get("LIMIT_MINUTES", "58")) * 60
# Отсчёт начинается заново, если никого не было столько секунд.
RESET_AFTER = int(os.environ.get("RESET_AFTER", "60"))
# Датчик иногда теряет неподвижного человека: паузы короче этой не меняют фон.
HOLD = int(os.environ.get("HOLD", "25"))
# Debian кладёт DejaVu в truetype/dejavu, Alpine в dejavu.
FONTS = next((d for d in ("/usr/share/fonts/truetype/dejavu/", "/usr/share/fonts/dejavu/") if os.path.isdir(d)),
             "/usr/share/fonts/truetype/dejavu/")
BAR = 64  # высота верхней полосы состояния

state = {"name": IEEE, "data": {}, "climate_name": CLIMATE, "climate": {}, "ws": False, "bridge": True, "since": None,
         "start": None, "left": None, "updated": None, "absent_since": None, "boost": False,
         "total": 0.0, "total_day": None, "tick": None, "was_present": None}
lock = threading.Lock()


def on_message(_ws, raw):
    msg = json.loads(raw)
    topic, payload = msg.get("topic"), msg.get("payload")
    with lock:
        if topic == "bridge/devices":
            for dev in payload:
                for key, ieee in (("name", IEEE), ("climate_name", CLIMATE)):
                    if dev.get("ieee_address") == ieee:
                        state[key] = dev.get("friendly_name", ieee)
        elif topic == "bridge/state":
            state["bridge"] = payload.get("state") == "online"
        elif topic == state["name"] and isinstance(payload, dict):
            old = state["data"].get("occupancy")
            new = payload.get("occupancy", old)
            # Время смены известно, только если мы сами её увидели.
            if old is not None and new != old:
                state["since"] = time.time()
            state["data"].update(payload)
            state["updated"] = time.monotonic()
            track(new, state["updated"])
            watch_arrival(payload.get("occupancy"), state["updated"])
        elif topic == state["climate_name"] and isinstance(payload, dict):
            state["climate"].update(payload)


def track(presence, now):
    """Начало отсчёта и момент ухода. Вызывается под lock."""
    if presence:
        gone = state["left"] is not None and now - state["left"] >= RESET_AFTER
        if state["start"] is None or gone:
            state["start"] = now
        state["left"] = None
    elif presence is not None and state["start"] is not None and state["left"] is None:
        state["left"] = now


def watch_arrival(occupied, now):
    """Приход после долгого перерыва в дневные часы включает усиленную подсветку. Вызывается под lock."""
    if occupied is False and state["absent_since"] is None:
        state["absent_since"] = now
    elif occupied is True:
        away = state["absent_since"]
        if away is not None and now - away >= BOOST_AFTER and BOOST_FROM <= time.localtime().tm_hour < BOOST_TO:
            state["boost"] = True
        state["absent_since"] = None


def day_key(moment=None):
    """Дата суток, которые начинаются в 03:00: в 02:59 это ещё вчера."""
    return time.strftime("%Y-%m-%d", time.localtime((time.time() if moment is None else moment) - DAY_START_HOUR * 3600))


def present_now(now):
    """Человек на месте с учётом коротких пропаданий датчика; вызывается под lock."""
    raw = state["data"].get("occupancy")
    if not (state["ws"] and state["bridge"]) or raw is None:
        return False
    return raw is True or (state["left"] is not None and now - state["left"] < HOLD)


def update_total(now):
    """Добавляет время с прошлого вызова к суммарному присутствию за сутки; вызывается каждый кадр."""
    key = day_key()
    with lock:
        if state["total_day"] != key:
            state["total_day"], state["total"] = key, 0.0
        last, state["tick"] = state["tick"], now
        present = present_now(now)
        if last is not None and present:
            state["total"] += min(now - last, 5)  # долгая пауза цикла не должна дать скачок
        # Пропадание затянулось дольше HOLD: человек правда ушёл, а датчик ещё держал присутствие.
        if state["was_present"] and not present and state["ws"] and state["bridge"] and state["data"].get("occupancy") is False:
            state["total"] = max(0.0, state["total"] - PRESENCE_LAG)
        state["was_present"] = present


def total_label(seconds):
    return f"Сегодня {int(seconds) // 3600}:{int(seconds) % 3600 // 60:02d}"


def save_total():
    with lock:
        data = {"day": state["total_day"], "seconds": round(state["total"])}
    try:
        os.makedirs(os.path.dirname(TOTAL_FILE), exist_ok=True)
        tmp = TOTAL_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, TOTAL_FILE)
    except OSError as e:
        print("счётчик присутствия не сохранён:", e, flush=True)


def load_total():
    """Восстанавливает счётчик после перезапуска, если файл за те же сутки."""
    try:
        with open(TOTAL_FILE) as f:
            saved = json.load(f)
        if saved.get("day") == day_key():
            with lock:
                state["total_day"], state["total"] = saved["day"], float(saved["seconds"])
    except (OSError, ValueError, KeyError, TypeError):
        pass


def countdown(seconds):
    sign = "−" if seconds < 0 else ""
    return "%s%02d:%02d" % (sign, *divmod(abs(seconds), 60))


def target_level(lux):
    if lux is None:
        return LEVEL_MAX
    share = (min(max(lux, LUX_MIN), LUX_MAX) - LUX_MIN) / (LUX_MAX - LUX_MIN)
    return round(LEVEL_MIN + share * (LEVEL_MAX - LEVEL_MIN))


def next_level(current, target):
    return current + max(-LEVEL_STEP, min(LEVEL_STEP, target - current))


def illuminance():
    with lock:
        return state["data"].get("illuminance")


def effective_lux():
    """Освещённость для яркости: BOOST_LUX после прихода, пока человек не уйдёт на RESET_AFTER секунд, иначе настоящая."""
    with lock:
        gone = state["absent_since"]
        if state["boost"] and gone is not None and time.monotonic() - gone >= RESET_AFTER:
            state["boost"] = False
        return BOOST_LUX if state["boost"] else state["data"].get("illuminance")


def wanted_level():
    try:
        with open(OVERRIDE) as f:
            return min(max(int(f.read()), 1), 100)
    except (OSError, ValueError):
        return target_level(effective_lux())


def listen():
    def opened(_ws):
        with lock:
            state["ws"] = True

    while True:
        app = websocket.WebSocketApp(URL, on_open=opened, on_message=on_message)
        app.run_forever(ping_interval=20, ping_timeout=10)
        with lock:
            state["ws"] = False
        time.sleep(3)


def dimmed(img, level):
    if level >= 100:
        return img
    return img.point([v * level // 100 for v in range(256)] * 3)


@functools.lru_cache(maxsize=None)
def font(size, bold=False):
    return ImageFont.truetype(FONTS + ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"), size)


def fitted(draw, text, width, size, bold=True):
    while size > 10 and draw.textlength(text, font=font(size, bold)) > width:
        size -= 2
    return font(size, bold)


def render(w, h, level=None):
    with lock:
        data = dict(state["data"])
        climate = dict(state["climate"])
        online = state["ws"] and state["bridge"]
        since = state["since"]
        start, left = state["start"], state["left"]
        updated = state["updated"]
        total = state["total"]

    now = time.monotonic()
    raw = data.get("occupancy")
    # Короткую паузу показываем только в углу, а экран считает, что человек на месте.
    held = raw is False and left is not None and now - left < HOLD
    presence = True if held else raw
    area = w - h  # справа квадрат с календарём на всю высоту, остальное занимает таймер
    size, resetting = 190, False
    if not online:
        bg, title = (70, 70, 70), "НЕТ СВЯЗИ"
    elif presence is None:
        bg, title = (40, 60, 90), "ЖДУ ДАННЫЕ"
    elif presence:
        remaining = LIMIT - int(now - start)
        bg = (170, 25, 25) if remaining < 0 else (20, 130, 60)
        title, size = countdown(remaining), 300
    else:
        bg, title = (0, 0, 0), "НИКОГО"
        if start is not None and left is not None and now - left < RESET_AFTER:
            # Сколько осталось до того, как отсчёт начнётся заново.
            title, size = countdown(math.ceil(RESET_AFTER - (now - left))), 300
            resetting = True

    img = Image.new("RGB", (w, h), bg)
    d = ImageDraw.Draw(img)
    mx = 32
    white, soft = (255, 255, 255), (200, 210, 215)

    # Верхняя полоса: что говорит датчик прямо сейчас.
    color, count, distance = (90, 90, 90), "—", "—"
    if online and raw is not None:
        color = (0, 180, 75) if raw else (215, 35, 35)
        count = f"{int(now - updated)} с"
        if raw and data.get("target_distance") is not None:
            distance = f"{data['target_distance']} м"
    d.rectangle((0, 0, area - 1, BAR - 1), fill=color)
    # Белая черта отделяет полосу от фона близкого цвета.
    d.line((0, BAR - 1, area - 1, BAR - 1), fill=white, width=1)
    big, mid = font(40, True), BAR // 2
    d.text((mx, mid), count, font=big, fill=white, anchor="lm")
    d.text((area / 2, mid), distance, font=big, fill=white, anchor="mm")
    d.text((area * 0.27, mid), total_label(total), font=big, fill=white, anchor="mm")
    d.text((area - mx, mid), time.strftime("%H:%M:%S"), font=big, fill=white, anchor="rm")
    if level is not None:
        d.text((area * 0.72, mid), f"Яркость {level}%", font=big, fill=white, anchor="mm")

    # За два часа до выезда за детьми остаток экрана делится пополам: слева таймер присутствия, справа отсчёт до выезда.
    left_s = calendar_view.pickup_left(calendar_view.current(), calendar_view.now())
    pickup = bool(left_s and left_s <= calendar_view.PICKUP_SHOW)
    read_h = 60
    half = area // 2
    own = half if pickup else area  # ширина части, где стоит таймер присутствия
    zone = h - read_h - BAR
    note = None
    if online and since and not presence:
        note = "до сброса таймера" if resetting else "с " + time.strftime("%H:%M:%S", time.localtime(since))
    if presence is not None and online:
        size = min(size, int((zone - (64 if note else 36)) / 0.73))
    center = BAR + (zone - (40 if note else 0)) / 2
    d.text((own / 2, center), title, font=fitted(d, title, own - 2 * mx, size), fill=white, anchor="mm")
    if note:
        d.text((own / 2, h - read_h - 20), note, font=fitted(d, note, own - 2 * mx, 32, False), fill=soft, anchor="mm")

    cells = [("Температура", climate.get("temperature"), "°C"),
             ("Влажность", climate.get("humidity"), "%"),
             ("Освещённость", data.get("illuminance"), "лк"),
             ("Сигнал", data.get("linkquality"), "")]
    cw = area / len(cells)
    for i, (label, value, unit) in enumerate(cells):
        text = "—" if value is None or not online else f"{value} {unit}".strip()
        label_font, value_font = font(24), fitted(d, text, cw * 0.45, 36)
        gap = 10
        total = d.textlength(label, font=label_font) + gap + d.textlength(text, font=value_font)
        x, y = cw * (i + 0.5) - total / 2, h - read_h / 2
        d.text((x, y), label, font=label_font, fill=soft, anchor="lm")
        d.text((x + d.textlength(label, font=label_font) + gap, y), text, font=value_font, fill=white, anchor="lm")

    if pickup:
        fill, ink = ((calendar_view.ALERT, white) if left_s <= 20 * 60 else (calendar_view.WARN, calendar_view.WARN_INK)
                     if left_s <= 60 * 60 else (calendar_view.CALM, calendar_view.CALM_INK))
        # В последние минуты панель мерцает раз в секунду (полсекунды цвета инвертированы), но только когда человек на месте.
        if presence and left_s <= calendar_view.PICKUP_BLINK and int(time.time() * 2) % 2 == 0:
            fill, ink = ink, fill
        left, top, right, bottom = half + 8, BAR + 8, area - 8, h - read_h - 8
        d.rounded_rectangle((left, top, right, bottom), radius=28, fill=fill)
        remaining = "%d:%02d:%02d" % (left_s // 3600, left_s % 3600 // 60, left_s % 60) if left_s >= 3600 else "%02d:%02d" % divmod(left_s, 60)
        middle = (left + right) / 2
        d.text((middle, top + 40), f"Выезд за детьми в {calendar_view.PICKUP}", font=fitted(d, "Выезд за детьми в 00:00", right - left - 40, 34),
               fill=ink, anchor="mm")
        d.text((middle, (top + bottom) / 2 + 22), remaining, font=fitted(d, remaining, right - left - 40, 190), fill=ink, anchor="mm")

    img.paste(calendar_view.draw(h, calendar_view.current()), (area, 0))
    return img


def main():
    stop = threading.Event()
    # Выходим только между кадрами, чтобы экран не остался посреди передачи.
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    threading.Thread(target=listen, daemon=True).start()
    threading.Thread(target=calendar_view.poll, args=(stop,), daemon=True).start()
    print(f"screen {trofeo.WIDTH}x{trofeo.HEIGHT} -> {URL}", flush=True)

    stop.wait(2)
    load_total()
    saved_at = time.monotonic()
    screen, level, ramped, shown, data = None, None, 0, None, None
    while not stop.is_set():
        update_total(time.monotonic())
        if time.monotonic() - saved_at >= 60:
            saved_at = time.monotonic()
            save_total()
        try:
            if screen is None:
                screen = trofeo.Screen()
                level, shown = wanted_level(), None
                print(f"экран подключён, яркость {level}% при {effective_lux()} лк", flush=True)
            if time.monotonic() - ramped >= 1:
                ramped = time.monotonic()
                wanted = wanted_level()
                new = next_level(level, wanted)
                if new != level and new == wanted:
                    print(f"яркость {new}% при {effective_lux()} лк", flush=True)
                level = new
            img = dimmed(render(trofeo.WIDTH, trofeo.HEIGHT, level), level)
            pixels = img.tobytes()
            # JPEG пересобираем только когда картинка изменилась, а отправляем каждый раз.
            if pixels != shown:
                shown, data = pixels, trofeo.encode(img, FLIP)
            screen.send(data)
        except OSError as e:
            print("экран:", e, flush=True)
            if screen:
                screen.close()
                screen = None
            stop.wait(5)
            continue
        stop.wait(PERIOD - time.time() % PERIOD)
    save_total()
    if screen:
        screen.close()


if __name__ == "__main__":
    main()
