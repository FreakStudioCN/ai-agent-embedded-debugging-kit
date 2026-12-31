"""Entry point for one volatile console session, after loading the selected handler."""
import machine


def run_panel(expected):
    global CONFIRMED, POWER_DELAY_MS
    if (machine.unique_id().hex() != expected or sys.implementation._build != 'ESP32_GENERIC_C3'
            or Pin(EN_N)() != 1 or Pin(RELAY)() != 0
            or HOME_DIR != (1, -1, -1) or HOME_BACKOFF != 256):
        raise OSError('board_or_output_mismatch')
    POWER_DELAY_MS = 500  # Wait for switched VMOT before UART configuration.
    poll = select.poll()
    poll.register(sys.stdin, select.POLLIN)
    CONFIRMED = True
    try:
        arm = Arm()
    finally:
        CONFIRMED = False
    try:
        panel(arm, poll)
    finally:
        arm.close()
