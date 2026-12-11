"""Aplicación web (FastAPI) del laboratorio, con turnos (etapa 4).

Cada navegador es un alumno anónimo identificado por una cookie de sesión (hasta que la etapa 5 lo
sustituya por la identidad del aula virtual). Quien tiene el turno de una placa sube diseños y mueve
sus controles; los demás ven el vídeo y esperan su turno. Reglas en `docs/etapa-4-diseno.md`.

Endpoints:
    GET    /                 página con turnos, subida, controles y vídeo
    GET    /api/config       modelos y placas, relojes disponibles y límites
    GET    /api/boards       estado de cada placa (libre, ocupada, reiniciando) y esperas
    GET    /api/turn         mi turno: none | waiting (posición) | active (tiempo restante). Es el
                             «latido» que mantiene vivo mi sitio: la página lo consulta cada 2 s
    POST   /api/turn         pide turno: {"model": "nexys4"}
    POST   /api/turn/extend  prórroga única: solo en los últimos 3 min del turno y si nadie espera
    DELETE /api/turn         termina el turno o sale de la cola
    POST   /api/jobs         (con turno) sube un VHDL de Digital (.vhd/.vhdl) o un .bit
    GET    /api/jobs/{id}    estado del trabajo (solo de su dueño)
    GET    /api/controls     estado de los controles de una placa (?board=, por defecto la mía)
    POST   /api/controls     (con turno) {"switch": [i, bool]}, {"button": [i, bool]},
                             {"clock": modo} o {"pulse": true}
    WS     /ws/controls      lo mismo en directo; quien no tiene el turno solo mira
    GET    /api/snapshot     foto JPEG de una placa (?board=)
    GET    /video            vídeo MJPEG en directo de una placa (?board=)

Sin autenticación real todavía (etapa 5): escucha por defecto solo en 127.0.0.1 y debe ir detrás de
un proxy que limite el acceso.
"""

from __future__ import annotations

import asyncio
import re
import secrets
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

