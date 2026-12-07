# Квадрат календаря: запрос с токеном, рисование недель и поведение без данных.
import datetime, json, os, tempfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import calendar_view as cv
import screen as s


def sample(today="2026-12-02"):
    """Шесть недель с понедельника; неделя у p1, потом у p2. У второго ребёнка передача 3 декабря, событие 7-8 декабря."""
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
            "parent_colors": {"p1": "#039be5", "p2": "#b39ddb"}, "days": days,
            "upcoming_events": [{"start": "2026-12-07", "end": "2026-12-08", "title": "Утренник", "color": "#7845a6"},
                                {"start": "2026-12-18", "end": "2027-01-09", "title": "Каникулы", "color": "#0b8043"}]}


def cell(row, column, dx=50, dy=50):
    """Точка внутри ячейки календаря: сетка начинается в (30, 60), клетка 58×58, шаг по строкам 62."""
    return 30 + column * 61 + dx, 60 + row * 62 + dy


D = datetime.date
cv.PARENT = "p1"
data = sample()
img = cv.draw(462, data)
assert img.size == (462, 462)
MINE = cv.soft(cv.hex_color("#039be5"))
# Заливка только у дней p1; дни другого родителя без заливки, подписей и таблеток нет.
assert img.getpixel(cell(0, 0)) == cv.fade(MINE), "прошедший день приглушён"
assert img.getpixel(cell(0, 4)) == MINE, "будущий день p1"
assert img.getpixel(cell(1, 4)) == cv.BACKGROUND, "день другого родителя без заливки"
assert img.getpixel((440, 20)) == cv.BACKGROUND, "в заголовке нет подписей родителей"
# 3 декабря: у детей разные хозяева, поэтому две полосы; у второго ребёнка с этого дня заливка уходит.
assert img.getpixel(cell(0, 3, 36, 10)) == MINE and img.getpixel(cell(0, 3, 50, 45)) == cv.BACKGROUND, "полосы детей"
assert img.getpixel(cell(0, 3, 2, 45)) == MINE, "левая половина второй полосы"
# Передача в понедельник второй недели: левая половина залита, правая пустая.
assert img.getpixel(cell(1, 0, 5, 40)) == MINE and img.getpixel(cell(1, 0, 50, 33)) == cv.BACKGROUND, "половины передачи"
# Событие — цветная точка под числом; сегодня белый кружок; углы скруглены; между неделями линия.
assert img.getpixel(cell(1, 0, 29, 49)) == cv.hex_color("#7845a6"), "точка события"
assert img.getpixel(cell(0, 2, 11, 27)) == cv.TODAY, "кружок сегодняшнего дня"
assert img.getpixel(cell(0, 4, 0, 0)) == cv.BACKGROUND, "скруглённый угол"
assert img.getpixel(cell(0, 4, 20, 60)) == cv.HAIRLINE, "линия между неделями"
# Число крупное и по центру клетки: рамка пикселей, отличающихся от заливки, посередине и не ниже 18 px.
x0, y0 = cell(0, 4, 0, 0)
inner = img.crop((x0 + 3, y0 + 3, x0 + 55, y0 + 55))
pixels = inner.load()
marked = [(x, y) for x in range(inner.width) for y in range(inner.height) if pixels[x, y] != MINE]
left, right = min(x for x, _ in marked) + 3, max(x for x, _ in marked) + 3
top, bottom = min(y for _, y in marked) + 3, max(y for _, y in marked) + 3
assert bottom - top + 1 >= 18, ("высота числа", top, bottom)
assert abs((left + right) / 2 - 28) <= 3 and abs((top + bottom) / 2 - 27) <= 3, ("центр числа", left, right, top, bottom)
assert cv.draw(462, None).getpixel((2, 2)) == cv.BACKGROUND

