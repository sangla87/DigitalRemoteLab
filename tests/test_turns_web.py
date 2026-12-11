"""Turnos por la web: sesiones por cookie, exclusividad, trabajos y controles de cada placa."""

import time

import pytest
from test_web import STUDENT, build_service, take_turn, upload, wait_job

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("multipart")

from fastapi.testclient import TestClient  # noqa: E402

from digitalremotelab.web.app import SESSION_COOKIE, create_app  # noqa: E402


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def lab_app(tmp_path):
    """Dos placas Nexys 4 y una DDR, reloj manual y dos alumnos (dos jarras de cookies)."""
    clock = Clock()
    service = build_service(
        tmp_path,
        boards=(("a", "nexys4"), ("b", "nexys4"), ("c", "nexys4ddr")),
        clock=clock,
        runner=lambda fn: fn(),
    )
    app = create_app(service)
    with TestClient(app) as ana:
        beto = TestClient(app)
        ana.service, ana.clock, ana.beto = service, clock, beto
        yield ana


def test_each_browser_gets_its_own_session_cookie(lab_app):
    ana, beto = lab_app, lab_app.beto
    assert ana.get("/api/turn").json() == {"state": "none"}
    beto.get("/api/turn")
    assert SESSION_COOKIE in ana.cookies and SESSION_COOKIE in beto.cookies
    assert ana.cookies[SESSION_COOKIE] != beto.cookies[SESSION_COOKIE]
    first = ana.cookies[SESSION_COOKIE]
    ana.get("/api/turn")
    assert ana.cookies[SESSION_COOKIE] == first  # no se renueva


def test_forged_session_cookie_is_replaced(lab_app):
    other = TestClient(lab_app.app)
    other.cookies.set(SESSION_COOKIE, "corta", domain="testserver.local")
    other.get("/api/turn")
    assert other.cookies[SESSION_COOKIE] != "corta"
    assert len(other.cookies[SESSION_COOKIE]) >= 16


def test_two_students_get_different_boards_and_the_third_waits(lab_app):
    ana, beto = lab_app, lab_app.beto
    carla = TestClient(ana.app)
    assert take_turn(ana)["board"] == "a"
    assert take_turn(beto)["board"] == "b"
    res = carla.post("/api/turn", json={"model": "nexys4"})
    assert res.json() == {"state": "waiting", "model": "nexys4", "position": 1, "waiting": 1}
    boards = {b["id"]: b["state"] for b in ana.get("/api/boards").json()}
    assert boards == {"a": "busy", "b": "busy", "c": "free"}
    ana.delete("/api/turn")
    assert carla.get("/api/turn").json()["board"] == "a"


def test_join_validations(lab_app):
    ana = lab_app
    assert ana.post("/api/turn", json={}).status_code == 422
    assert ana.post("/api/turn", json={"model": "zybo"}).status_code == 422
    take_turn(ana)
    res = ana.post("/api/turn", json={"model": "nexys4ddr"})
    assert res.status_code == 409


def test_upload_requires_a_turn_and_goes_to_my_board(lab_app):
    ana, beto = lab_app, lab_app.beto
    res = upload(ana, "c.vhd", STUDENT)
    assert res.status_code == 403
    take_turn(beto)  # beto -> placa a
    take_turn(ana)  # ana -> placa b
    job = ana.post(
        "/api/jobs", files={"file": ("c.vhd", STUDENT)}, data={"board": "a", "clock": "1khz"}
    ).json()
    assert job["board"] == "b"  # el campo board se ignora
    assert wait_job(ana, job["id"])["state"] == "done"
    assert [b for b, _ in ana.service.programmer.programmed] == ["b"]


def test_jobs_are_private_to_their_owner(lab_app):
    ana, beto = lab_app, lab_app.beto
    take_turn(ana)
    job = upload(ana, "c.vhd", STUDENT).json()
    assert beto.get(f"/api/jobs/{job['id']}").status_code == 404
    assert ana.get(f"/api/jobs/{job['id']}").status_code == 200


