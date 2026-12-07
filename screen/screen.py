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
         "start": None, "left": None, "updated": None}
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


def wanted_level():
    try:
        with open(OVERRIDE) as f:
            return min(max(int(f.read()), 1), 100)
    except (OSError, ValueError):
        return target_level(illuminance())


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
    d.text((area - mx, mid), time.strftime("%H:%M:%S"), font=big, fill=white, anchor="rm")
    if level is not None:
        d.text((area * 0.72, mid), f"Яркость {level}%", font=big, fill=white, anchor="mm")

    # В области таймера только отсчёт по датчику и показания; выезд за детьми и события живут в квадрате календаря.
    read_h = 60
    zone = h - read_h - BAR
    note = None
    if online and since and not presence:
        note = "до сброса таймера" if resetting else "с " + time.strftime("%H:%M:%S", time.localtime(since))
    if presence is not None and online:
        size = min(size, int((zone - (64 if note else 36)) / 0.73))
    center = BAR + (zone - (40 if note else 0)) / 2
    d.text((area / 2, center), title, font=fitted(d, title, area - 2 * mx, size), fill=white, anchor="mm")
    if note:
        d.text((area / 2, h - read_h - 20), note, font=font(32), fill=soft, anchor="mm")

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
    screen, level, ramped, shown, data = None, None, 0, None, None
    while not stop.is_set():
        try:
            if screen is None:
                screen = trofeo.Screen()
                level, shown = wanted_level(), None
                print(f"экран подключён, яркость {level}% при {illuminance()} лк", flush=True)
            if time.monotonic() - ramped >= 1:
                ramped = time.monotonic()
                wanted = wanted_level()
                new = next_level(level, wanted)
                if new != level and new == wanted:
                    print(f"яркость {new}% при {illuminance()} лк", flush=True)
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
    if screen:
        screen.close()


if __name__ == "__main__":
    main()
