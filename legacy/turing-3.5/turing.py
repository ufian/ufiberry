"""USB-экран Turing 3.5" (ревизия A, 1a86:5722).

Протокол взят из проекта mathoudebine/turing-smart-screen-python (lcd_comm_rev_a.py).
"""
import glob
import os
import select
import termios
import tty

from PIL import ImageChops

SERIAL = "USB35INCHIPSV2"
WIDTH, HEIGHT = 480, 320
SCREEN_ON, SET_BRIGHTNESS, SET_ORIENTATION, BITMAP, HELLO = 109, 110, 121, 197, 69
LANDSCAPE, REVERSE_LANDSCAPE = 2, 3
BAND = 32  # высота полосы при частичном обновлении


def find_port():
    for path in glob.glob("/sys/class/tty/ttyACM*"):
        try:
            with open(os.path.realpath(path + "/device") + "/../serial") as f:
                if f.read().strip() == SERIAL:
                    return "/dev/" + os.path.basename(path)
        except OSError:
            pass
    raise OSError(f"экран {SERIAL} не найден")


def command(cmd, x=0, y=0, ex=0, ey=0):
    return bytes((x >> 2, ((x & 3) << 6) + (y >> 4), ((y & 15) << 4) + (ex >> 6),
                  ((ex & 63) << 2) + (ey >> 8), ey & 255, cmd))


class Screen:
    def __init__(self, brightness=50, flip=False):
        self.port = find_port()
        self.last = None
        self.fd = os.open(self.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            tty.setraw(self.fd)
            attrs = termios.tcgetattr(self.fd)
            attrs[2] |= termios.CLOCAL | termios.CREAD | termios.CRTSCTS
            attrs[4] = attrs[5] = termios.B115200
            termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
            termios.tcflush(self.fd, termios.TCIOFLUSH)

            self.write(bytes([HELLO] * 6))
            reply = os.read(self.fd, 6) if select.select([self.fd], [], [], 1)[0] else b""
            print(f"экран {self.port}, ответ на HELLO: {reply.hex() or 'нет'}", flush=True)
            termios.tcflush(self.fd, termios.TCIFLUSH)

            orientation = REVERSE_LANDSCAPE if flip else LANDSCAPE
            packet = bytearray(16)
            packet[:6] = command(SET_ORIENTATION)
            packet[6] = orientation + 100
            packet[7:11] = WIDTH.to_bytes(2, "big") + HEIGHT.to_bytes(2, "big")
            self.write(bytes(packet))
            self.write(command(SCREEN_ON))
            self.brightness(brightness)
        except BaseException:
            self.close()
            raise

    def write(self, data):
        view = memoryview(data)
        while view:
            if not select.select([], [self.fd], [], 5)[1]:
                raise OSError("экран не принимает данные")
            view = view[os.write(self.fd, view):]

    def brightness(self, level):
        """Яркость 0-100 %; у экрана шкала обратная: 0 - максимум, 255 - темно."""
        self.level = max(0, min(100, level))
        self.write(command(SET_BRIGHTNESS, int(255 - self.level / 100 * 255)))

    def show(self, img, full=False):
        """Отправляет только изменившиеся участки (или весь кадр)."""
        diff = None if full or self.last is None else ImageChops.difference(img, self.last)
        for top in range(0, HEIGHT, BAND):
            box = (0, top, WIDTH, min(top + BAND, HEIGHT))
            if diff is not None:
                changed = diff.crop(box).getbbox()
                if not changed:
                    continue
                box = (changed[0], top + changed[1], changed[2], top + changed[3])
            raw = img.crop(box).convert("BGR;16").tobytes()
            self.write(command(BITMAP, box[0], box[1], box[2] - 1, box[3] - 1))
            for i in range(0, len(raw), WIDTH * 8):
                self.write(raw[i:i + WIDTH * 8])
        self.last = img

    def close(self):
        os.close(self.fd)
