import os, struct, time
from PIL import Image
import screen as s, trofeo

# Яркость по освещённости: 25% при 30 лк и ниже, 85% при 350 лк и выше.
for lux, want in ((None, 85), (0, 25), (30, 25), (190, 55), (350, 85), (2000, 85)):
    assert s.target_level(lux) == want, (lux, s.target_level(lux))
level, n = 25, 0
while level != 85:
    level, n = s.next_level(level, 85), n + 1
assert n == 15 and s.next_level(85, 83) == 83
white = Image.new("RGB", (4, 4), (255, 255, 255))
assert s.dimmed(white, 25).getpixel((0, 0)) == (63, 63, 63) and s.dimmed(white, 100) is white
# Ручная яркость из файла и возврат к автоматической.
s.OVERRIDE = "/tmp/brightness-test"
if os.path.exists(s.OVERRIDE):
    os.remove(s.OVERRIDE)
assert s.wanted_level() == s.target_level(None)
for text, want in (("70", 70), ("500", 100), ("0", 1), ("abc", 85)):
    open(s.OVERRIDE, "w").write(text); assert s.wanted_level() == want, text
os.remove(s.OVERRIDE)
# Куски кадра собираются обратно в тот же JPEG.
for size in (1, 495, 496, 497, 40000):
    jpeg = bytes(i % 251 for i in range(size))
    data = trofeo.packets(jpeg)
    assert len(data) % 2048 == 0
    count = struct.unpack_from("<H", data, 9)[0]
    out = b""
    for i in range(count):
        h = data[i * 512:i * 512 + 16]
        total, length = struct.unpack_from("<IH", h, 2)
        assert (h[0], h[1], h[8], total, struct.unpack_from("<H", h, 11)[0]) == (1, 255, 1, size, i)
        out += data[i * 512 + 16:i * 512 + 16 + length]
    assert out == jpeg, size
# Скорость на самой плате.
s.state["ws"] = True
t = time.monotonic(); img = s.render(1920, 462); a = time.monotonic() - t
t = time.monotonic(); img.tobytes(); d = s.dimmed(img, 60); b = time.monotonic() - t
t = time.monotonic(); data = trofeo.encode(d); c = time.monotonic() - t
print("рисование %.0f мс, затемнение %.0f мс, JPEG %.0f мс, кадр %d КБ" % (a * 1000, b * 1000, c * 1000, len(data) // 1024))
print("яркость и кадры: проверки пройдены")
