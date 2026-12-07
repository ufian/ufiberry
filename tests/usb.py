# Открытие экрана, приветствие и отправка кадра на подставном ядре.
import ctypes, io
from PIL import Image
import trofeo as t

sent, released = [], []
def ioctl(fd, code, arg):
    if code != t.USBDEVFS_BULK:
        released.append(code); return 0
    if arg.ep == t.EP_IN:
        reply = bytearray(512); reply[0], reply[1], reply[8] = 3, 0xFF, 1
        ctypes.memmove(arg.data, bytes(reply), 512); return 512
    sent.append(ctypes.string_at(arg.data, arg.len)); return arg.len
t.fcntl.ioctl = ioctl
t.find_node = lambda: "/dev/null"
screen = t.Screen()
assert len(sent) == 1 and sent[0][:2] == b"\x02\xff" and len(sent[0]) == 2048
img = Image.new("RGB", (t.WIDTH, t.HEIGHT)); img.paste((255, 0, 0), (0, 0, 200, 80))
data = t.encode(img); sent.clear(); screen.send(data)
assert b"".join(sent) == data and max(map(len, sent)) <= 4096
def decode(d):
    n = int.from_bytes(d[2:6], "little")
    return Image.open(io.BytesIO(b"".join(d[i + 16:i + 512] for i in range(0, len(d), 512))[:n])).convert("RGB")
assert decode(data).getpixel((t.WIDTH - 50, t.HEIGHT - 20))[0] > 200, "поворот на 180"
assert decode(t.encode(img, True)).getpixel((50, 20))[0] > 200, "FLIP"
screen.close(); assert released[-1] == t.USBDEVFS_RELEASE
print("USB: проверки пройдены")
