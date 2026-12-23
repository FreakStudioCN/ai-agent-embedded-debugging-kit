"""集成式线轨控制板入口；设备根目录需安装linear_stage包。

上电ENA/DIR/PUL均为高，继电器断开，不自动运动。
GPIO1低允许运动、高短时制动；方向0右、1左；PUL空闲高。
限位停止先结束脉冲输出，再制动100ms，最后断开继电器。
"""

from linear_stage import LinearStage
from linear_stage.controller import DEFAULT_FREQUENCY_HZ


stage = LinearStage()
start_move = stage.start_move
update = stage.update
stop = stage.stop
get_status = stage.get_status
read_inputs = stage.read_inputs
reset_encoder = stage.reset_encoder


def show(s):
    pins = s['inputs']
    direction = ('right-', 'left+')[s['dir']] if s['busy'] else 'idle'
    zero = 'seeking' if s['homing'] else ('set' if s['homed'] else 'unknown')
    print('T37', s['state'], 'zero', zero, 'dir', direction,
          'enc', s['encoder'], 'pos', s['position'] if s['homed'] else 'unknown',
          'L/M/R', int(pins['left']), int(pins['home']), int(pins['right']),
          'pulses', s['pulses'], 'mid/err', s['mid_encoder'], s['mid_error'],
          'end/err', s['limit_encoder'], s['limit_error'], 'relay', s['relay_on'])


def move(pulses, dir=0, frequency_hz=DEFAULT_FREQUENCY_HZ):
    result = stage.move(pulses, dir, frequency_hz, show)
    show(result)
    return result


def seek_zero(pulses):
    result = stage.seek_zero(pulses, show)
    show(result)
    return result


show(get_status())
