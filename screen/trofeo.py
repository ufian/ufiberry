"""USB-экран 1920×462 (0416:5408 USBDISPLAY, по описаниям Thermalright Trofeo Vision 9.16") через usbfs.

Протокол взят из открытого проекта thermalright-trcc-linux (LY). Кадр передаётся картинкой JPEG,
а без новых кадров панель через 2–3 секунды возвращается к заставке.
"""
import ctypes
import fcntl
import glob
import io
import os
import struct

VENDOR, PRODUCT = "0416", "5408"
WIDTH, HEIGHT = 1920, 462
EP_OUT, EP_IN = 0x09, 0x81
PART = 496  # байт JPEG в куске из 512 байт, остальные 16 — заголовок
WRITE = 4096


class _Bulk(ctypes.Structure):
    _fields_ = [("ep", ctypes.c_uint), ("len", ctypes.c_uint), ("timeout", ctypes.c_uint), ("data", ctypes.c_void_p)]


def _ioc(direction, nr, size):
    return direction << 30 | size << 16 | ord("U") << 8 | nr


USBDEVFS_BULK = _ioc(3, 2, ctypes.sizeof(_Bulk))
USBDEVFS_CLAIM = _ioc(2, 15, 4)
USBDEVFS_RELEASE = _ioc(2, 16, 4)


def find_node():
    for dev in glob.glob("/sys/bus/usb/devices/*"):
        try:
            with open(dev + "/idVendor") as v, open(dev + "/idProduct") as p:
                if (v.read().strip(), p.read().strip()) != (VENDOR, PRODUCT):
                    continue
            with open(dev + "/busnum") as b, open(dev + "/devnum") as n:
                return "/dev/bus/usb/%03d/%03d" % (int(b.read()), int(n.read()))
        except OSError:
            continue
    raise OSError(f"экран {VENDOR}:{PRODUCT} не найден")


def packets(jpeg):
    """Кадр кусками по 512 байт; общий размер кратен 2048."""
    total = len(jpeg)
    count = total // PART + 1
    out = bytearray()
    for i in range(count):
        part = jpeg[i * PART:(i + 1) * PART]
        head = bytearray(16)
        head[0], head[1], head[8] = 1, 0xFF, 1
        struct.pack_into("<IH", head, 2, total, len(part))
        struct.pack_into("<HH", head, 9, count, i)
        out += head + part.ljust(PART, b"\0")
    out += bytes(-len(out) % 2048)
    return bytes(out)


def encode(img, flip=False):
    # Панель ждёт кадр, повёрнутый на 180 градусов; flip переворачивает картинку на экране.
    if not flip:
        img = img.rotate(180)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85, subsampling=2)
    return packets(buf.getvalue())


class Screen:
    def __init__(self):
        self.fd = os.open(find_node(), os.O_RDWR)
        try:
            fcntl.ioctl(self.fd, USBDEVFS_CLAIM, struct.pack("I", 0))
            hello = bytearray(2048)
            hello[0], hello[1], hello[8] = 2, 0xFF, 1
            self._write(bytes(hello))
            reply = self._read()
            if len(reply) < 45 or (reply[0], reply[1], reply[8]) != (3, 0xFF, 1):
                raise OSError("экран не ответил на приветствие: " + reply[:16].hex(" "))
        except BaseException:
            os.close(self.fd)
            raise

    def _bulk(self, endpoint, buf, timeout):
        request = _Bulk(endpoint, len(buf), timeout, ctypes.cast(buf, ctypes.c_void_p))
        return fcntl.ioctl(self.fd, USBDEVFS_BULK, request)

    def _write(self, data):
        buf = ctypes.create_string_buffer(data, len(data))
        sent = self._bulk(EP_OUT, buf, 5000)
        if sent != len(data):
            raise OSError(f"передано {sent} из {len(data)} байт")

    def _read(self):
        buf = ctypes.create_string_buffer(512)
        # Копию buf.raw берём только после обмена, иначе в ней будут нули.
        length = self._bulk(EP_IN, buf, 1000)
        return buf.raw[:length]

    def send(self, data):
        """Передаёт готовый кадр из encode() и ждёт подтверждение."""
        for offset in range(0, len(data), WRITE):
            self._write(data[offset:offset + WRITE])
        self._read()

    def close(self):
        try:
            fcntl.ioctl(self.fd, USBDEVFS_RELEASE, struct.pack("I", 0))
        except OSError:
            pass  # устройство уже отключено
        os.close(self.fd)
