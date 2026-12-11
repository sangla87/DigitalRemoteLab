import time

import pytest

from digitalremotelab.controls import (
    SYNC,
    Controls,
    ControlsError,
    ControlState,
    FakeTransport,
    SerialTransport,
)
from digitalremotelab.jobs import Job


def wait_until(predicate, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.005)
    return False


def decode(frame: bytes) -> dict:
    """Decodifica una trama como lo hace ctrl_rx.vhd (sincronismo y suma incluidos)."""
    assert len(frame) == 5 and frame[0] == SYNC
    hi, lo, ctl, xor = frame[1:]
    assert xor == hi ^ lo ^ ctl
    return {
        "sw": hi << 8 | lo,
        "btn": ctl & 0x1F,
        "mode": ctl >> 5 & 3,
        "pulse": bool(ctl >> 7),
    }


def test_frame_layout_matches_the_design_doc():
    state = ControlState(switches=0x81C3, buttons=0b10101, clock="manual", pulse=True)
    assert state.encode() == bytes([0xA5, 0x81, 0xC3, 0xF5, 0x81 ^ 0xC3 ^ 0xF5])
    assert decode(ControlState().encode()) == {"sw": 0, "btn": 0, "mode": 1, "pulse": False}


@pytest.mark.parametrize(("clock", "bits"), [("1khz", 0), ("1hz", 1), ("10hz", 2), ("manual", 3)])
def test_clock_mode_bits_agree_with_the_wrapper(clock, bits):
    assert decode(ControlState(clock=clock).encode())["mode"] == bits


def make():
    transport = FakeTransport()
    controls = Controls(transport, keepalive_s=0.02, pulse_s=0.03, retry_s=0.02)
    return controls, transport


def test_nothing_is_sent_until_a_vhdl_design_is_loaded():
    controls, transport = make()
    controls.set_switch(0, True)
    assert transport.frames == []
    assert controls.snapshot()["enabled"] is False


def test_switches_and_buttons_update_the_full_state():
    controls, transport = make()
    controls.reset("1khz")
    controls.set_switch(0, True)
    controls.set_switch(15, True)
    controls.set_button(4, True)
    assert decode(transport.frames[-1]) == {"sw": 0x8001, "btn": 0b10000, "mode": 0, "pulse": False}
    controls.set_switch(0, False)
    controls.set_button(4, False)
    assert decode(transport.frames[-1])["sw"] == 0x8000
    assert decode(transport.frames[-1])["btn"] == 0
    snap = controls.snapshot()
    assert snap["switches"][15] is True and snap["switches"][0] is False
    assert len(snap["switches"]) == 16 and len(snap["buttons"]) == 5


@pytest.mark.parametrize("index", [-1, 16, "1", None, True, 1.5])
def test_invalid_switch_index(index):
    controls, _ = make()
    with pytest.raises(ControlsError):
        controls.set_switch(index, True)


def test_invalid_button_and_clock():
    controls, _ = make()
    with pytest.raises(ControlsError):
        controls.set_button(5, True)
    with pytest.raises(ControlsError, match="reloj"):
        controls.set_clock("2hz")


def test_pulse_goes_up_and_comes_down():
    controls, transport = make()
    controls.reset("manual")
    controls.pulse()
    assert decode(transport.frames[-1])["pulse"] is True
    assert wait_until(lambda: decode(transport.frames[-1])["pulse"] is False)
    assert controls.snapshot()["pulse"] is False


def test_reset_clears_controls_and_sets_the_initial_clock():
    controls, transport = make()
    controls.reset("1khz")
    controls.set_switch(3, True)
    controls.set_button(1, True)
    controls.reset("10hz")
    assert decode(transport.frames[-1]) == {"sw": 0, "btn": 0, "mode": 2, "pulse": False}


def test_on_programmed_enables_only_for_vhdl_jobs():
    controls, transport = make()
    controls.on_programmed(Job("a", "bit", "n1", None))
    assert controls.snapshot()["enabled"] is False and transport.frames == []
    controls.on_programmed(Job("b", "vhdl", "n1", "1hz"))
    assert controls.snapshot()["enabled"] is True
    assert decode(transport.frames[-1])["mode"] == 1


def test_without_uart_the_state_is_kept_but_nothing_breaks():
    controls = Controls(None)
    controls.reset("1hz")
    controls.set_switch(2, True)
    snap = controls.snapshot()
    assert snap["available"] is False and snap["switches"][2] is True
    controls.start()  # sin transporte no arranca ningún hilo
    controls.stop()


def test_keepalive_resends_the_state_and_recovers_after_a_disconnection():
    controls, transport = make()
    controls.reset("1khz")
    controls.set_switch(7, True)
    controls.start()
    try:
        assert wait_until(lambda: len(transport.frames) >= 4)  # reenvío periódico
        transport.fail = True  # USB desconectado
        assert wait_until(lambda: controls.snapshot()["connected"] is False)
        controls.set_switch(8, True)  # un cambio con la UART caída no rompe nada
        count = len(transport.frames)
        transport.fail = False  # USB reconectado
        assert wait_until(lambda: len(transport.frames) > count)
        assert controls.snapshot()["connected"] is True
        assert decode(transport.frames[-1])["sw"] == 0x0180  # el estado completo, también SW8
    finally:
        controls.stop()


def test_version_changes_with_every_visible_change():
    controls, _ = make()
    controls.reset("1khz")
    before = controls.version
    controls.set_switch(1, True)
    assert controls.version > before


def test_serial_transport_writes_through_pyserial_and_reopens():
    pytest.importorskip("serial")
    transport = SerialTransport("loop://")
    transport.write(b"\xa5\x00\x00\x00\x00")
    first = transport._serial
    assert first is not None
    first.close()  # puerto roto: el siguiente envío falla y el posterior reabre
    with pytest.raises(ControlsError):
        transport.write(b"\x00")
    transport.write(b"\xa5\x00\x00\x00\x00")
    assert transport._serial is not None and transport._serial is not first
    transport.close()


def test_serial_transport_reports_a_missing_port():
    pytest.importorskip("serial")
    with pytest.raises(ControlsError, match="UART"):
        SerialTransport("/dev/serial/by-id/no-existe").write(b"\x00")


def test_reconnect_after_a_drop_fires_the_callback_once():
    controls, transport = make()
    calls = []
    controls.on_reconnect = lambda: calls.append(1)
    controls.reset("1khz")
    controls.start()
    try:
        assert wait_until(lambda: controls.snapshot()["connected"])
        transport.fail = True
        assert wait_until(lambda: controls.snapshot()["connected"] is False)
        transport.fail = False
        assert wait_until(lambda: calls)
        time.sleep(0.15)
        assert calls == [1]  # una sola vez, no en cada reenvío
    finally:
        controls.stop()


def test_a_failure_before_the_first_connection_is_not_a_recovery():
    controls, transport = make()
    calls = []
    controls.on_reconnect = lambda: calls.append(1)
    transport.fail = True
    controls.reset("1khz")  # nunca llegó a conectar: el diseño se acaba de cargar
    controls.start()
    try:
        time.sleep(0.1)
        transport.fail = False
        assert wait_until(lambda: controls.snapshot()["connected"])
        time.sleep(0.1)
        assert calls == []
    finally:
        controls.stop()


def test_notice_is_shown_and_cleared_by_a_new_design():
    controls, _ = make()
    controls.reset("1khz")
    controls.set_notice("hola")
    assert controls.snapshot()["notice"] == "hola"
    controls.reset("1khz")
    assert controls.snapshot()["notice"] == ""
