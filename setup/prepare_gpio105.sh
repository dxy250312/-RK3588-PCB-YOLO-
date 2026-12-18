#!/bin/sh
set -eu

GPIO=105
GPIO_DIR="/sys/class/gpio/gpio$GPIO"

if [ ! -d "$GPIO_DIR" ]; then
  printf '%s' "$GPIO" > /sys/class/gpio/export
fi

printf 'in' > "$GPIO_DIR/direction"

if [ ! -r "$GPIO_DIR/value" ]; then
  echo "GPIO105 value is not readable by the current user" >&2
  exit 1
fi

echo "GPIO105 is ready: $(cat "$GPIO_DIR/value")"