def test_only_the_owner_moves_the_controls_but_everyone_can_look(lab_app):
    ana, beto = lab_app, lab_app.beto
    take_turn(ana)
    wait_job(ana, upload(ana, "c.vhd", STUDENT).json()["id"])
    assert ana.post("/api/controls", json={"switch": [1, True]}).status_code == 200
    assert beto.post("/api/controls", json={"switch": [2, True]}).status_code == 403
    seen = beto.get("/api/controls?board=a").json()
    assert seen["switches"][1] is True and seen["mine"] is False and seen["board"] == "a"
    assert ana.get("/api/controls").json()["mine"] is True
    with beto.websocket_connect("/ws/controls?board=a") as ws:
        assert ws.receive_json()["mine"] is False
        ws.send_json({"switch": [3, True]})
        assert "turno" in ws.receive_json()["error"]
    assert beto.get("/api/controls?board=nada").status_code == 404


def test_websocket_follows_the_board_of_my_turn(lab_app):
    ana, beto = lab_app, lab_app.beto
    take_turn(beto)
    take_turn(ana)  # placa b
    wait_job(ana, upload(ana, "c.vhd", STUDENT).json()["id"])
    with ana.websocket_connect("/ws/controls") as ws:
        state = ws.receive_json()
        assert state["board"] == "b" and state["mine"] is True and state["enabled"] is True
        ws.send_json({"switch": [5, True]})
        assert ws.receive_json()["switches"][5] is True
    # cada placa tiene sus controles
    assert ana.service.controls["a"].snapshot()["switches"][5] is False


def test_turn_end_resets_the_board_and_disables_controls(lab_app):
    ana = lab_app
    take_turn(ana)
    wait_job(ana, upload(ana, "c.vhd", STUDENT).json()["id"])
    assert ana.get("/api/controls").json()["enabled"] is True
    ana.delete("/api/turn")
    state = ana.get("/api/controls?board=a").json()
    assert state["enabled"] is False and state["mine"] is False
    assert ana.post("/api/controls", json={"switch": [0, True]}).status_code == 403


def test_a_new_turn_starts_with_clean_controls(lab_app):
    ana, beto = lab_app, lab_app.beto
    take_turn(ana)
    wait_job(ana, upload(ana, "c.vhd", STUDENT).json()["id"])
    ana.post("/api/controls", json={"switch": [7, True]})
    ana.delete("/api/turn")
    take_turn(beto)  # placa a otra vez
    state = beto.get("/api/controls").json()
    assert state["switches"][7] is False and state["enabled"] is False


def test_turn_expiry_through_the_scheduler_thread_of_the_clock(lab_app):
    ana = lab_app
    take_turn(ana)
    ana.clock.now += 700
    ana.service.scheduler.tick()
    assert ana.get("/api/turn").json() == {"state": "none"}
    assert upload(ana, "c.vhd", STUDENT).status_code == 403


def test_extension_endpoint(lab_app):
    ana, beto = lab_app, lab_app.beto
    take_turn(ana)
    assert ana.post("/api/turn/extend").status_code == 409  # todavía no está en la ventana
    for _ in range(14):  # 420 s con latidos: quedan 180 s
        ana.clock.now += 30
        ana.get("/api/turn")
        ana.service.scheduler.tick()
    assert ana.get("/api/turn").json()["can_extend"] is True
    assert ana.post("/api/turn/extend").json()["remaining_s"] == 480
    assert ana.post("/api/turn/extend").status_code == 409
    assert beto.post("/api/turn/extend").status_code == 403


def test_one_job_at_a_time_per_student(lab_app):
    ana = lab_app
    take_turn(ana)
    first = upload(ana, "c.vhd", STUDENT)
    assert first.status_code == 202
    second = upload(ana, "c.vhd", STUDENT)
    # o bien el primero sigue en curso (409) o ya terminó (202): nunca dos a la vez
    if second.status_code == 409:
        assert "en curso" in " ".join(second.json()["errors"])
    wait_job(ana, first.json()["id"])


