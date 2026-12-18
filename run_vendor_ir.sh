#!/bin/sh
set -eu

PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export PCB_SENSOR_SOURCE=vendor_ir
export PCB_CONVEYOR_SERIAL=${PCB_CONVEYOR_SERIAL:-/dev/pcb_conveyor}

cd "$PROJECT_DIR/ui/gtk"
exec ./build/pcb-inspector-gtk
