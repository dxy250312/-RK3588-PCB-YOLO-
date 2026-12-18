# Conveyor serial protocol

Transport: USB serial, 115200 baud, 8N1. Every message is ASCII and ends with
`\n`. The receiver also accepts `\r\n`.

## RK3588 to Arduino

| Message | Purpose |
| --- | --- |
| `HELLO,<seq>` | Handshake. Arduino remains stopped. |
| `RUN,<seq>` | Start the belt from a safe stopped state. |
| `STOP,<seq>` | Stop immediately and enter `SAFE_STOP`. |
| `SET_SPEED,<seq>,<100..255>` | Set PWM speed. |
| `ARRIVAL,<seq>,<board_id>` | Photoelectric variant only: GPIO detected a board. |
| `RESULT,<seq>,<board_id>,OK` | No defect; automatically release. |
| `RESULT,<seq>,<board_id>,NG` | Defect found; latch `WAIT_MANUAL`. |
| `RELEASE,<seq>,<board_id>` | Operator confirmed and releases an NG board. |
| `STATUS,<seq>` | Query controller state. |
| `HEARTBEAT,<seq>` | Keep-alive while the belt is allowed to run. |
| `RESET_FAULT,<seq>` | Clear a fault into `SAFE_STOP`; does not start the belt. |

## Arduino to RK3588

| Message | Purpose |
| --- | --- |
| `ACK,<seq>,<result>` | Command accepted. |
| `ERROR,<seq>,<reason>` | Command rejected. |
| `EVENT,ARRIVED,<board_id>` | Board is stationary at the camera station. |
| `EVENT,SENSOR_CLEAR,0` | Infrared sensor is clear again. |
| `EVENT,FAULT,<reason>` | Fail-safe stop occurred. |
| `STATE,<state>` | Asynchronous controller-state update. |
| `STATUS,<seq>,<state>,<pwm>,<board_id>` | Status response. |

The board ID is the interlock. `RESULT` and `RELEASE` are rejected when their
ID does not match the board currently held by Arduino.
