# Тестовая картинка на экране в течение минуты; нужен доступ к USB, поэтому запускать в контейнере.
import time
from PIL import Image, ImageDraw, ImageFont
import trofeo

img = Image.new("RGB", (trofeo.WIDTH, trofeo.HEIGHT), (20, 130, 60))
d = ImageDraw.Draw(img)
font = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
d.rectangle((0, 0, 200, 80), fill=(215, 35, 35))
d.text((20, 40), "ВЕРХ ЛЕВО", font=ImageFont.truetype(font, 26), fill="white", anchor="lm")
d.text((trofeo.WIDTH / 2, trofeo.HEIGHT / 2), "ТЕСТ 1920×462", font=ImageFont.truetype(font, 140), fill="white", anchor="mm")
data = trofeo.encode(img)
screen = trofeo.Screen()
try:
    start = time.monotonic()
    # Без новых кадров панель за 2–3 с возвращается к заставке.
    while time.monotonic() - start < 60:
        screen.send(data)
        time.sleep(0.5)
finally:
    screen.close()
print("готово")
