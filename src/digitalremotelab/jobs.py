"""Cola de trabajos del laboratorio: compilar y/o cargar un diseño, de uno en uno.

Cada placa tiene su propio hilo trabajador: los envíos a una placa se atienden por orden y las
placas trabajan en paralelo (con un máximo de compilaciones simultáneas, porque Vivado pesa). La
validación (VHDL o cabecera del .bit) se hace al enviar, para que el alumno vea el error al momento
y no ocupe un sitio de la cola con un diseño inválido.

Etapa 4: cada trabajo puede tener un dueño (la sesión del alumno). Al terminar su turno se cancelan
sus trabajos (`cancel_board`): lo pendiente no llega a ejecutarse y lo que ya compilaba se descarta.
Una cerradura por placa impide que se programe un diseño mientras se reinicia la placa, así que
nunca se carga el diseño de un alumno en la placa de otro.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from digitalremotelab.compiler import new_job_id
from digitalremotelab.errors import DRLError
from digitalremotelab.lab import Lab
from digitalremotelab.portcheck import check_vhdl
from digitalremotelab.wrapper import DEFAULT_CLOCK_MODE, generate_wrapper

log = logging.getLogger(__name__)

MAX_QUEUE = 5
MAX_HISTORY = 50


class JobQueueFull(DRLError):
    """Hay demasiados trabajos en cola."""


class JobNotFound(DRLError):
    """No existe ese trabajo."""


class JobBusy(DRLError):
    """El usuario ya tiene un trabajo en curso."""


class JobState(str, Enum):
    QUEUED = "queued"
    COMPILING = "compiling"
    PROGRAMMING = "programming"
    DONE = "done"
    ERROR = "error"


_ACTIVE_STATES = frozenset({JobState.QUEUED, JobState.COMPILING, JobState.PROGRAMMING})


@dataclass
class Job:
    id: str
    kind: str  # "vhdl" | "bit"
    board_id: str
    clock_mode: str | None
    state: JobState = JobState.QUEUED
    errors: list[str] = field(default_factory=list)
    design_name: str | None = None
    created: float = field(default_factory=time.time)
    started: float | None = None
    finished: float | None = None
    compile_s: float | None = None
    program_s: float | None = None
    owner: str | None = None  # sesión del alumno (None: sin turnos, como en las etapas 2 y 3)
    cancelled: bool = False
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)

    def to_dict(self, queue_position: int | None = None) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "board": self.board_id,
            "clock": self.clock_mode,
            "state": self.state.value,
            "queue_position": queue_position,
            "errors": list(self.errors),
            "design": self.design_name,
            "compile_s": self.compile_s,
            "program_s": self.program_s,
        }

    @property
    def finished_ok(self) -> bool:
        return self.state is JobState.DONE


class JobManager:
    def __init__(
        self,
        lab: Lab,
        max_queue: int = MAX_QUEUE,
        max_history: int = MAX_HISTORY,
        on_programmed: Callable[[Job], None] | None = None,
        compile_slots: int = 2,
    ) -> None:
        self._lab = lab
        self._compile_slots = threading.BoundedSemaphore(compile_slots)
        self._executors: dict[str, ThreadPoolExecutor] = {}
        self._board_locks: dict[str, threading.Lock] = {}
        self._last_bit: dict[str, Path] = {}  # último diseño cargado con éxito en cada placa
        self._max_queue = max_queue
        self._max_history = max_history
        self._on_programmed = on_programmed
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._pending: list[str] = []
        self._lock = threading.Lock()

    # --- envío ---------------------------------------------------------------------------------

    def submit_vhdl(
        self,
        vhdl: str,
        board_id: str | None = None,
        clock_mode: str = DEFAULT_CLOCK_MODE,
        owner: str | None = None,
    ) -> Job:
        board = self._lab.config.board(board_id)
        self._check_not_busy(owner)
        # Mismas comprobaciones que hará el compilador: errores inmediatos y en español.
        generate_wrapper(check_vhdl(vhdl), board.model, clock_mode)
        job = Job(new_job_id(), "vhdl", board.id, clock_mode, owner=owner)
        return self._enqueue(job, lambda: self._run_vhdl(job, vhdl))

    def submit_bitstream(
        self, data: bytes, board_id: str | None = None, owner: str | None = None
    ) -> Job:
        board = self._lab.config.board(board_id)
        self._check_not_busy(owner)
        job = Job(new_job_id(), "bit", board.id, None, owner=owner)
        folder = Path(self._lab.config.work_dir) / job.id
        # Se valida antes de encolar: un .bit de otra FPGA no llega nunca a la placa.
        folder.mkdir(parents=True, exist_ok=False)
        path = folder / "upload.bit"
        path.write_bytes(data)
        try:
            info = self._lab.validate(path, board.id)
        except DRLError:
            path.unlink(missing_ok=True)
            folder.rmdir()
            raise
        job.design_name = info.design_name
        return self._enqueue(job, lambda: self._run_bitstream(job, path))

    def _check_not_busy(self, owner: str | None) -> None:
        if owner is None:
            return
        with self._lock:
            if any(
                j.owner == owner and j.state in _ACTIVE_STATES and not j.cancelled
                for j in self._jobs.values()
            ):
                raise JobBusy("Ya tienes un diseño en curso. Espera a que termine.")

    def _executor_for(self, board_id: str) -> ThreadPoolExecutor:
        with self._lock:
            if board_id not in self._executors:
                self._executors[board_id] = ThreadPoolExecutor(
                    max_workers=1, thread_name_prefix=f"drl-job-{board_id}"
                )
            return self._executors[board_id]

    def board_lock(self, board_id: str) -> threading.Lock:
        """Cerradura de la placa: se toma al programarla y al reiniciarla al acabar el turno."""
        with self._lock:
            return self._board_locks.setdefault(board_id, threading.Lock())

    def reprogram(self, board_id: str) -> bool:
        """Vuelve a cargar el último diseño de la placa (p. ej. tras perder la alimentación)."""
        with self.board_lock(board_id):
            with self._lock:
                path = self._last_bit.get(board_id)
            if path is None or not path.exists():
                return False
            _, result = self._lab.program(path, board_id)
            return result.ok

    def cancel_board(self, board_id: str, reason: str = "El turno ha terminado.") -> None:
        """Cancela los trabajos de la placa: los pendientes no se ejecutan; los que compilan, se
        descartan al terminar."""
        with self._lock:
            self._last_bit.pop(board_id, None)  # lo que haya en la placa ya no es de nadie
            for job in self._jobs.values():
                if job.board_id == board_id and job.state in _ACTIVE_STATES:
                    job.cancelled = True
                    job.cancel_event.set()  # si compila, se mata Vivado
                    if job.state is JobState.QUEUED:
                        job.state = JobState.ERROR
                        job.errors = [reason]
                        if job.id in self._pending:
                            self._pending.remove(job.id)

    def _enqueue(self, job: Job, work: Callable[[], None]) -> Job:
        with self._lock:
            if len(self._pending) >= self._max_queue:
                raise JobQueueFull(f"Hay {len(self._pending)} trabajos en cola. Inténtalo luego.")
            self._jobs[job.id] = job
            self._pending.append(job.id)
            while len(self._jobs) > self._max_history:
                oldest = next(iter(self._jobs))
                if oldest in self._pending:
                    break
                del self._jobs[oldest]
        self._executor_for(job.board_id).submit(self._guard, job, work)
        return job

    # --- consulta ------------------------------------------------------------------------------

    def get(self, job_id: str, owner: str | None = None) -> dict:
        """Estado de un trabajo. Con `owner`, solo lo ve su dueño (para los demás, no existe)."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or (owner is not None and job.owner != owner):
                raise JobNotFound(f"No existe el trabajo '{job_id}'.")
            position = self._pending.index(job_id) if job_id in self._pending else None
            return job.to_dict(position)

    def queue_length(self) -> int:
        with self._lock:
            return len(self._pending)

    def shutdown(self) -> None:
        with self._lock:
            executors = list(self._executors.values())
        for executor in executors:
            executor.shutdown(wait=False, cancel_futures=True)

    # --- trabajo -------------------------------------------------------------------------------

    def _set(self, job: Job, **changes) -> None:
        with self._lock:
            for key, value in changes.items():
                setattr(job, key, value)

    def _guard(self, job: Job, work: Callable[[], None]) -> None:
        with self._lock:
            if job.id in self._pending:
                self._pending.remove(job.id)
        if job.cancelled:  # el turno terminó antes de empezar
            self._set(job, state=JobState.ERROR, errors=job.errors or ["El turno ha terminado."])
            return
        self._set(job, started=time.time())
        try:
            work()
        except DRLError as exc:
            self._set(job, state=JobState.ERROR, errors=[str(exc)])
        except Exception:  # un fallo nuestro: se registra y no se enseña la traza al alumno
            log.exception("Error interno en el trabajo %s", job.id)
            self._set(job, state=JobState.ERROR, errors=["Error interno del laboratorio."])
        finally:
            self._set(job, finished=time.time())

    def _run_vhdl(self, job: Job, vhdl: str) -> None:
        self._set(job, state=JobState.COMPILING)
        with self._compile_slots:
            result = self._lab.compile(
                vhdl,
                job.board_id,
                job.clock_mode or DEFAULT_CLOCK_MODE,
                job_id=job.id,
                cancel=job.cancel_event,
            )
        self._set(job, compile_s=result.duration_s)
        if not result.ok or result.bitstream is None:
            self._set(job, state=JobState.ERROR, errors=list(result.errors))
            return
        self._program(job, result.bitstream)

    def _run_bitstream(self, job: Job, path: Path) -> None:
        self._program(job, path)

    def _program(self, job: Job, bitstream: Path) -> None:
        with self.board_lock(job.board_id):
            if job.cancelled:  # el turno terminó mientras compilaba: no se toca la placa
                self._set(job, state=JobState.ERROR, errors=["El turno ha terminado."])
                return
            self._set(job, state=JobState.PROGRAMMING)
            info, result = self._lab.program(bitstream, job.board_id)
            self._set(job, design_name=info.design_name, program_s=result.duration_s)
            if not result.ok:
                self._set(job, state=JobState.ERROR, errors=[result.error or "Fallo al programar."])
                return
            self._set(job, state=JobState.DONE)
            with self._lock:
                self._last_bit[job.board_id] = bitstream
            if self._on_programmed:
                self._on_programmed(job)
