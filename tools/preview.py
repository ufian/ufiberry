# Один кадр с яркостью 70% на stdout (PNG), чтобы посмотреть раскладку без экрана.
import json, sys
import screen as s
s.state["ws"] = True
s.on_message(None, json.dumps({"topic": s.IEEE, "payload": {"occupancy": True, "illuminance": 516, "target_distance": 0.6, "linkquality": 255}}))
assert s.render(1920, 462, 70).tobytes() != s.render(1920, 462).tobytes()
s.dimmed(s.render(1920, 462, 70), 70).save(sys.stdout.buffer, "PNG")
