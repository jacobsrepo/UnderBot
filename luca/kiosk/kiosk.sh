#!/usr/bin/env bash
set -u
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
export PULSE_RUNTIME_PATH="$XDG_RUNTIME_DIR/pulse"

HDMI_OUT=$(xrandr --query 2>/dev/null | awk '/ connected/{print $1; exit}')
if [ -n "$HDMI_OUT" ]; then
  xrandr --output "$HDMI_OUT" --rotate inverted || true
fi

xsetroot -solid "#020305" || true
xset s off || true
xset -dpms || true
xset s noblank || true

openbox --sm-disable &
OPENBOX_PID=$!

(
  while true; do
    /home/underbot/underbot_dashboard/select_kinect_mic.sh || true
    sleep 5
  done
) &
AUDIO_LOOP_PID=$!

cleanup() {
  kill "$AUDIO_LOOP_PID" "$OPENBOX_PID" 2>/dev/null || true
}
trap cleanup EXIT

for _ in $(seq 1 30); do
  if curl -sf http://127.0.0.1:8000/api/state >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

CHROME_DIR="/home/underbot/snap/chromium/common/luca-kiosk-chrome"
mkdir -p "$CHROME_DIR/Default"

while true; do
  PREFS="$CHROME_DIR/Default/Preferences"
  if [ -f "$PREFS" ]; then
    sed -i 's/"exit_type":"Crashed"/"exit_type":"Normal"/g; s/"exited_cleanly":false/"exited_cleanly":true/g' "$PREFS" || true
  fi
  /snap/bin/chromium \
    --kiosk \
    --noerrdialogs \
    --disable-infobars \
    --disable-session-crashed-bubble \
    --disable-features=TranslateUI \
    --no-first-run \
    --autoplay-policy=no-user-gesture-required \
    --use-fake-ui-for-media-stream \
    --touch-events=enabled \
    --disable-pinch \
    --overscroll-history-navigation=0 \
    --check-for-update-interval=31536000 \
    --password-store=basic \
    --use-gl=angle \
    --use-angle=gles \
    --ignore-gpu-blocklist \
    --enable-gpu-rasterization \
    --window-position=0,0 \
    --window-size=1280,800 \
    --user-data-dir="$CHROME_DIR" \
    "http://127.0.0.1:8000/face?kiosk=1" || true
  sleep 2
done
