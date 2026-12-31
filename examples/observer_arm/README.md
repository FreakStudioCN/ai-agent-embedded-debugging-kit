# T22 | ESP32-C3 观察机械臂

适用板为 ESP32-C3 SuperMini 三轴步进与 SG90 夹爪控制板，驱动模块为 TMC2209 V985。接线依据是 [2026-12-10 嘉立创工程](../../hardware/observer_arm/control_board/2026-12-10/) 和 12 月实测样板。仓库没有确认 12 月 16 日生产文件与备份完全相同，换板先核对丝印、跳线和实装阻值。

12 月 30 日样板记录为三轴找限位后回退 X1020、Y1900、Z3640，夹爪空载开合。计数表示完成的 STEP 脉冲，不提供编码器位置。整理后的程序仍需实机复查。[原实机录像](https://f1829ryac0m.feishu.cn/wiki/IWVXw7ahpiAuyckT0Qccio5ynNc#doxcnpj8mEB61Z40ODj6grz3QMd) 需内部权限，未验证带载启停和实际抓取。

## 断电接线

先支撑双臂，断开 12 V 和 USB，等 VMOT 放电。按插座脚号接线，不按线色判断。J2–J4 的 1、2、3、4 脚依次为 A2、A1、B1、B2，万用表确认每对属于同一绕组。常闭限位接 1 脚信号和 2 脚 GND，松开为低，压下或断线为高。

- X 小臂用 U3、J2、J7，STEP/DIR/限位接 GPIO20/21/4，找限位为正向，UART 地址 0。
- Y 大臂用 U4、J3、J8，STEP/DIR/限位接 GPIO7/9/3，找限位为反向，UART 地址 1。
- Z 底座用 U5、J4、J9，STEP/DIR/限位接 GPIO1/2/0，找限位为反向，UART 地址 2。
- J5 的 1、2、3 脚为 GND、5 V、GPIO5 PWM。SG90 用 50 Hz，M3 闭合 1000 µs，M5 张开 1500 µs，PWMOFF 停止输出。三个窗口不主动驱动夹爪。
- J1 或 J6 选择一路 12 V，1 脚正、2 脚 GND。GPIO10 高电平接通电机继电器，GPIO8 低电平共用使能。继电器不切断舵机 5 V。USB 数据线接 SuperMini 原生 USB。
- A1 至 A6 依次选 0、0、1、0、0、1，A7 至 A9 均接 1–2，模块 P4 接单线 UART。样板 GPIO6 总线上拉至 3.3 V 等效约 1.53 kΩ，串联约 338 Ω。板内 UART1 为 19200 8N1，不接外部串口。

## Windows 控制台

从仓库根目录在 PowerShell 运行。使用带 Tk 的 CPython 3.14、pyserial 3.5、mpremote 1.29.0。板上预装 MicroPython 1.29.0 ESP32_GENERIC_C3，需原生 USB REPL、esp32.RMT 和 machine.PWM。窗口通过 USB 把 [板端代码](../../firmware/observer_arm/) 加载到 RAM，不写 Flash，无需另行构建。独立导入 arm 默认锁定，XYZ 标定未开放。旧控制器的 [host_control.session](../../host_control/session.py) 和 115200 串口指令入口不用于这块板。

```powershell
python -m pip install mpremote==1.29.0 pyserial==3.5
python -B examples/observer_arm/reset_console.pyw --help
```

首次识别时断开 12 V，单独接目标板 USB。先查设备管理器、插拔前后的端口列表和板卡登记号。选择原生 USB 串行接口。不要凭端口序号或列表第一项选板。新板首次登记时在已确认实物的 MicroPython REPL 中执行 `import machine; print(machine.unique_id().hex())`，记录 12 位十六进制 ID 并退出 REPL。后续使用独立记录的板号。控制台先匹配 USB 序列号，再核对芯片 ID、固件类型、使能和继电器状态。不匹配或序列号缺失时停止，不能跳过校验。

```powershell
python -m serial.tools.list_ports -v
$port = Read-Host 'USB COM port'
$board = Read-Host 'Trusted board ID (12 hex digits)'
python -B examples/observer_arm/reset_console.pyw --port $port --board-id $board
```

首次只接 USB 看状态。正常为 Drives off、Open switches none。逐个按下并松开，只有对应字母出现再消失。关窗口，支撑双臂，确认全程无遮挡、夹爪空载、可随时断开 12 V，再接动力电源并重新启动。只开一个窗口。普通启动不会自动运动。Move 定步点动不会在松手时停止，Hold 按住点动才会松手停止。Esc 切断电机继电器并使计数失效。不要给日常启动命令加 `--find-once`，该选项明确请求空闲时自动找一次限位。

- [三轴复位](reset_console.pyw) 的 Home to saved pose 先交替寻找 Y、X，依次退出 Y、X，再寻找并退出 Z。正常显示 Ready, powered、1020/1900/3640 和 none。此时保持通电，不要手扳。Find switches 单独找 Y、X、Z，各退 256 微步。Toward 减少距限位计数，Away 增加。单次 1–3200 微步，20–200 Hz。没有标定远端行程，勿把输入上限当成机械安全范围。
- [单轴方向检查](home_console.pyw) 用同一命令替换脚本名。先检查限位，再解锁、选方向、勾选现场确认，按住直到回退结束。最多找 3200 微步，回退 1–64 微步，速度 20–200 Hz。松手或移出中止。成功方向仅记录在本机 .runtime 目录，不改正式方向。
- [底座点动](z_console.pyw) 同样替换脚本名。支持定步和按住，先用小步、20 Hz 核实方向。X、Y 不保持力矩，必须外部支撑。窗口退出后不保留计数。

## 校准和仿真

唯一复位数据是 [firmware/observer_arm/reset_steps.json](../../firmware/observer_arm/reset_steps.json)。home_dir 依次表示 X/Y/Z 朝限位的 DIR 符号，正为高，负为低。steps 为从触点沿相反方向到目标的正整数脉冲数，16 细分，256 插值不再乘入。退出开关的步数包含在总数内。每输出轴每圈按 14400 微步估算。

在三轴窗口确认姿态后用 Save current offsets 覆盖这份文件。保存和加载时按寻限超时、慢速脱离和加减速估算，超过整段 350 秒时限则拒绝。关窗后重新启动加载新预算，刷新仿真页读取同一文件，无需复制。单独部署时要连同 JSON 一起更新。方向、细分和舵机范围见 [t22_config.py](../../firmware/observer_arm/t22_config.py)。[归零程序](../../firmware/observer_arm/homing.py) 以最高 125 Hz 自动复位，20 Hz 脱离触点，256 步内未释放则停止。接触需 150 ms 内稳定 20 ms。电源等待 500 ms 后逐个检查 [驱动寄存器](../../firmware/observer_arm/tmc2209.py)。

离线运行 `python -B simulator/serve.py`，打开 http://127.0.0.1:8767/ ，确认 Saved 1020 / 1900 / 3640，再点复位演示。页面通过本地服务的 /reset_steps.json 读取唯一源，不能用普通静态目录替代。演示检查寻限步数预算，按 125 Hz 的十倍速估算，不模拟实际开关释放时刻、低速脱离、加减速或超时，不向设备发指令。

## 急停和恢复

危险时立即切断 12 V，并断开任何独立舵机供电。Esc 请求停止并断开电机继电器，不能替代硬件断电。窗口正常关闭会请求停机并释放串口。按住续期超时为 180 ms，控制台失联时板端按三轴、单轴、底座模式分别在 450、500、550 ms 后退出循环清理，实际停车时间待测。

出现 Fault、断线或卡滞时先断电并托住双臂，排查接线、开关和阻挡。所有常闭输入恢复后再供电，选择 Clear fault 或 Unlock / Clear fault。Disconnected 时关闭窗口，核对端口与板号再连接。掉电或故障后重新找限位，不沿用原位置。tmc 类故障先检查模块方向、驱动供电、地址和单线电阻，不反复使能。
