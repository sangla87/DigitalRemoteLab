"""Turnos del laboratorio (etapa 4): una cola por modelo de placa y un turno exclusivo por placa.

Reglas completas en `docs/etapa-4-diseno.md`. Este módulo no sabe nada de placas reales, cámaras ni
compilaciones: solo decide quién tiene cada placa y cuándo. Lo que hay que hacer al empezar y al
terminar un turno (reiniciar los controles, cargar el diseño de reposo…) se enchufa con los
callbacks `on_start` y `on_end`. El reloj se puede inyectar, y `tick()` se llama a mano en los
tests; en producción lo llama un hilo cada segundo (`start()`).

Una placa pasa por `free` → `busy` → `resetting` → `free`. Hasta que `on_end` termina, la placa no
se entrega al siguiente, de modo que nadie recibe una placa con el diseño del anterior cargándose.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from digitalremotelab.errors import DRLError

log = logging.getLogger(__name__)


class SchedulerError(DRLError):
    """No se puede hacer eso con los turnos."""


class NoTurn(SchedulerError):
    """El usuario no tiene turno activo."""


class TurnConflict(SchedulerError):
    """La petición choca con el estado actual de los turnos."""


class QueueFull(SchedulerError):
    """La cola de ese modelo está llena."""


@dataclass
class Slot:
    id: str
    model: str
    state: str = "free"  # free | busy | resetting
    user: str | None = None
    expires: float = 0.0
    last_seen: float = 0.0
    extended: bool = False


@dataclass
class Waiting:
    user: str
    last_seen: float


@dataclass
class _Events:
    calls: list[Callable[[], None]] = field(default_factory=list)

    def add(self, fn: Callable[[], None]) -> None:
        self.calls.append(fn)

    def run(self) -> None:
        for fn in self.calls:
            fn()


def _thread_runner(fn: Callable[[], None]) -> None:
    threading.Thread(target=fn, name="drl-turn-end", daemon=True).start()


class Scheduler:
    def __init__(
        self,
        boards: Iterable[tuple[str, str]],
        *,
        turn_s: float = 600.0,
        extend_s: float = 300.0,
        extend_window_s: float = 180.0,
        idle_timeout_s: float = 120.0,
        queue_timeout_s: float = 30.0,
        max_waiting: int = 30,
        clock: Callable[[], float] = time.monotonic,
        on_start: Callable[[str, str], None] | None = None,
        on_end: Callable[[str, str], None] | None = None,
        runner: Callable[[Callable[[], None]], None] = _thread_runner,
    ) -> None:
        self._slots = {board_id: Slot(board_id, model) for board_id, model in boards}
        self._queues: dict[str, list[Waiting]] = {s.model: [] for s in self._slots.values()}
        self.turn_s = turn_s
        self.extend_s = extend_s
        self.extend_window_s = extend_window_s
        self.idle_timeout_s = idle_timeout_s
        self.queue_timeout_s = queue_timeout_s
        self.max_waiting = max_waiting
        self._clock = clock
        self._on_start = on_start
        self._on_end = on_end
        self._runner = runner
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def models(self) -> list[str]:
        return list(self._queues)

    # --- acciones del usuario --------------------------------------------------------------------

    def join(self, user: str, model: str) -> dict:
        """Pide turno para un modelo. Es idempotente si ya estaba en esa cola o con turno."""
        events = _Events()
        with self._lock:
            if model not in self._queues:
                known = ", ".join(self._queues)
                raise SchedulerError(f"No hay placas del modelo «{model}». Disponibles: {known}.")
            current = self._find(user)
            if current is not None:
                if current[1] != model:
                    raise TurnConflict(
                        f"Ya estás en la cola o con turno de otro modelo ({current[1]}). "
                        "Termina ese turno antes de pedir otro."
                    )
                return self._status(user)
            queue = self._queues[model]
            if len(queue) >= self.max_waiting:
                raise QueueFull(f"La cola de {model} está llena. Inténtalo más tarde.")
            queue.append(Waiting(user, self._clock()))
            self._assign(model, events)
            result = self._status(user)
        events.run()
        return result

    def leave(self, user: str) -> dict:
        """Sale de la cola o termina el turno."""
        events = _Events()
        with self._lock:
            for queue in self._queues.values():
                queue[:] = [w for w in queue if w.user != user]
            for slot in self._slots.values():
                if slot.state == "busy" and slot.user == user:
                    self._end(slot, events)
            result = self._status(user)
        events.run()
        return result

    def extend(self, user: str) -> dict:
        """Prórroga única, solo si nadie espera ese modelo."""
        with self._lock:
            slot = self._active_slot(user)
            if slot is None:
                raise NoTurn("No tienes turno.")
            if slot.extended:
                raise TurnConflict("Ya has usado la prórroga de este turno.")
            if slot.expires - self._clock() > self.extend_window_s:
                minutes = round(self.extend_window_s / 60)
                raise TurnConflict(
                    f"La prórroga solo está disponible en los últimos {minutes} minutos del turno."
                )
            if self._queues[slot.model]:
                raise TurnConflict("Hay alumnos esperando: no se puede prorrogar.")
            slot.expires += self.extend_s
            slot.extended = True
            slot.last_seen = self._clock()
            return self._status(user)

    # --- consulta --------------------------------------------------------------------------------

    def status(self, user: str) -> dict:
        """Estado del usuario. Consultarlo es el «latido» que mantiene vivo su turno o su sitio."""
        with self._lock:
            return self._status(user)

    def board_of(self, user: str) -> str | None:
        """Placa del turno activo del usuario (y cuenta como latido), o None."""
        with self._lock:
            slot = self._active_slot(user)
            if slot is None:
                return None
            slot.last_seen = self._clock()
            return slot.id

    def require_board(self, user: str) -> str:
        board = self.board_of(user)
        if board is None:
            raise NoTurn("Necesitas un turno para hacer eso. Pídelo primero.")
        return board

    def owner(self, board_id: str) -> str | None:
        with self._lock:
            slot = self._slots[board_id]
            return slot.user if slot.state == "busy" else None

    def boards(self) -> list[dict]:
        with self._lock:
            return [
                {
                    "id": s.id,
                    "model": s.model,
                    "state": {"free": "free", "busy": "busy", "resetting": "resetting"}[s.state],
                    "waiting": len(self._queues[s.model]),
                }
                for s in self._slots.values()
            ]

    # --- paso del tiempo -------------------------------------------------------------------------

    def tick(self) -> None:
        events = _Events()
        with self._lock:
            now = self._clock()
            for queue in self._queues.values():
                queue[:] = [w for w in queue if now - w.last_seen <= self.queue_timeout_s]
            for slot in self._slots.values():
                if slot.state != "busy":
                    continue
                if now >= slot.expires or now - slot.last_seen > self.idle_timeout_s:
                    self._end(slot, events)
            for model in self._queues:
                self._assign(model, events)
        events.run()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="drl-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        while not self._stop.wait(1.0):
            try:
                self.tick()
            except Exception:  # el planificador no debe morir por un fallo de un callback
                log.exception("Error en el planificador")

    # --- interior (con el cerrojo tomado) ---------------------------------------------------------

    def _find(self, user: str) -> tuple[str, str] | None:
        """(`waiting` o `active`, modelo) del usuario, o None."""
        for model, queue in self._queues.items():
            if any(w.user == user for w in queue):
                return "waiting", model
        for slot in self._slots.values():
            if slot.state == "busy" and slot.user == user:
                return "active", slot.model
        return None

    def _active_slot(self, user: str) -> Slot | None:
        now = self._clock()
        for slot in self._slots.values():
            if slot.state == "busy" and slot.user == user and now < slot.expires:
                return slot
        return None

    def _assign(self, model: str, events: _Events) -> None:
        queue = self._queues[model]
        for slot in self._slots.values():
            if not queue:
                return
            if slot.model != model or slot.state != "free":
                continue
            waiting = queue.pop(0)
            now = self._clock()
            slot.state = "busy"
            slot.user = waiting.user
            slot.expires = now + self.turn_s
            slot.last_seen = now
            slot.extended = False
            if self._on_start:
                events.add(lambda b=slot.id, u=waiting.user: self._call(self._on_start, b, u))

    def _end(self, slot: Slot, events: _Events) -> None:
        user, slot.state, slot.user = slot.user, "resetting", None
        board_id = slot.id

        def reset() -> None:
            if self._on_end and user is not None:
                self._call(self._on_end, board_id, user)
            follow = _Events()
            with self._lock:
                slot.state = "free"
                self._assign(slot.model, follow)
            follow.run()

        events.add(lambda: self._runner(reset))

    @staticmethod
    def _call(fn: Callable[[str, str], None], board_id: str, user: str) -> None:
        try:
            fn(board_id, user)
        except Exception:
            log.exception("Error al gestionar el turno de la placa %s", board_id)

    def _status(self, user: str) -> dict:
        now = self._clock()
        for model, queue in self._queues.items():
            for position, waiting in enumerate(queue, start=1):
                if waiting.user == user:
                    waiting.last_seen = now
                    return {
                        "state": "waiting",
                        "model": model,
                        "position": position,
                        "waiting": len(queue),
                    }
        slot = self._active_slot(user)
        if slot is not None:
            slot.last_seen = now
            return {
                "state": "active",
                "model": slot.model,
                "board": slot.id,
                "remaining_s": max(0, round(slot.expires - now)),
                "can_extend": (
                    not slot.extended
                    and not self._queues[slot.model]
                    and slot.expires - now <= self.extend_window_s
                ),
                "extended": slot.extended,
                "waiting": len(self._queues[slot.model]),
            }
        return {"state": "none"}
