# Один кадр с яркостью 70% на stdout (PNG), чтобы посмотреть раскладку без экрана.
import datetime, json, sys
import calendar_view as cv
import screen as s

s.state["ws"] = True
s.on_message(None, json.dumps({"topic": s.IEEE, "payload": {"occupancy": True, "illuminance": 516, "target_distance": 0.6, "linkquality": 255}}))
s.state["total"] = 3 * 3600 + 12 * 60  # суммарное присутствие за сутки
s.on_message(None, json.dumps({"topic": s.CLIMATE, "payload": {"temperature": 22, "humidity": 45}}))
first = datetime.date.today() - datetime.timedelta(days=datetime.date.today().weekday())
today = first + datetime.timedelta(days=2)  # среда
cv.PARENT = "p1"
cv.now = lambda: datetime.datetime.combine(today, datetime.time(15, 35))
days = []
for i in range(42):
    day = first + datetime.timedelta(days=i)
    owner = lambda d: "p1" if (d - first).days // 7 % 2 == 0 else "p2"
    before, after = owner(day - datetime.timedelta(days=1)), owner(day)
    days.append({"date": day.isoformat(), "before": {"c1": before, "c2": before},
                 "after": {"c1": after, "c2": "p2" if i == 2 else after}, "events": ["#7845a6"] if i in (8, 9) else []})
cv.feed["data"] = {"today": today.isoformat(), "timezone": "UTC", "weeks": 6, "handover_confirmed": True,
                   "parents": {"p1": "Мама", "p2": "Папа"}, "children": {"c1": "Аня", "c2": "Боря"},
                   "parent_colors": {"p1": "#039be5", "p2": "#b39ddb"}, "days": days,
                   "upcoming_events": [{"start": (today + datetime.timedelta(days=5)).isoformat(), "end": (today + datetime.timedelta(days=6)).isoformat(), "title": "Утренник", "color": "#7845a6"},
                                       {"start": (today + datetime.timedelta(days=16)).isoformat(), "end": (today + datetime.timedelta(days=38)).isoformat(), "title": "Каникулы", "color": "#0b8043"}]}
assert s.render(1920, 462, 70).tobytes() != s.render(1920, 462).tobytes()
s.dimmed(s.render(1920, 462, 70), 70).save(sys.stdout.buffer, "PNG")
