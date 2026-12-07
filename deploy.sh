#!/bin/sh
# Развёртывание приложения экрана на Raspberry (balenaOS) и вспомогательные команды.
#
#   ./deploy.sh deploy        собрать образ, прогнать тесты, пересоздать контейнер (по умолчанию)
#   ./deploy.sh test          прогнать тесты в уже собранном образе
#   ./deploy.sh preview       кадр раскладки в PNG на stdout:  ./deploy.sh preview > preview.png
#   ./deploy.sh brightness N  ручная яркость 1-100 без перезапуска; ./deploy.sh brightness auto возвращает автоматику
#   ./deploy.sh logs          последние строки журнала приложения
#   ./deploy.sh test-frame    минута тестовой картинки на экране
#
# Перезапуск контейнера сбрасывает таймер на 58:00 и убирает ручную яркость.
set -eu

PI="${PI:-root@192.168.1.86}"
PORT="${PORT:-22222}"
DIR="$(cd "$(dirname "$0")" && pwd)"
REMOTE=/mnt/data/sensor-screen
IMAGE=sensor-screen:local
NAME=sensor-screen
TZ_NAME="${TZ_NAME:-America/Los_Angeles}"  # часы на экране показывают это время

pi() {
    ssh -o BatchMode=yes -o ConnectTimeout=8 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
        -o LogLevel=ERROR -p "$PORT" "$PI" "$@"
}

# Скрипт читается из stdin контейнера, а рабочая папка /app даёт import screen и trofeo.
in_image() {
    pi "balena run --rm -i -w /app $IMAGE python3 -" < "$1"
}

run_tests() {
    for t in bright usb; do in_image "$DIR/tests/$t.py"; done
    # check.py пишет кадры в PNG на stdout, нам нужен только его код возврата.
    in_image "$DIR/tests/check.py" > /dev/null
}

case "${1:-deploy}" in
deploy)
    pi "mkdir -p $REMOTE"
    COPYFILE_DISABLE=1 tar -C "$DIR/screen" -cf - . | pi "tar xf - -C $REMOTE"
    pi "balena tag $IMAGE sensor-screen:previous 2>/dev/null || true"
    pi "cd $REMOTE && balena build -q -t $IMAGE ."
    run_tests
    # Экран USB (c 189), поэтому нужен /dev и правило для этих устройств.
    pi "balena stop $NAME >/dev/null 2>&1 || true; balena rm $NAME >/dev/null 2>&1 || true
        balena run -d --name $NAME --restart unless-stopped --memory 128m -v /dev:/dev \
            --device-cgroup-rule 'c 189:* rmw' -e TZ=$TZ_NAME $IMAGE >/dev/null"
    echo "развёрнуто"
    ;;
test)
    run_tests
    ;;
preview)
    in_image "$DIR/tools/preview.py"
    ;;
brightness)
    value="${2:?нужно число 1-100 или auto}"
    if [ "$value" = auto ]; then
        pi "balena exec $NAME rm -f /tmp/brightness"
    else
        case "$value" in *[!0-9]*) echo "нужно число 1-100 или auto" >&2; exit 1 ;; esac
        pi "balena exec $NAME sh -c 'echo $value > /tmp/brightness'"
    fi
    ;;
logs)
    pi "balena logs -t --tail 20 $NAME"
    ;;
test-frame)
    # Приложение держит экран, поэтому на время теста его останавливаем и потом запускаем снова.
    pi "balena stop $NAME >/dev/null"
    trap 'pi "balena start $NAME >/dev/null"' EXIT
    pi "balena run --rm -i -w /app -v /dev:/dev --device-cgroup-rule 'c 189:* rmw' $IMAGE python3 -" < "$DIR/tools/test_frame.py"
    ;;
*)
    sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