from fastapi import (
    Body,
    FastAPI,
    Form,
    HTTPException,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.requests import HTTPConnection

from digitalremotelab.config import ConfigError
from digitalremotelab.controls import Controls, ControlsError
from digitalremotelab.errors import DRLError
from digitalremotelab.jobs import JobBusy, JobNotFound, JobQueueFull
from digitalremotelab.portcheck import MAX_VHDL_BYTES, VhdlError
from digitalremotelab.scheduler import NoTurn, QueueFull, TurnConflict
from digitalremotelab.service import LabService
from digitalremotelab.stream import CameraStream
from digitalremotelab.wrapper import CLOCK_MODES, DEFAULT_CLOCK_MODE

STATIC = Path(__file__).parent / "static"
BOUNDARY = "drlframe"
VHDL_SUFFIXES = (".vhd", ".vhdl")
SESSION_COOKIE = "drl_session"
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")

Identify = Callable[[HTTPConnection], str | None]


def cookie_identity(conn: HTTPConnection) -> str | None:
    """Identidad anónima de la etapa 4: el valor de la cookie de sesión, si es válido."""
    token = conn.cookies.get(SESSION_COOKIE)
    return token if token and _TOKEN_RE.match(token) else None


async def mjpeg_parts(
    stream: CameraStream, fps: float = 5.0, max_frames: int | None = None
) -> AsyncIterator[bytes]:
    """Genera las partes de un `multipart/x-mixed-replace` con cada fotograma nuevo."""
    last = -1
    sent = 0
    while max_frames is None or sent < max_frames:
        seq, frame = stream.latest()
        if frame is not None and seq != last:
            last = seq
            sent += 1
            head = (
                f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\nContent-Length: {len(frame)}\r\n\r\n"
            )
            yield head.encode() + frame + b"\r\n"
        else:
            await asyncio.sleep(1.0 / (2 * fps))


def apply_command(controls: Controls, message: object) -> None:
    """Aplica una orden de control recibida de la web. Lanza `ControlsError` si no es válida."""
    if not isinstance(message, dict) or len(message) != 1:
        raise ControlsError("Orden de control inválida.")
    ((key, value),) = message.items()
    if key in ("switch", "button"):
        if not (isinstance(value, list) and len(value) == 2 and isinstance(value[1], bool)):
            raise ControlsError(f"«{key}» necesita [índice, true|false].")
        (controls.set_switch if key == "switch" else controls.set_button)(value[0], value[1])
    elif key == "clock":
        if not isinstance(value, str):
            raise ControlsError("«clock» necesita el nombre de un modo de reloj.")
        controls.set_clock(value)
    elif key == "pulse":
        controls.pulse()
    else:
        raise ControlsError(f"Orden de control desconocida: «{key}».")


def create_app(service: LabService, identify: Identify = cookie_identity) -> FastAPI:
    lab = service.lab
    scheduler = service.scheduler
    manager = service.manager

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        service.start()
        try:
            yield
        finally:
            service.stop()

    app = FastAPI(title="DigitalRemoteLab", lifespan=lifespan)
    max_upload = max(lab.config.max_bitstream_bytes, MAX_VHDL_BYTES)

    @app.middleware("http")
    async def session(request: Request, call_next):
        user = identify(request)
        new = user is None
        if new:
            user = secrets.token_urlsafe(24)
        request.state.user = user
        response = await call_next(request)
        if new:
            response.set_cookie(
                SESSION_COOKIE,
                user,
                httponly=True,
                samesite="lax",
                secure=request.url.scheme == "https",
                max_age=60 * 60 * 24 * 30,
            )
        return response

    @app.exception_handler(DRLError)
    async def drl_error(_, exc: DRLError) -> JSONResponse:
        if isinstance(exc, JobNotFound):
            status = 404
        elif isinstance(exc, NoTurn):
            status = 403
        elif isinstance(exc, TurnConflict | JobBusy):
            status = 409
        elif isinstance(exc, JobQueueFull | QueueFull):
            status = 503
        else:
            status = 422
        errors = exc.problems if isinstance(exc, VhdlError) else [str(exc)]
        return JSONResponse({"errors": errors}, status_code=status)

    def board_arg(board: str | None, user: str | None) -> str:
        """La placa pedida (404 si no existe) o la del turno del usuario o la primera."""
        if board is None:
            return service.default_board(user)
        try:
            return lab.config.board(board).id
        except ConfigError:
            raise HTTPException(404, f"No existe la placa «{board}».") from None

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/api/config")
    def config() -> dict:
        models: dict[str, str] = {}
        for b in lab.config.boards:
            models.setdefault(b.model, b.model_name)
        return {
            "boards": [
                {"id": b.id, "model": b.model, "name": b.model_name} for b in lab.config.boards
            ],
            "models": [{"id": m, "name": n} for m, n in models.items()],
            "clocks": list(CLOCK_MODES),
            "default_clock": DEFAULT_CLOCK_MODE,
            "max_upload_bytes": max_upload,
            "turn_s": scheduler.turn_s,
        }

    @app.get("/api/boards")
    def boards() -> list[dict]:
        return service.board_status()

    @app.get("/api/turn")
    def turn_status(request: Request) -> dict:
        return scheduler.status(request.state.user)

    @app.post("/api/turn")
    def turn_join(request: Request, body: Annotated[Any, Body()]) -> dict:
        model = body.get("model") if isinstance(body, dict) else None
        if not isinstance(model, str):
            raise HTTPException(422, 'Indica el modelo de placa: {"model": "nexys4"}.')
        return scheduler.join(request.state.user, model)

    @app.post("/api/turn/extend")
    def turn_extend(request: Request) -> dict:
        return scheduler.extend(request.state.user)

    @app.delete("/api/turn")
    def turn_leave(request: Request) -> dict:
        return scheduler.leave(request.state.user)

    @app.post("/api/jobs", status_code=202)
    async def submit(
        request: Request, file: UploadFile, clock: str = Form(DEFAULT_CLOCK_MODE)
    ) -> dict:
        user = request.state.user
        board = scheduler.require_board(user)  # siempre la placa del turno
        name = (file.filename or "").lower()
        is_vhdl = name.endswith(VHDL_SUFFIXES)
        if not is_vhdl and not name.endswith(".bit"):
            raise HTTPException(415, "Sube un fichero .vhd/.vhdl (de Digital) o un .bit.")
        data = await file.read(max_upload + 1)
        if len(data) > max_upload:
            raise HTTPException(413, f"El fichero supera el máximo de {max_upload} bytes.")
        if is_vhdl:
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                raise HTTPException(422, "El VHDL debe ser texto UTF-8.") from None
            job = await asyncio.to_thread(manager.submit_vhdl, text, board, clock, user)
        else:
            job = await asyncio.to_thread(manager.submit_bitstream, data, board, user)
        return manager.get(job.id, user)

    @app.get("/api/jobs/{job_id}")
    def job_status(request: Request, job_id: str) -> dict:
        return manager.get(job_id, request.state.user)

    def controls_of(board: str) -> Controls:
        return service.controls[board]

    @app.get("/api/controls")
    def controls_state(request: Request, board: str | None = None) -> dict:
        user = request.state.user
        board_id = board_arg(board, user)
        return {**controls_of(board_id).snapshot(), "board": board_id,
                "mine": scheduler.owner(board_id) == user}  # fmt: skip

    @app.post("/api/controls")
    def controls_command(request: Request, command: Annotated[Any, Body()]) -> dict:
        user = request.state.user
        board_id = scheduler.require_board(user)
        apply_command(controls_of(board_id), command)
        return {**controls_of(board_id).snapshot(), "board": board_id, "mine": True}

    @app.websocket("/ws/controls")
    async def controls_socket(ws: WebSocket) -> None:
        await ws.accept()
        user = identify(ws)
        try:
            board_id = board_arg(ws.query_params.get("board"), user)
        except HTTPException:
            await ws.send_json({"error": "No existe esa placa."})
            await ws.close()
            return
        controls = controls_of(board_id)
        sent = (-1, None)
        try:
            while True:
                mine = user is not None and scheduler.owner(board_id) == user
                key = (controls.version, mine)
                if key != sent:
                    sent = key
                    await ws.send_json({**controls.snapshot(), "board": board_id, "mine": mine})
                try:
                    message = await asyncio.wait_for(ws.receive_json(), timeout=0.25)
                except asyncio.TimeoutError:
                    continue
                except (ValueError, KeyError):  # JSON inválido o mensaje que no es texto
                    await ws.send_json({"error": "Orden de control inválida."})
                    continue
                try:
                    if user is None or scheduler.board_of(user) != board_id:
                        raise ControlsError("No tienes el turno de esta placa.")
                    apply_command(controls, message)
                except ControlsError as exc:
                    await ws.send_json({"error": str(exc)})
        except (WebSocketDisconnect, RuntimeError):
            return

    @app.get("/api/snapshot")
    def snapshot(request: Request, board: str | None = None) -> Response:
        stream = service.streams[board_arg(board, request.state.user)]
        _, frame = stream.latest()
        if frame is None:
            raise HTTPException(503, stream.error or "La cámara aún no ha entregado imagen.")
        return Response(frame, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @app.get("/video")
    def video(request: Request, board: str | None = None) -> StreamingResponse:
        stream: CameraStream = service.streams[board_arg(board, request.state.user)]
        return StreamingResponse(
            mjpeg_parts(stream),
            media_type=f"multipart/x-mixed-replace; boundary={BOUNDARY}",
            headers={"Cache-Control": "no-store"},
        )

    return app
