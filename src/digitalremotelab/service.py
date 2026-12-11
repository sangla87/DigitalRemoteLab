"""El laboratorio completo con turnos (etapa 4): une placas, cámaras, controles, trabajos y turnos.

`LabService` es lo que usa la web. Cada placa tiene su cámara y sus controles; el planificador
(`scheduler.py`) decide quién tiene cada placa; el gestor de trabajos (`jobs.py`) compila y carga
solo para quien tiene el turno. Al empezar un turno los controles se ponen a cero y desactivados; al
terminar se cancelan los trabajos pendientes, se desactivan los controles y se carga el diseño de
reposo (`docs/etapa-4-diseno.md`), todo bajo la cerradura de la placa.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from pathlib import Path

from digitalremotelab.config import LabConfig
from digitalremotelab.controls import Controls
from digitalremotelab.errors import DRLError
from digitalremotelab.jobs import JobManager
from digitalremotelab.lab import Lab
from digitalremotelab.scheduler import Scheduler
from digitalremotelab.stream import CameraStream

log = logging.getLogger(__name__)


def idle_bitstream_path(config: LabConfig, model: str) -> Path:
    """Dónde guarda `drl build-idle` el diseño de reposo de un modelo."""
    return Path(config.work_dir) / "idle" / f"{model}.bit"


class LabService:
    def __init__(
        self,
        lab: Lab,
        streams: Mapping[str, CameraStream],
        controls: Mapping[str, Controls],
        scheduler: Scheduler | None = None,
        manager: JobManager | None = None,
    ) -> None:
        self.lab = lab
        self.streams = dict(streams)
        self.controls = dict(controls)
        config = lab.config
        for board in config.boards:
            if board.id not in self.streams or board.id not in self.controls:
                raise DRLError(f"Falta la cámara o los controles de la placa {board.id}.")
        self.manager = manager or JobManager(
            lab, on_programmed=self._on_programmed, compile_slots=config.compile_slots
        )
        self.scheduler = scheduler or Scheduler(
            [(b.id, b.model) for b in config.boards],
            turn_s=config.turn_s,
            extend_s=config.extend_s,
            extend_window_s=config.extend_window_s,
            idle_timeout_s=config.idle_timeout_s,
            queue_timeout_s=config.queue_timeout_s,
            max_waiting=config.max_waiting,
            on_start=self._turn_started,
            on_end=self._turn_ended,
        )

        for board_id, controls in self.controls.items():
            controls.on_reconnect = lambda b=board_id: self._recover(b)

    # --- ciclo de vida -------------------------------------------------------------------------

    def start(self) -> None:
        for stream in self.streams.values():
            stream.start()
        for controls in self.controls.values():
            controls.start()
        self.scheduler.start()

    def stop(self) -> None:
        self.scheduler.stop()
        for controls in self.controls.values():
            controls.stop()
        for stream in self.streams.values():
            stream.stop()
        self.manager.shutdown()

    # --- consulta ------------------------------------------------------------------------------

    def default_board(self, user: str | None) -> str:
        """La placa del turno del usuario o, si no tiene, la primera."""
        mine = self.scheduler.board_of(user) if user else None
        return mine or self.lab.config.boards[0].id

    def board_status(self) -> list[dict]:
        names = {b.id: b.model_name for b in self.lab.config.boards}
        return [{**b, "name": names[b["id"]]} for b in self.scheduler.boards()]

    # --- gestión de turnos ---------------------------------------------------------------------

    def _recover(self, board_id: str) -> None:
        """La UART volvió tras una caída (USB o alimentación): la FPGA ha perdido su diseño, pero
        el alumno sigue con su turno. Se le vuelve a cargar su último diseño y se le avisa."""
        controls = self.controls[board_id]
        if self.scheduler.owner(board_id) is None:
            return
        controls.set_notice("La placa se ha reiniciado. Recargando tu diseño…")
        try:
            ok = self.manager.reprogram(board_id)
        except DRLError as exc:
            log.error("No se pudo recargar el diseño en %s: %s", board_id, exc)
            ok = False
        if self.scheduler.owner(board_id) is None:  # el turno acabó mientras tanto
            return
        controls.set_notice(
            "La placa se desconectó y se ha vuelto a cargar tu diseño."
            if ok
            else "La placa se desconectó y no se pudo recargar tu diseño: vuelve a enviarlo."
        )

    def _on_programmed(self, job) -> None:
        self.controls[job.board_id].on_programmed(job)

    def _turn_started(self, board_id: str, user: str) -> None:
        log.info("Turno empezado en la placa %s", board_id)
        self.controls[board_id].reset(enabled=False)

    def _turn_ended(self, board_id: str, user: str) -> None:
        log.info("Turno terminado en la placa %s", board_id)
        self.manager.cancel_board(board_id)
        with self.manager.board_lock(board_id):
            self.controls[board_id].reset(enabled=False)
            model = self.lab.config.board(board_id).model
            idle = idle_bitstream_path(self.lab.config, model)
            if not idle.exists():
                log.warning(
                    "No hay diseño de reposo (%s): la placa %s conserva el último diseño. "
                    "Créalo con `drl build-idle`.",
                    idle,
                    board_id,
                )
                return
            try:
                _, result = self.lab.program(idle, board_id)
            except DRLError as exc:
                log.error("No se pudo cargar el diseño de reposo en %s: %s", board_id, exc)
                return
            if not result.ok:
                log.error("Fallo al cargar el diseño de reposo en %s: %s", board_id, result.error)
