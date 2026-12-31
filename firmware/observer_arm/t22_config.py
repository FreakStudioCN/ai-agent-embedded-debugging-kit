"""T22 pinout, driver limits and measured calibration. No pin access."""

# 2026-12-10 U1 pad nets. Leave locked until the assembled board is checked.
CONFIRMED = False
STEP = (20, 7, 1)
DIR = (21, 9, 2)
LIMIT = (4, 3, 0)  # NC to ground
EN_N = 8  # Shared active-low enable
RELAY = 10  # Active high, switches 12 V motor power only
SERVO = 5
TMC_IO = 6  # A7-A9 to P4, 1.53k pull-up and 338 ohm series.
TMC_ADDR = (0, 1, 2)  # X/Y/Z via MS1 and MS2
# Each entry: (positive DIR level, min step, max step, max Hz).
# Unloaded X only, relative to a manual zero. DIR high defines positive here.
AXES = ((1, -16, 16, 20), None, None)
# TMC current register codes for every selected V985, not amperes.
IRUN = 9
IHOLD = 4
# Signed direction toward the NC switch. Counts below are STEP pulses at 1/16.
HOME_DIR = (1, -1, -1)  # X forearm, Y upper arm, Z base, positive DIR high
HOME_BACKOFF = 256  # Release budget, included in the total reset distance.
# The PC sends the same reviewed JSON record used by the simulator.
if __name__ != '_t22_ram':
    import json
    with open('reset_steps.json') as stream:
        calibration = json.load(stream)
RESET_STEPS = tuple(calibration['steps'][axis] for axis in 'XYZ')
if (calibration['microsteps'] != 16 or tuple(calibration['home_dir']) != HOME_DIR
        or any(type(n) is not int or n < 1 for n in RESET_STEPS)):
    raise ValueError('invalid_calibration')
HOME_HZ = 125

# Signed search budget in pulses, timeout in ms for manual SEEK.
SEEK = tuple((HOME_DIR[i] * max(3200, RESET_STEPS[i] + HOME_BACKOFF), 210000)
             for i in range(3))
# community_robot_arm v0.81 belt geometry. Verify dimensions, signed DIR
# levels and microsteps per output revolution before allowing G0/G1.
CALIBRATED = False
LOWER_MM, UPPER_MM, TOOL_MM = 120.0, 120.0, 54.0
REV_STEPS = (14400, 14400, 14400)
HOME_XYZ = (0.0, UPPER_MM + TOOL_MM, LOWER_MM)
# (frequency Hz, minimum us, maximum us, open us, close us)
GRIP = (50, 1000, 1500, 1500, 1000)
POWER_DELAY_MS = None  # measured VMOT settling time
START_HZ = 20
MAX_HZ = 200  # software ceiling for bring-up, not a motor rating
