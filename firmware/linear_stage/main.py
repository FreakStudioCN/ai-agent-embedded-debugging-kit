"""集成式线轨控制板入口；设备根目录需安装linear_stage包。

上电ENA/DIR/PUL均为高，继电器断开，不自动运动。
GPIO1低允许运动、高短时制动；方向0右、1左；PUL空闲高。
限位停止先结束脉冲输出，再制动100ms，最后断开继电器。
"""

from linear_stage import LinearStage


stage = LinearStage()
move = stage.move
start_move = stage.start_move
update = stage.update
stop = stage.stop
get_status = stage.get_status
read_inputs = stage.read_inputs
reset_encoder = stage.reset_encoder
