# Проверка пауз и сброса на подставных сообщениях; на stdout выдаёт четыре кадра одной картинкой.
import json, sys
from PIL import Image
import screen as s

clock = [1000.0]
s.time.monotonic = lambda: clock[0]
s.state["ws"] = True
def msg(topic, payload):
    s.on_message(None, json.dumps({"topic": topic, "payload": payload}))
def send(p):
    msg(s.IEEE, {"occupancy": p, "illuminance": 376, "target_distance": 0.6, "linkquality": 255})
msg(s.CLIMATE, {"presence": True, "temperature": 21, "humidity": 45, "illuminance": 1})
assert s.state["start"] is None and s.state["data"] == {}, "старый датчик не влияет на присутствие"
def bg():
    return s.render(1920, 462).getpixel((2, 70))
GREEN, RED, BLACK = (20, 130, 60), (170, 25, 25), (0, 0, 0)
frames = []
send(False); assert bg() == BLACK, "старт без человека"
msg(s.CLIMATE, {"presence": True, "temperature": 22}); assert bg() == BLACK and s.state["climate"]["temperature"] == 22
send(True); assert bg() == GREEN
clock[0] += 600; send(True); clock[0] += 7; frames.append(s.render(1920, 462))
send(False); clock[0] += 24; assert bg() == GREEN, "24 с"; frames.append(s.render(1920, 462))
clock[0] += 1; assert bg() == BLACK, "25 с"; frames.append(s.render(1920, 462))
clock[0] += 34; send(True); assert s.state["start"] == 1000, "59 с: без сброса"
send(False); clock[0] += 60; send(True); assert s.state["start"] == clock[0], "60 с: сброс"
clock[0] += 58 * 60 + 5; assert bg() == RED
send(False); clock[0] += 10; assert bg() == RED, "пауза на красном"; frames.append(s.render(1920, 462))
send(True); clock[0] += 1; send(False); clock[0] += 24; assert bg() == RED, "пауза считается заново"
ON, OFF, WHITE = (0, 180, 75), (215, 35, 35), (255, 255, 255)
for p, c in ((True, ON), (False, OFF)):
    send(p); f = s.render(1920, 462)
    assert f.getpixel((2, 0)) == f.getpixel((1917, 62)) == c, "полоса"
    assert f.getpixel((2, 63)) == WHITE and f.getpixel((2, 64)) != c, "высота 64"
clock[0] += 1234; frames[-1] = s.render(1920, 462)
# Отсчёт до сброса на чёрном фоне: перехватываем крупную надпись.
titles = []
orig = s.countdown
s.countdown = lambda v: titles.append(v) or orig(v)
def view():
    titles.clear(); f = s.render(1920, 462); return f, list(titles)
send(True); clock[0] += 100; send(False)
clock[0] += 25; f, t = view(); assert t == [35] and f.getpixel((2, 70)) == BLACK, t; frames[2] = f
clock[0] += 34; assert view()[1] == [1]
clock[0] += 1; f, t = view(); assert t == [] and f.getpixel((2, 70)) == BLACK, "после сброса НИКОГО"; frames[3] = f
s.countdown = orig
sheet = Image.new("RGB", (960, 4 * 241), (128, 128, 128))
for i, f in enumerate(frames):
    sheet.paste(f.resize((960, 231)), (0, i * 241))
sheet.save(sys.stdout.buffer, "PNG")
print("все проверки пройдены", file=sys.stderr)
