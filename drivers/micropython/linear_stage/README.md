# 线轨板端驱动（套装内直接维护）

## 集成式控制板：当前实测入口

[板端main.py](../../../firmware/linear_stage/main.py)用于XIAO ESP32S3集成式控制板，上电只初始化，不自动运动，继电器默认关闭。

- GPIO1=ENA、GPIO2=DIR、GPIO3=PUL，上电三路均为高电平（空闲逻辑0）。
- 实测GPIO1低允许运动，高用于短时制动；ENA不能直接套用通用取反公式。方向参数0向右（GPIO2高）、1向左（GPIO2低）。
- PUL空闲高，发送10us低脉冲；默认8000Hz，按此前3200脉冲/圈和300rpm的50%计算，实际转速未测量。
- 左限位GPIO4、中位GPIO5、右限位GPIO6，外部上拉、触发为低，不启用内部上下拉；编码器A=GPIO44、B=GPIO7，采用AB四倍频有符号计数。
- 继电器GPIO8高吸合、低断开。限位触发后停止追加脉冲，等当前批次结束，停止RMT并恢复PUL高，GPIO1高保持100ms后断电。默认从200Hz起步，首批1脉冲约5ms，达到8000Hz后每批8脉冲约1ms。持续调用 `update()` 时，单批等待达到50ms仍未完成则先断电，返回 `rmt_timeout`。机械停车距离未测。
- 允许从当前已触发的一端向另一端退出；运行中目标限位触发或已离开的原端限位再次触发，均停止并短时制动。停止、完成和异常退出后均断开继电器。

部署时将 `firmware/linear_stage/main.py` 复制到板端 `/main.py`，将整个 `drivers/micropython/linear_stage` 包复制到 `/lib/linear_stage`。REPL中调用`move(1000, dir=0)`向右或`move(1000, dir=1)`向左；返回驱动脉冲数、停止原因、编码器净计数、中位经过状态和不连续相位跳变次数。`stop()`取消后续批次。编码器连续200ms无变化时默认停机，不用于位置控制。

2026-12-10已实测接入三路接近开关、编码器和步进驱动器，完成左→右→左往返，两端限位停止且途中检测到中位。向右601224脉冲/编码器−224775，向左601112脉冲/编码器+225090；综合约2.6727驱动脉冲/四倍频计数（接近8:3）。出现134次不连续相位跳变，比例仅作暂测值，不能用于精确定位或直接确定毫米行程、实际细分与转速。

[项目实测说明](https://f1829ryac0m.feishu.cn/docx/GkRcdIMzYopDcHxjl7yc2EIQnm8)。

## 旧独立接线入口

当前维护源为本目录tb6600.py、linear_stage_inputs.py，不是Git子模块。普通克隆套装即可获得源码，不需要独立线轨仓库权限或初始化。

板级引脚与RMT构造在firmware/linear_stage/bringup.py；3200Hz以上的300rpm请求是firmware/linear_stage/rpm_300_test.py实验，不扩大TB6600驱动0.3.2本身的50–3200Hz承诺。使用例程在examples/linear_stage，测试在tests，硬件/电平转换说明在hardware/linear_stage，组件入口在docs/components/linear_stage.md。

开发时直接在本仓库修改、测试、提交和推送，不再更新外部提交指针或运行同步脚本。部署到板端复制本目录中的原文件，勿复制父目录的旧PC导入兼容转发。导入模块不分配GPIO或发脉冲。

原来源：https://github.com/FreakStudioCN/micropython-linear-stage ，8b184a4；MIT许可证及原署名见LICENSE。历史记录和文件散列见hardware/linear_stage/provenance.json及docs/archive/linear_stage_source；旧仓库不删除，迁入后不作为套装的同步上游。
