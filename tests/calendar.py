# Квадрат календаря: запрос с токеном, рисование недель и поведение без данных.
import datetime, json, os, tempfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import calendar_view as cv
import screen as s


def sample(today="2026-12-02"):
    """Шесть недель с понедельника; у второго ребёнка передача 3 декабря, событие 7-8 декабря."""
    first = datetime.date.fromisoformat(today)
    first -= datetime.timedelta(days=first.weekday())
    days = []
    for i in range(42):
        day = first + datetime.timedelta(days=i)
        owner = lambda d: "p1" if (d - first).days // 7 % 2 == 0 else "p2"
        before, after = owner(day - datetime.timedelta(days=1)), owner(day)
        pair = {"c1": before, "c2": before}
        later = {"c1": after, "c2": "p2" if day.isoformat() == "2026-12-03" else after}
        days.append({"date": day.isoformat(), "before": pair, "after": later,
                     "events": ["#7845a6"] if day.isoformat() in ("2026-12-07", "2026-12-08") else []})
    return {"today": today, "timezone": "America/Los_Angeles", "weeks": 6, "handover_confirmed": True,
            "parents": {"p1": "Мама", "p2": "Папа"}, "children": {"c1": "Аня", "c2": "Боря"},
            "parent_colors": {"p1": "#039be5", "p2": "#b39ddb"}, "days": days}


def cell(row, column, dx=50, dy=50):
    """Точка внутри ячейки: справа от номера дня и ниже него."""
    pitch = (462 - 4 - 32 - 20 - 6) // 6
    return 30 + column * 61 + dx, 56 + row * pitch + dy


data = sample()
img = cv.draw(462, data, s.font)
assert img.size == (462, 462)
P1, P2 = cv.hex_color("#039be5"), cv.hex_color("#b39ddb")
# Сегодня (среда первой недели) уже в первой неделе, поэтому приглушены только дни до неё.
assert img.getpixel(cell(0, 0)) == cv.dim(P1), "прошедший день приглушён"
assert img.getpixel(cell(0, 4)) == P1, "будущий день своего родителя"
assert img.getpixel(cell(1, 4)) == P2, "вторая неделя у другого родителя"
# 3 декабря: у ребят разные хозяева, поэтому две полосы по высоте.
assert img.getpixel(cell(0, 3, 36, 12)) == P1 and img.getpixel(cell(0, 3, 36, 50)) == P2, "полосы детей"
assert img.getpixel(cell(0, 3, 5, 50)) == P1, "левая половина второй полосы"
# Передача в понедельник второй недели: левая половина прежний родитель, правая новый.
assert img.getpixel(cell(1, 0, 5, 50)) == P1 and img.getpixel(cell(1, 0, 50, 50)) == P2, "половины передачи"
# Событие рисуется рамкой своего цвета, сегодня белой.
assert img.getpixel(cell(1, 0, 1, 30)) == cv.hex_color("#7845a6") or img.getpixel(cell(1, 0, 2, 30)) == cv.hex_color("#7845a6")
assert img.getpixel(cell(0, 2, 1, 30)) == cv.TODAY, "рамка сегодняшнего дня"
assert cv.draw(462, None, s.font).getpixel((2, 2)) == cv.BACKGROUND

# Запрос идёт с токеном из файла, без токена сервер отвечает 401.
seen = []
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def do_GET(self):
        seen.append((self.path, self.headers.get("Authorization")))
        ok = self.headers.get("Authorization") == "Bearer secret-token"
        body = json.dumps(data if ok else {"error": "no"}).encode()
        self.send_response(200 if ok else 401)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_port}/screen/calendar?weeks=6"
with tempfile.TemporaryDirectory() as tmp:
    token = os.path.join(tmp, "token")
    open(token, "w").write("secret-token\n")
    assert cv.fetch(url, token)["today"] == "2026-12-02" and seen[-1] == ("/screen/calendar?weeks=6", "Bearer secret-token")
    open(token, "w").write("wrong")
    try:
        cv.fetch(url, token); raise SystemExit("401 должен быть ошибкой")
    except OSError:
        pass
    try:
        cv.fetch(url, os.path.join(tmp, "missing")); raise SystemExit("нет файла токена")
    except OSError:
        pass
server.shutdown()
# Весь кадр: таймер слева, календарь справа на всю высоту.
s.state["ws"] = True
frame = s.render(1920, 462)
assert frame.size == (1920, 462) and frame.getpixel((1460, 200)) == cv.BACKGROUND and frame.getpixel((1000, 200)) != cv.BACKGROUND
print("календарь: проверки пройдены")
