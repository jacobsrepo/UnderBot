#!/usr/bin/env bash
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export PULSE_RUNTIME_PATH="${PULSE_RUNTIME_PATH:-$XDG_RUNTIME_DIR/pulse}"

command -v pactl >/dev/null 2>&1 || exit 0
pactl info >/dev/null 2>&1 || exit 0

kinect_src=$(pactl list short sources 2>/dev/null | awk '!/\.monitor/ && tolower($2) ~ /(xbox|kinect|nui|usb)/ {print $2; exit}')
if [ -n "$kinect_src" ]; then
  cur_src=$(pactl get-default-source 2>/dev/null || true)
  if [ "$cur_src" != "$kinect_src" ]; then
    pactl set-default-source "$kinect_src" 2>/dev/null || true
    pactl set-source-mute "$kinect_src" 0 2>/dev/null || true
  fi
fi

cur_sink=$(pactl get-default-sink 2>/dev/null || true)
if [ -z "$cur_sink" ] || [ "$cur_sink" = "auto_null" ]; then
  real_sink=$(pactl list short sinks 2>/dev/null | awk '$2 != "auto_null" {print $2; exit}')
  if [ -n "$real_sink" ]; then
    pactl set-default-sink "$real_sink" 2>/dev/null || true
    pactl set-sink-mute "$real_sink" 0 2>/dev/null || true
    pactl set-sink-volume "$real_sink" 85% 2>/dev/null || true
  fi
fi
