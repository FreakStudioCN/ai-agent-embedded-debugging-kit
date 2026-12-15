# Device firmware status

The existing arm UART client is in [drivers/micropython](../drivers/micropython/). It is not the controller firmware. ESP32-C3 integrated stepper/servo controller, lighting and power meter firmware are planned; their production source/build/flash deliverables have not been established in this repository. The [MLX90640 driver](../drivers/micropython/mlx90640.py) runs on ESP32-C3 with MicroPython. See [thermal capture and test results](../docs/components/thermal.md). USB camera/audio connect directly to the PC.
