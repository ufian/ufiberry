# Суммарное присутствие за сутки с 03:00: накопление, пропадания датчика, смена суток, сохранение.
import json, os, tempfile, time
import screen as s

clock, wall = [1000.0], [time.mktime((2026, 12, 7, 3, 30, 0, 0, 0, -1))]
s.time.monotonic = lambda: clock[0]
s.time.time = lambda: wall[0]
s.TOTAL_FILE = os.path.join(tempfile.mkdtemp(), "state", "total.json")
s.state.update(ws=True, bridge=True)


def msg(occupied):
    s.on_message(None, json.dumps({"topic": s.IEEE, "payload": {"occupancy": occupied}}))


def run(seconds):
    for _ in range(seconds):
        clock[0] += 1
        wall[0] += 1
        s.update_total(clock[0])


def at(hour, minute=0, sec=0, day=7):
    wall[0] = time.mktime((2026, 12, day, hour, minute, sec, 0, 0, -1))


# Сутки начинаются в 03:00.
assert s.day_key(time.mktime((2026, 12, 8, 2, 59, 59, 0, 0, -1))) == "2026-12-07"
assert s.day_key(time.mktime((2026, 12, 8, 3, 0, 0, 0, 0, -1))) == "2026-12-08"
assert s.day_key(time.mktime((2026, 12, 7, 23, 59, 59, 0, 0, -1))) == "2026-12-07"
# Пока человека нет или данных нет, ничего не копится.
run(10); assert s.state["total"] == 0
msg(False); run(60); assert s.state["total"] == 0
# Присутствие копится по секундам.
msg(True); run(60); assert round(s.state["total"]) == 60, s.state["total"]
# Пропадание короче HOLD (25 с) считается присутствием и ничего не вычитает.
msg(False); run(10); msg(True); run(10)
assert abs(s.state["total"] - (60 + 20)) <= 1, s.state["total"]
# Долгое пропадание: пока идёт HOLD, время копится, а когда он истёк, вычитается лаг датчика (30 с).
msg(False); run(40)
assert abs(s.state["total"] - (80 + s.HOLD - s.PRESENCE_LAG)) <= 1, s.state["total"]
msg(True); run(30); assert abs(s.state["total"] - (80 + s.HOLD - s.PRESENCE_LAG + 30)) <= 1, s.state["total"]
# Вычитание не уводит сумму ниже нуля и не повторяется, пока человека нет.
s.state["total"] = 5.0; msg(False); run(40); assert s.state["total"] == 0.0
run(60); assert s.state["total"] == 0.0
msg(True)
# Нет связи с Zigbee2MQTT: не копится.
before = s.state["total"]; s.state["ws"] = False; run(30); assert s.state["total"] == before, "без связи не копится и не вычитается"
s.state["ws"] = True
# Долгая пауза цикла даёт не больше 5 секунд.
before = s.state["total"]; clock[0] += 600; s.update_total(clock[0]); assert s.state["total"] - before <= 5
# Подписи.
assert s.total_label(0) == "Сегодня 0:00" and s.total_label(3900) == "Сегодня 1:05" and s.total_label(36000 + 59 * 60 + 59) == "Сегодня 10:59"
# Сохранение и восстановление в те же сутки; файл за другие сутки игнорируется.
s.save_total()
saved = s.state["total"]
s.state.update(total=0.0, total_day=None)
s.load_total(); assert abs(s.state["total"] - saved) < 1 and s.state["total_day"] == "2026-12-07"
at(3, 0, 0, day=8)
s.state.update(total=0.0, total_day=None); s.load_total(); assert s.state["total"] == 0, "вчерашний файл не подходит"
# В 03:00 счётчик обнуляется, до 03:00 остаётся прежним.
s.state.update(total=500.0, total_day="2026-12-07"); at(2, 59, 50, day=8); clock[0] += 1; s.update_total(clock[0])
assert s.state["total"] > 500 and s.state["total_day"] == "2026-12-07"
at(3, 0, 1, day=8); clock[0] += 1; s.update_total(clock[0])
assert s.state["total_day"] == "2026-12-08" and s.state["total"] <= 1, s.state["total"]
# В кадре счётчик есть в верхней полосе слева от середины и меняется вместе со значением.
s.state["total"] = 0.0
empty = s.render(1920, 462).crop((200, 0, 560, 60))
s.state["total"] = 3 * 3600 + 12 * 60
full = s.render(1920, 462).crop((200, 0, 560, 60))
assert empty.tobytes() != full.tobytes(), "значение видно в полосе"
assert sum(1 for p in full.getdata() if p == (255, 255, 255)) > 200, "белый текст счётчика"
print("суммарное присутствие: проверки пройдены")
