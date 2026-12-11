# 线轨硬件资料

集成式线轨控制板已接入三路接近开关、编码器和步进驱动器，完成一次左→右→左往返测试；编码器计数精度、毫米换算与重复定位尚未标定。历史独立TB6600接线与当前集成板分开。

- [2026-12-03可编辑工程与原理图PDF](integrated_control_board/2026-12-03/)
- [2026-12-10组装照片](integrated_control_board/assembly/2026-12-10/)
- [集成式线轨控制板 v1.0：原理图、PCB、新ICON、接线、最新BOM及主控替代说明](integrated_control_board/v1.0/2026-11-26/README.md)
- [采购链接、实际型号/参数与待补尺寸](specifications.md)
- [机器可读清单与最新已记录实验](inventory.json)
- [工业传感器/电平转换核对](sensor-inputs.md)
- [历史来源、许可证与迁入记录](provenance.json)
- [板端接线/安装步骤](../../firmware/linear_stage/README.md)
- [机械/CAD资料状态](../../mechanical/linear_stage/README.md)
- [验证与现场反馈记录](../../docs/components/linear_stage-verification.md)

采购参考：https://m.tb.cn/h.jPBVUNk?tk=7tkJ63pNKF4 （总任务2.1原链接）。页面本次未成功读取，未收到滑台CAD或原始硬件工程；尺寸/导程/行程等待厂家资料或量具实测。商品链接不作为CAD，旧脉冲数量不作为实测毫米。

当前集成板：GPIO1→ENA、GPIO2→DIR、GPIO3→PUL、GPIO4/5/6→左/中/右接近开关、GPIO44/7→编码器A/B、GPIO8→电源继电器。驱动器接口共阳极；GPIO1低允许运动、高短时制动；GPIO2高向右、低向左；PUL空闲高。停止脉冲后短时制动100ms，再断开继电器。完整使用说明见../../drivers/micropython/linear_stage/README.md。

2026-11-24起硬件、固件、驱动、示例、测试和文档均在套装直接维护，不再外部同步。以前的核对过程完整保存在docs/archive/linear_stage_source/hardware-notes-before-integration.md；其中未知/限制是当时状态，以当前清单及组件验证记录为准。

资料来源为总任务第2.1、2.3、4.2–4.3节及已记录的用户确认；规划不作为到货证据。

[实物视频截帧](../../docs/assets/readme/linear-stage.jpg)及[图片来源](../../docs/assets/readme/README.md)随双语README资料保留；照片不证明尺寸/定位精度，也不代替CAD。