def test_video_and_snapshot_of_a_chosen_board(lab_app):
    ana = lab_app
    assert ana.get("/api/snapshot?board=nada").status_code == 404
    end = time.monotonic() + 5
    while time.monotonic() < end:
        res = ana.get("/api/snapshot?board=c")
        if res.status_code == 200:
            break
        time.sleep(0.02)
    assert res.status_code == 200


def test_turn_end_loads_the_idle_design_when_it_exists(tmp_path, make_bit):
    from digitalremotelab.service import idle_bitstream_path

    service = build_service(tmp_path, runner=lambda fn: fn())
    idle = idle_bitstream_path(service.lab.config, "nexys4")
    idle.parent.mkdir(parents=True)
    idle.write_bytes(make_bit(part="7a100tcsg324").read_bytes())
    with TestClient(create_app(service)) as ana:
        take_turn(ana)
        ana.delete("/api/turn")
    assert service.programmer.programmed == [("n1", idle)]


def test_turn_end_without_idle_design_still_releases_the_board(tmp_path):
    service = build_service(tmp_path, runner=lambda fn: fn())
    with TestClient(create_app(service)) as ana:
        take_turn(ana)
        ana.delete("/api/turn")
        assert ana.get("/api/boards").json()[0]["state"] == "free"
    assert service.programmer.programmed == []


def test_build_idle_command_stores_one_bitstream_per_model(tmp_path, monkeypatch):
    from digitalremotelab.cli import main

    monkeypatch.chdir(tmp_path)
    (tmp_path / "lab.toml").write_text(
        '[[boards]]\nid = "a"\nmodel = "nexys4"\n[[boards]]\nid = "b"\nmodel = "nexys4"\n'
        '[[boards]]\nid = "c"\nmodel = "nexys4ddr"\n'
    )
    assert main(["--fake", "-c", "lab.toml", "build-idle"]) == 0
    assert (tmp_path / "work" / "idle" / "nexys4ddr.bit").exists()
    assert (tmp_path / "work" / "idle" / "nexys4.bit").exists()


def _lost_board_power(service, board="a"):
    """Simula desconectar y volver a conectar el USB: la UART cae y vuelve."""
    transport = service.transports[board]
    controls = service.controls[board]
    transport.fail = True
    end = time.monotonic() + 5
    while controls.snapshot()["connected"] and time.monotonic() < end:
        time.sleep(0.01)
    assert not controls.snapshot()["connected"]
    transport.fail = False


def _wait(predicate, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_the_student_design_is_reloaded_when_the_board_loses_power(lab_app):
    ana = lab_app
    take_turn(ana)
    wait_job(ana, upload(ana, "c.vhd", STUDENT).json()["id"])
    service = ana.service
    programmed = len(service.programmer.programmed)
    _lost_board_power(service)
    assert _wait(lambda: len(service.programmer.programmed) == programmed + 1)
    assert service.programmer.programmed[-1] == service.programmer.programmed[0]  # el mismo .bit
    assert _wait(lambda: "vuelto a cargar" in ana.get("/api/controls").json()["notice"])


def test_a_board_without_owner_is_not_reprogrammed_after_a_drop(lab_app):
    ana = lab_app
    take_turn(ana)
    wait_job(ana, upload(ana, "c.vhd", STUDENT).json()["id"])
    service = ana.service
    ana.delete("/api/turn")
    programmed = len(service.programmer.programmed)
    service.controls["a"].reset("1khz", enabled=True)  # fuerza enviar sin dueño
    _lost_board_power(service)
    time.sleep(0.3)
    assert len(service.programmer.programmed) == programmed
    assert service.manager.reprogram("a") is False  # el turno acabó: ya no hay diseño suyo
