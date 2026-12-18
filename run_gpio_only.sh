#!/bin/sh
set -eu

PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export PCB_SENSOR_SOURCE=gpio_only
export PCB_CONVEYOR_SERIAL=none

cd "$PROJECT_DIR/ui/gtk"
exec ./build/pcb-inspector-gtk
