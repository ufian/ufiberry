"""Полноэкранный статус присутствия (MTD085-ZB + климат с ZG-204ZV): Zigbee2MQTT (WebSocket) -> USB-экран Turing 3.5"."""
import json
import math
import os
import signal
import termios
import threading
import time

import websocket
from PIL import Image, ImageDraw, ImageFont

import turing

URL = os.environ.get("Z2M_URL", "ws://192.168.1.99:8080/api")
IEEE = os.environ.get("SENSOR", "0xa4c138760471a30d")  # присутствие: MTD085-ZB
# У MTD085-ZB нет температуры и влажности, их берём со старого ZG-204ZV.
CLIMATE = os.environ.get("CLIMATE_SENSOR", "0xa4c138563ed6a848")
# Яркость по освещённости: линейно между двумя точками (лк, %).
LUX_MIN, LEVEL_MIN = 30, 1
LUX_MAX, LEVEL_MAX = 350, 50
LEVEL_STEP = 2  # не больше стольких % за секунду, чтобы яркость менялась плавно
FLIP = os.environ.get("FLIP") == "1"
LIMIT = int(os.environ.get("LIMIT_MINUTES", "58")) * 60
# Отсчёт начинается заново, если никого не было столько секунд.
RESET_AFTER = int(os.environ.get("RESET_AFTER", "60"))
# Датчик иногда теряет неподвижного человека: паузы короче этой не меняют фон.
HOLD = int(os.environ.get("HOLD", "25"))
FONTS = "/usr/share/fonts/truetype/dejavu/"
BAR = 45  # высота верхней полосы состояния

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


def font(size, bold=False):
    return ImageFont.truetype(FONTS + ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"), size)


def fitted(draw, text, width, size, bold=True):
    while size > 10 and draw.textlength(text, font=font(size, bold)) > width:
        size -= 2
    return font(size, bold)


def render(w, h):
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
    size, resetting = h // 4, False
    if not online:
        bg, title = (70, 70, 70), "НЕТ СВЯЗИ"
    elif presence is None:
        bg, title = (40, 60, 90), "ЖДУ ДАННЫЕ"
    elif presence:
        remaining = LIMIT - int(now - start)
        bg = (170, 25, 25) if remaining < 0 else (20, 130, 60)
        title, size = countdown(remaining), h // 3
    else:
        bg, title = (0, 0, 0), "НИКОГО"
        if start is not None and left is not None and now - left < RESET_AFTER:
            # Сколько осталось до того, как отсчёт начнётся заново.
            title, size = countdown(math.ceil(RESET_AFTER - (now - left))), h // 3
            resetting = True

    img = Image.new("RGB", (w, h), bg)
    d = ImageDraw.Draw(img)
    mx, my = w // 24, h // 20
    white, soft = (255, 255, 255), (200, 210, 215)

    small = font(h // 18)
    # Верхняя полоса: что говорит датчик прямо сейчас.
    color, count, distance = (90, 90, 90), "—", "—"
    if online and raw is not None:
        color = (0, 180, 75) if raw else (215, 35, 35)
        count = f"{int(now - updated)} с"
        if raw and data.get("target_distance") is not None:
            distance = f"{data['target_distance']} м"
    d.rectangle((0, 0, w - 1, BAR - 1), fill=color)
    # Белая черта отделяет полосу от фона близкого цвета.
    d.line((0, BAR - 1, w - 1, BAR - 1), fill=white)
    big, mid = font(26, True), BAR // 2
    d.text((mx, mid), count, font=big, fill=white, anchor="lm")
    d.text((w / 2, mid), distance, font=big, fill=white, anchor="mm")
    d.text((w - mx, mid), time.strftime("%H:%M:%S"), font=small, fill=white, anchor="rm")

    d.text((w / 2, h * 0.34), title, font=fitted(d, title, w - 2 * mx, size), fill=white, anchor="mm")
    if online and since and not presence:
        note = "до сброса таймера" if resetting else "с " + time.strftime("%H:%M:%S", time.localtime(since))
        d.text((w / 2, h * 0.52), note, font=small, fill=soft, anchor="mm")

    cells = [("Температура", climate.get("temperature"), "°C"),
             ("Влажность", climate.get("humidity"), "%"),
             ("Освещённость", data.get("illuminance"), "лк")]
    cw = (w - 2 * mx) / len(cells)
    for i, (label, value, unit) in enumerate(cells):
        x = mx + cw * (i + 0.5)
        text = "—" if value is None or not online else f"{value} {unit}"
        d.text((x, h * 0.68), label, font=fitted(d, label, cw - 8, h // 20, False), fill=soft, anchor="mm")
        d.text((x, h * 0.80), text, font=fitted(d, text, cw - 8, h // 9), fill=white, anchor="mm")

    link = data.get("linkquality", "—")
    d.text((w / 2, h - my), f"Сигнал {link}", font=small, fill=soft, anchor="ms")
    return img


def main():
    stop = threading.Event()
    # Выходим только между кадрами, чтобы экран не остался посреди передачи.
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    threading.Thread(target=listen, daemon=True).start()
    print(f"screen {turing.WIDTH}x{turing.HEIGHT} -> {URL}", flush=True)

    stop.wait(2)
    screen, drawn = None, 0
    while not stop.is_set():
        try:
            if screen is None:
                screen, drawn = turing.Screen(target_level(illuminance()), FLIP), 0
                print(f"яркость {screen.level}% при {illuminance()} лк", flush=True)
            # Раз в 10 минут перерисовываем весь кадр на случай помех (это несколько секунд).
            full = screen.last is None or time.monotonic() - drawn > 600
            level = next_level(screen.level, target_level(illuminance()))
            if level != screen.level:
                screen.brightness(level)
                if level == target_level(illuminance()):
                    print(f"яркость {level}% при {illuminance()} лк", flush=True)
            started = time.monotonic()
            screen.show(render(turing.WIDTH, turing.HEIGHT), full)
            if full:
                if not drawn:
                    print(f"первый кадр за {time.monotonic() - started:.1f} с", flush=True)
                drawn = time.monotonic()
        except (OSError, termios.error) as e:
            print("экран:", e, flush=True)
            if screen:
                screen.close()
                screen = None
            stop.wait(5)
            continue
        stop.wait(1 - time.time() % 1)


if __name__ == "__main__":
    main()
