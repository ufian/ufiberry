# Подсветка «как при 500 лк» при приходе днём после перерыва не меньше 3 часов.
import json, time
import screen as s

s.OVERRIDE = "/tmp/no-such-brightness-file"
clock, hour, H = [0.0], [8], 3600
s.time.monotonic = lambda: clock[0]
s.time.localtime = lambda *a: time.struct_time((2026, 12, 7, hour[0], 0, 0, 0, 341, 0))
DARK = s.target_level(10)
assert DARK == 25 and s.target_level(s.BOOST_LUX) == 85


def reset(at=0.0, o=8):
    s.state.update(data={}, boost=False, absent_since=None)
    clock[0], hour[0] = at, o


def send(present, lux=10):
    s.on_message(None, json.dumps({"topic": s.IEEE, "payload": {"occupancy": present, "illuminance": lux}}))


# Первое сообщение «человек есть» ничего не включает: перерыва мы не видели.
reset(); send(True); assert s.wanted_level() == DARK
# Перерыв короче трёх часов подсветку не усиливает, ровно три часа усиливает.
reset(); send(False); clock[0] = 3 * H - 1; send(True); assert s.wanted_level() == DARK, "2 ч 59 мин 59 с"
reset(); send(False); clock[0] = 3 * H; send(True); assert s.wanted_level() == 85, "ровно три часа"
# Пока человек на месте, подсветка остаётся усиленной; ручная яркость главнее.
send(True, 12); clock[0] += 600; send(True, 5); assert s.wanted_level() == 85
open(s.OVERRIDE, "w").write("40"); assert s.wanted_level() == 40, "ручная яркость главнее"
import os; os.remove(s.OVERRIDE)
# Короткие пропадания датчика (меньше RESET_AFTER) усиление не снимают.
clock[0] += 100; send(False); clock[0] += 59; assert s.wanted_level() == 85; send(True); assert s.wanted_level() == 85
clock[0] += 500; send(False); clock[0] += 59; assert s.wanted_level() == 85, "ушёл меньше чем на минуту"
clock[0] += 1; assert s.wanted_level() == DARK, "ушёл на минуту: усиление снято"
# После этого короткий перерыв нового усиления не даёт.
clock[0] += 2 * H; send(True); assert s.wanted_level() == DARK
# Только 07:00-21:00: ночной приход перерыв прерывает, но подсветку не включает.
for at, expected in ((6, DARK), (7, 85), (20, 85), (21, DARK)):
    reset(); send(False); clock[0] = 4 * H; hour[0] = at; send(True)
    assert s.wanted_level() == expected, ("час", at)
# Без усиления яркость идёт по настоящей освещённости.
reset(); send(False, 300); clock[0] = 4 * H; hour[0] = 8
assert s.wanted_level() == s.target_level(300)
send(True, 300); assert s.wanted_level() == 85 and s.effective_lux() == s.BOOST_LUX
print("подсветка при приходе: проверки пройдены")