# Отсчёт до выезда: только будни и только когда вечером дети с p1.
wed = lambda h, m, sec=0, day=2: datetime.datetime(2026, 12, day, h, m, sec)
assert cv.pickup_left(data, wed(15, 35)) == 5700
assert cv.pickup_left(data, wed(17, 9, 30)) == 30 and cv.pickup_left(data, wed(17, 10)) is None and cv.pickup_left(data, wed(18, 0)) is None
assert cv.pickup_left(data, wed(15, 0, day=5)) is None, "суббота"
assert cv.pickup_left(data, wed(15, 0, day=9)) is None, "дети вечером не с p1"
assert cv.pickup_left(None, wed(15, 0)) is None
cv.PICKUP = "16:00"
assert cv.pickup_left(data, wed(15, 0)) == 3600
cv.PICKUP = "17:10"
# Ближайшие события и подписи дат.
assert [(e["when"], e["title"]) for e in cv.upcoming(data, D(2026, 12, 2))] == [("7–8 дек", "Утренник"), ("18 дек – 9 янв", "Каникулы")]
assert cv.when(D(2026, 12, 3), D(2026, 12, 3), D(2026, 12, 2)) == "завтра"
assert cv.when(D(2026, 12, 2), D(2026, 12, 2), D(2026, 12, 2)) == "сегодня"
assert cv.when(D(2026, 12, 1), D(2026, 12, 5), D(2026, 12, 2)) == "до 5 дек"
assert cv.when(D(2026, 12, 9), D(2026, 12, 9), D(2026, 12, 2)) == "9 дек"
assert [e["title"] for e in cv.upcoming(data, D(2026, 12, 9))] == ["Каникулы"], "прошедшее событие скрыто"
assert cv.upcoming(None, D(2026, 12, 2)) == []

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
# Весь кадр: таймер слева ничем не дополнен, а выезд и события лежат в карточке внизу квадрата с календарём.
s.state["ws"] = True
cv.feed["data"] = data
X = 1458  # левый край квадрата
BAR_Y, LINE1_NO_BAR, LINE1_WITH_BAR, DOT_X, EVENT = 336, 332, 376, X + 21, cv.hex_color("#7845a6")
for moment, fill in ((wed(15, 35), cv.CALM), (wed(16, 40), cv.WARN), (wed(16, 55), cv.ALERT)):
    cv.now = lambda moment=moment: moment
    frame = s.render(1920, 462)
    assert frame.size == (1920, 462) and frame.getpixel((X + 2, 200)) == cv.BACKGROUND and frame.getpixel((1000, 200)) != cv.BACKGROUND
    assert frame.getpixel((X + 30, BAR_Y)) == fill, ("плашка выезда", moment, frame.getpixel((X + 30, BAR_Y)))
    assert frame.getpixel((DOT_X, LINE1_WITH_BAR)) == EVENT, "первое событие под плашкой"
    assert frame.getpixel((200, 320)) == (40, 60, 90) and frame.getpixel((36, 376)) == (40, 60, 90), "в области таймера ничего лишнего"
cv.now = lambda: wed(15, 35, day=5)
frame = s.render(1920, 462)
assert frame.getpixel((DOT_X, LINE1_NO_BAR)) == EVENT, "в выходной события выше, плашки нет"
assert frame.getpixel((X + 30, BAR_Y)) == cv.SURFACE
cv.feed["data"] = dict(data, upcoming_events=[])
cv.now = lambda: wed(15, 35, day=5)
assert s.render(1920, 462).getpixel((DOT_X, LINE1_NO_BAR)) == cv.BACKGROUND, "без плашки и событий карточки нет"
# Если событий больше, чем строк, последняя строка сворачивает остаток.
many = [{"start": "2026-12-0%d" % i, "end": "2026-12-0%d" % i, "title": "Событие %d" % i, "color": "#0b8043"} for i in range(3, 9)]
cv.feed["data"] = dict(data, upcoming_events=many)
cv.now = lambda: wed(15, 35)
frame = s.render(1920, 462)
green = cv.hex_color("#0b8043")
assert frame.getpixel((DOT_X, 376)) == green and frame.getpixel((DOT_X, 404)) == green, "две строки событий"
assert frame.getpixel((DOT_X, 432)) == cv.SURFACE, "третья строка занята сообщением «и ещё», а не событием"
print("календарь: проверки пройдены")
