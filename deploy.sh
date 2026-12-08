#!/bin/sh
# Развёртывание приложения экрана на Raspberry (Raspberry Pi OS + Docker) и вспомогательные команды.
#
#   ./deploy.sh deploy        собрать образ, прогнать тесты, пересоздать контейнер (по умолчанию)
#   ./deploy.sh test          прогнать тесты в уже собранном образе
#   ./deploy.sh preview       кадр раскладки в PNG на stdout:  ./deploy.sh preview > preview.png
#   ./deploy.sh brightness N  ручная яркость 1-100 без перезапуска; ./deploy.sh brightness auto возвращает автоматику
#   ./deploy.sh logs          последние строки журнала приложения
#   ./deploy.sh test-frame    минута тестовой картинки на экране
#   ./deploy.sh calendar-token  скопировать токен календаря с NAS на Pi (один раз, значение нигде не печатается)
#
# Перезапуск контейнера сбрасывает таймер на 58:00 и убирает ручную яркость.
set -eu

PI="${PI:-root@192.168.1.148}"  # Pi доступна и как ufiberry.local
PORT="${PORT:-22}"
DIR="$(cd "$(dirname "$0")" && pwd)"
REMOTE=sensor-screen  # относительно домашней папки на Pi
IMAGE=sensor-screen:local
NAME=sensor-screen
TZ_NAME="${TZ_NAME:-America/Los_Angeles}"  # часы на экране показывают это время
NAS="${NAS:-ufian@192.168.1.99}"  # здесь работает pplan, его календарь рисуется справа
NAS_DIR="${NAS_DIR:-/home/ufian/pplan}"
CALENDAR_URL="${CALENDAR_URL:-http://192.168.1.99:8090/screen/calendar?weeks=6}"

pi() {
    ssh -o BatchMode=yes -o ConnectTimeout=8 -o StrictHostKeyChecking=accept-new \
        -o LogLevel=ERROR -p "$PORT" "$PI" "$@"
}

# Скрипт читается из stdin контейнера, а рабочая папка /app даёт import screen и trofeo.
in_image() {
    pi "docker run --rm -i -w /app $IMAGE python3 -" < "$1"
}

run_tests() {
    for t in bright usb calendar boost total; do in_image "$DIR/tests/$t.py"; done
    # check.py пишет кадры в PNG на stdout, нам нужен только его код возврата.
    in_image "$DIR/tests/check.py" > /dev/null
}

case "${1:-deploy}" in
deploy)
    pi "mkdir -p $REMOTE"
    COPYFILE_DISABLE=1 tar -C "$DIR/screen" -cf - . | pi "tar xf - -C $REMOTE"
    pi "docker tag $IMAGE sensor-screen:previous 2>/dev/null || true"
    pi "cd $REMOTE && docker build -q -t $IMAGE ."
    run_tests
    # Экран USB (c 189), поэтому нужен /dev и правило для этих устройств.
    # Без файла токена docker создал бы вместо него папку, поэтому проверяем заранее.
    pi "test -f $REMOTE/calendar_token" || { echo "нет токена календаря: сначала ./deploy.sh calendar-token" >&2; exit 1; }
    pi "mkdir -p $REMOTE/state"
    pi "docker stop $NAME >/dev/null 2>&1 || true; docker rm $NAME >/dev/null 2>&1 || true
        docker run -d --name $NAME --restart unless-stopped --memory 128m -v /dev:/dev \
            --device-cgroup-rule 'c 189:* rmw' -e TZ=$TZ_NAME -e CALENDAR_URL='$CALENDAR_URL' \
            -v \"\$HOME/$REMOTE/calendar_token:/run/secrets/calendar_token:ro\" \\
            -v \"\$HOME/$REMOTE/state:/state\" $IMAGE >/dev/null"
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
        pi "docker exec $NAME rm -f /tmp/brightness"
    else
        case "$value" in *[!0-9]*) echo "нужно число 1-100 или auto" >&2; exit 1 ;; esac
        pi "docker exec $NAME sh -c 'echo $value > /tmp/brightness'"
    fi
    ;;
calendar-token)
    # Токен идёт с NAS на Pi через этот компьютер и нигде не выводится.
    ssh -o BatchMode=yes "$NAS" "cat $NAS_DIR/secrets/screen_token" | pi "mkdir -p $REMOTE && umask 077 && cat > $REMOTE/calendar_token"
    echo "токен скопирован"
    ;;
logs)
    pi "docker logs -t --tail 20 $NAME"
    ;;
test-frame)
    # Приложение держит экран, поэтому на время теста его останавливаем и потом запускаем снова.
    pi "docker stop $NAME >/dev/null"
    trap 'pi "docker start $NAME >/dev/null"' EXIT
    pi "docker run --rm -i -w /app -v /dev:/dev --device-cgroup-rule 'c 189:* rmw' $IMAGE python3 -" < "$DIR/tools/test_frame.py"
    ;;
*)
    sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
