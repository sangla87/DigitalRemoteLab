"""Controles virtuales (etapa 3): interruptores, pulsadores, modo de reloj y pulso manual.

El servidor no tiene GPIO: el estado de los controles viaja a la FPGA por la UART del USB de
programación (canal B del FT2232), en tramas de 5 bytes (`docs/etapa-3-diseno.md`):

    0xA5 | SW[15:8] | SW[7:0] | btn(4..0), modo(6..5), pulso(7) | XOR de los bytes 1 a 3

Se envía siempre el **estado completo**, no eventos: una trama perdida o repetida no deja nada
desincronizado, y un hilo la reenvía cada pocos décimas de segundo (reconfiguraciones de la FPGA,
USB desconectado y vuelto a conectar, etc.). Solo el servidor abre la UART (un único propietario).
La UART se queda abierta todo el tiempo, también mientras `openFPGALoader` programa por el JTAG
(canal A): verificado con la Nexys 4 (`docs/etapa-3-verificacion-uart.md`).

El puerto real (`SerialTransport`) está detrás de la interfaz `Transport`; `FakeTransport` guarda
las tramas para los tests. Los controles solo actúan sobre diseños compilados desde VHDL (que
llevan el receptor `ctrl_rx`): un `.bit` subido directamente no lo tiene.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from digitalremotelab.errors import DRLError
from digitalremotelab.wrapper import CLOCK_MODES, DEFAULT_CLOCK_MODE

log = logging.getLogger(__name__)

SYNC = 0xA5
BAUD = 115200
N_SWITCHES = 16
N_BUTTONS = 5
KEEPALIVE_S = 0.5  # cada cuánto se reenvía el estado
PULSE_S = 0.05  # cuánto se mantiene a 1 el pulso del reloj manual
RETRY_S = 2.0  # espera antes de reintentar abrir una UART que falla


class ControlsError(DRLError):
    """Fallo de la UART de los controles, o una orden de control inválida."""


@dataclass(frozen=True)
class ControlState:
    switches: int = 0  # bit i = SWi
    buttons: int = 0  # bit i = BTNi (BTN0..BTN4 = BTNC, BTNU, BTNL, BTNR, BTND)
    clock: str = DEFAULT_CLOCK_MODE
    pulse: bool = False

    def encode(self) -> bytes:
        ctl = self.buttons | (int(CLOCK_MODES[self.clock], 2) << 5) | (int(self.pulse) << 7)
        body = bytes([(self.switches >> 8) & 0xFF, self.switches & 0xFF, ctl])
        return bytes([SYNC, *body, body[0] ^ body[1] ^ body[2]])

    def to_dict(self) -> dict:
        return {
            "switches": [bool(self.switches >> i & 1) for i in range(N_SWITCHES)],
            "buttons": [bool(self.buttons >> i & 1) for i in range(N_BUTTONS)],
            "clock": self.clock,
            "pulse": self.pulse,
        }


class Transport(Protocol):
    def write(self, data: bytes) -> None: ...

    def close(self) -> None: ...


class SerialTransport:
    """UART real. Abre el puerto al primer envío y lo reabre solo si se desconecta."""

    def __init__(self, port: str, baud: int = BAUD) -> None:
        self._port = port
        self._baud = baud
        self._serial = None

    def write(self, data: bytes) -> None:
        try:
            import serial
        except ImportError:
            raise ControlsError("Falta pyserial: pip install 'digitalremotelab[uart]'") from None
        try:
            if self._serial is None:
                self._serial = serial.serial_for_url(self._port, self._baud, write_timeout=1.0)
            self._serial.write(data)
            self._serial.flush()
        except (serial.SerialException, OSError) as exc:
            self.close()
            raise ControlsError(f"No se pudo escribir en la UART {self._port}: {exc}") from None

    def close(self) -> None:
        serial_port, self._serial = self._serial, None
        if serial_port is not None:
            try:
                serial_port.close()
            except Exception:  # noqa: BLE001 - un puerto que ya no existe no debe romper nada
                log.debug("Error al cerrar la UART", exc_info=True)


class FakeTransport:
    """Guarda las tramas enviadas. `fail = True` simula la UART desconectada."""

    def __init__(self) -> None:
        self.frames: list[bytes] = []
        self.fail = False

    def write(self, data: bytes) -> None:
        if self.fail:
            raise ControlsError("UART simulada desconectada.")
        self.frames.append(bytes(data))

    def close(self) -> None:
        pass


class Controls:
    def __init__(
        self,
        transport: Transport | None = None,
        keepalive_s: float = KEEPALIVE_S,
        pulse_s: float = PULSE_S,
        retry_s: float = RETRY_S,
    ) -> None:
        self._transport = transport
        self._keepalive_s = keepalive_s
        self._pulse_s = pulse_s
        self._retry_s = retry_s
        self._lock = threading.Lock()
        self._state = ControlState()
        self._enabled = False
        self._connected = False
        self._dropped = False  # la UART se cayó con un diseño cargado y aún no ha vuelto
        self._notice = ""  # aviso para el alumno (p. ej. «se recargó tu diseño»)
        # Se llama (en otro hilo) cuando la UART vuelve tras una caída con un diseño cargado: la
        # placa se ha quedado sin alimentación y sin diseño (la FPGA lo guarda en SRAM).
        self.on_reconnect: Callable[[], None] | None = None
        self._version = 0
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

    # --- consulta ------------------------------------------------------------------------------

    @property
    def available(self) -> bool:
        """Hay una UART configurada."""
        return self._transport is not None

    @property
    def version(self) -> int:
        """Aumenta con cada cambio visible: los clientes web lo usan para refrescarse."""
        with self._lock:
            return self._version

    def snapshot(self) -> dict:
        with self._lock:
            data = self._state.to_dict()
            data.update(
                available=self.available,
                enabled=self._enabled,
                connected=self._connected,
                notice=self._notice,
            )
            return data

    # --- cambios -------------------------------------------------------------------------------

    def set_switch(self, index: int, on: bool) -> None:
        self._set_bit("switches", index, N_SWITCHES, on, "interruptor")

    def set_button(self, index: int, on: bool) -> None:
        self._set_bit("buttons", index, N_BUTTONS, on, "botón")

    def set_clock(self, mode: str) -> None:
        if mode not in CLOCK_MODES:
            raise ControlsError(
                f"Modo de reloj desconocido: «{mode}». Disponibles: {', '.join(CLOCK_MODES)}."
            )
        self._update(clock=mode)

    def pulse(self) -> None:
        """Un pulso del reloj manual: sube el bit y lo baja pasado `pulse_s`."""
        self._update(pulse=True)
        timer = threading.Timer(self._pulse_s, self._release_pulse)
        timer.daemon = True
        timer.start()

    def reset(self, clock: str = DEFAULT_CLOCK_MODE, enabled: bool = True) -> None:
        """Estado inicial de un diseño recién cargado: todo a cero y el modo de reloj elegido."""
        with self._lock:
            self._enabled = enabled
            self._dropped = False
            self._notice = ""
        self._update(replace=ControlState(clock=clock))

    def set_notice(self, text: str) -> None:
        """Aviso que la página muestra junto a los controles (vacío para quitarlo)."""
        with self._lock:
            self._notice = text
            self._version += 1

    def on_programmed(self, job) -> None:
        """Se llama al terminar de cargar un diseño (ver `JobManager`)."""
        self.reset(job.clock_mode or DEFAULT_CLOCK_MODE, enabled=job.kind == "vhdl")

    def _release_pulse(self) -> None:
        self._update(pulse=False)

    def _set_bit(self, field: str, index: int, count: int, on: bool, label: str) -> None:
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < count:
            raise ControlsError(f"El {label} {index!r} no existe (0 a {count - 1}).")
        with self._lock:
            value = getattr(self._state, field)
            value = value | (1 << index) if on else value & ~(1 << index)
        self._update(**{field: value})

    def _update(self, replace: ControlState | None = None, **changes) -> None:
        with self._lock:
            base = replace or self._state
            self._state = ControlState(**{**base.__dict__, **changes})
            self._version += 1
        self._send()

    # --- envío ---------------------------------------------------------------------------------

    def _send(self) -> bool:
        if self._transport is None:
            return False
        with self._lock:
            if not self._enabled:
                return False
            frame = self._state.encode()
        try:
            self._transport.write(frame)
        except ControlsError as exc:
            with self._lock:
                if self._connected:
                    log.warning("%s Se reintenta en segundo plano.", exc)
                    self._dropped = True
                self._connected = False
                self._version += 1
            return False
        recovered = None
        with self._lock:
            if not self._connected:
                log.info("UART de los controles conectada.")
                self._version += 1
            self._connected = True
            if self._dropped:
                self._dropped = False
                recovered = self.on_reconnect
        if recovered is not None:
            log.warning("La UART volvió tras una caída: la placa ha perdido su diseño.")
            threading.Thread(target=recovered, name="drl-recover", daemon=True).start()
        return True

    def start(self) -> None:
        if self._transport is None or (self._thread and self._thread.is_alive()):
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="drl-controls", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=5)
        if self._transport is not None:
            self._transport.close()

    def _run(self) -> None:
        while not self._stop.is_set():
            ok = self._send()
            self._wake.wait(self._keepalive_s if ok else self._retry_s)
            self._wake.clear()
