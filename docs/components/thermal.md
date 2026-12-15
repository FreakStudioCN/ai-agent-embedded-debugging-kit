# MLX90640BAB 热成像与实机测试

[板端驱动](../../drivers/micropython/mlx90640.py)通过 I²C 读取传感器并计算温度。[电脑端程序](../../host_control/thermal.py)通过 USB 调用驱动，显示热图、标出最高温像素并保存数据。[硬件配置](../../hardware/thermal/inventory.json)记录接线与默认参数，程序不自动读取该文件。

## 2026-12-15 实机结果

使用 ESP32-C3 SuperMini、MicroPython v1.29.0 和 COM58。模块接 3V3 和 GND，GPIO3 接 SCL，GPIO4 接 SDA。总线频率 400 kHz，地址 0x33，发射率设为 0.95。

首次采集出现 `subpage timeout`，状态寄存器始终指向第 0 组。将控制寄存器 0x800D 的第 0 位置 1 后，两组交替更新。驱动收到两组数据才返回完整矩阵。

- 自动识别定位到 COM58，读取到板型、固件版本和传感器在线状态。
- 连续读取 20 帧，序号从 1 到 20，每帧 24 行、32 列，未报告错误。首末帧板端时间相差 24.257 秒，平均约 0.78 帧/秒。
- 另取一帧，最高温 39.37 °C，坐标 (14, 3)。从 (12, 1) 起取 5 × 5 区域，均温 36.08 °C。同一帧设 35 °C 时报警，设 55 °C 时未报警。两者仅为测试值，默认不设报警温度。
- 把电脑端超时设为 0.1 秒，`get_error()` 返回超时信息。恢复到 5 秒并调用 `reset()` 后重新取得温度数据。

### 单帧实测样例

13:03:19（北京时间）另采一帧，最低 22.40 °C，平均 28.03 °C，最高 36.97 °C，位置 (14, 2)。[下载同一帧的温度矩阵](temperatures.csv)。单位为摄氏度，左上角为 (0, 0)，x 向右，y 向下。

![COM58 实测热图，圆圈标出最高温像素](thermal.png)

本次仅接入一块板。未实测多设备并行，未使用标准温源核对绝对测温精度。

## 复现采集

电脑端使用 Python、mpremote、pyserial、NumPy 和 Matplotlib。在仓库根目录执行以下命令。第一条用于向已有 MicroPython 的板子安装驱动，已安装时可跳过。串口号以本机识别结果为准。

```powershell
mpremote connect COM58 resume fs cp drivers/micropython/mlx90640.py :mlx90640.py
python -m host_control.thermal --list
python -m host_control.thermal --port COM58 --status
New-Item -ItemType Directory -Force .runtime | Out-Null
python -m host_control.thermal --port COM58 --no-show --save .runtime/thermal.png --csv .runtime/temperatures.csv
python -m host_control.thermal --port COM58 --live --threshold 35
```

连续模式关闭窗口或按 Ctrl+C 结束。每帧使用一次 raw REPL 请求，正常输出依次为 MLX1、帧号、板端毫秒计时和十六进制编码的 768 个小端 float32 温度值，异常通过单独的错误通道返回。

```python
from host_control.thermal import ThermalCamera

with ThermalCamera("COM58") as camera:
    frame = camera.read_frame()
    print(camera.get_max_temp(frame), camera.get_min_temp(frame), camera.get_avg_temp(frame))
    print(camera.get_region_temp(12, 1, 5, 5, frame))
    print(camera.get_hotspot(35, frame))
```
