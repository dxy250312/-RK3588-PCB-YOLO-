# 传送带联调

该模块连接 GTK4 控制界面、RK3588 上的 Python 桥和 Arduino UNO。桥通过标准输入输出传输 JSON 行，通过 115200 8N1 串口传输控制指令。详见[串口协议](CONVEYOR_PROTOCOL.md)。

## 选择工作模式

| 模式 | 启动脚本 | 到位信号与停车路径 |
| --- | --- | --- |
| 只读 GPIO（默认） | `sh run_gpio_only.sh` | GPIO105 触发，不通过串口控制电机 |
| 红外传感器 | `sh run_vendor_ir.sh` | Arduino D13 检测低电平，本地停车后上报 |
| 隔离光电传感器 | `sh run_photoelectric.sh` | RK3588 的 GPIO105 读取高电平，经串口请求 Arduino 停车 |

在 Arduino 模式下，到位的板件会获得一个 ID。检测通过时发送带对应 ID 的 OK 结果，缺陷件会保持停车，等待人工确认。错误 ID 不应触发放行。心跳超时是辅助保护，不能代替独立急停。

## 编译与接线

1. 在主 README 的 GTK 工程目录执行 Meson 构建。回到仓库根目录，用 Python 3.10 或更新版本准备串口依赖。只读 GPIO 模式无需安装 pyserial。
2. Arduino 模式需在 Arduino IDE 中安装 LiquidCrystal I2C 1.1.2，再根据传感器选择 `arduino/vendor_ir/vendor_ir.ino` 或 `arduino/photoelectric_gpio/photoelectric_gpio.ino`。两套程序都面向 UNO，LCD 使用 0x27 地址和 16 × 2 字符布局。
3. 核对 L298N 的 PWM、IN1、IN2 分别接 D3、D4、D5。使用合适的独立电机电源和硬件急停。**12 V 光电信号必须经光耦等隔离和电平转换，严禁直接接入 RK3588 或 Arduino。**
4. 对应板卡必须将 GPIO3_B1 配成输入。仅对支持 sysfs 且编号为 105 的系统，可参考 `setup/prepare_gpio105.sh`。接入多块串口设备时优先用 `/dev/serial/by-id/` 的稳定路径，避免误选控制器。`setup/99-pcb-conveyor.rules` 只供单设备环境参考。

```sh
python3 -m pip install -r requirements-conveyor.txt
PYTHONPATH=src python3 -m unittest discover -s tests/conveyor -v
python3 src/run_conveyor_bridge.py --help
```

## 运行前检查

确认相机设备、模型路径和拍照命令均与本机一致。断开电机动力，先验证启动、掉线和恢复路径。红外方案的启动示例如下，串口需替换为实际设备。

```sh
PCB_CONVEYOR_SERIAL=/dev/ttyUSB0 sh run_vendor_ir.sh
```

先空载实测到位停车、心跳中断停车、重复触发、过期 ID 拒绝、NG 等待和人工确认。相机或模型异常时验证设备能保持停止。检查光照、板面反光和停车位置后再进行连续测试。

本次发布进行了 Python 状态机和协议测试，以及两份 UNO 固件编译。GTK 和 RK3588 实机联调仍需验证。
