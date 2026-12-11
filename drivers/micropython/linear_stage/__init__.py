"""集成式线轨控制板：电平约定与限位停止顺序。

ENA=GPIO1、DIR=GPIO2、PUL=GPIO3；上电高电平为空闲逻辑0。
上电三路GPIO均为高电平，继电器GPIO8为低电平；不自动运动。
方向参数DIR=0向右（GPIO2高）、DIR=1向左（GPIO2低）；默认PUL为8000Hz。
实测GPIO1低允许运动、高用于短时制动；ENA不能套用通用取反公式。
限位制动仅保持100ms；8000Hz的实际转速与编码器毫米换算尚未标定。
限位停止必须先终止RMT脉冲输出并将PUL恢复高电平，再短时锁轴；
100ms后断开继电器，ENA保持高；不得仅断继电器而继续发送脉冲。

LinearStage提供板级控制；导入本包不配置硬件，创建实例后初始化。
"""

from .controller import LinearStage
