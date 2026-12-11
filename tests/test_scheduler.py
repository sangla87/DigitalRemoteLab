import threading

import pytest

from digitalremotelab.scheduler import (
    NoTurn,
    QueueFull,
    Scheduler,
    SchedulerError,
    TurnConflict,
)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def make(boards=(("a", "nexys4"),), **kwargs):
    clock = Clock()
    log = {"start": [], "end": []}
    scheduler = Scheduler(
        boards,
        turn_s=600,
        extend_s=300,
        idle_timeout_s=120,
        queue_timeout_s=30,
        max_waiting=3,
        clock=clock,
        on_start=lambda b, u: log["start"].append((b, u)),
        on_end=lambda b, u: log["end"].append((b, u)),
        runner=lambda fn: fn(),
        **kwargs,
    )
    return scheduler, clock, log


def test_first_user_gets_the_free_board_at_once():
    s, _, log = make()
    status = s.join("ana", "nexys4")
    assert status["state"] == "active" and status["board"] == "a"
    assert status["remaining_s"] == 600 and status["can_extend"] is False  # aún no hay ventana
    assert log["start"] == [("a", "ana")]
    assert s.require_board("ana") == "a"


def test_second_user_waits_and_gets_the_board_when_the_first_leaves():
    s, _, log = make()
    s.join("ana", "nexys4")
    assert s.join("beto", "nexys4") == {
        "state": "waiting", "model": "nexys4", "position": 1, "waiting": 1,
    }  # fmt: skip
    assert s.join("carla", "nexys4")["position"] == 2
    s.leave("ana")
    assert log["end"] == [("a", "ana")]  # la placa se reinicia antes de entregarse
    assert s.status("beto")["state"] == "active"
    assert s.status("carla")["position"] == 1
    assert s.status("ana") == {"state": "none"}


def test_board_is_not_handed_over_until_the_reset_finishes():
    pending = []
    s = Scheduler(
        [("a", "nexys4")],
        clock=Clock(),
        on_end=lambda b, u: None,
        runner=pending.append,
    )
    s.join("ana", "nexys4")
    s.join("beto", "nexys4")
    s.leave("ana")
    assert s.status("beto")["state"] == "waiting"
    assert s.boards()[0]["state"] == "resetting"
    pending.pop()()  # termina el reinicio
    assert s.status("beto")["state"] == "active"


def test_join_is_idempotent_and_cannot_hold_two_models():
    s, _, _ = make((("a", "nexys4"), ("b", "nexys4ddr")))
    first = s.join("ana", "nexys4")
    assert s.join("ana", "nexys4") == first
    with pytest.raises(TurnConflict):
        s.join("ana", "nexys4ddr")


def test_unknown_model_and_full_queue():
    s, _, _ = make()
    with pytest.raises(SchedulerError, match="modelo"):
        s.join("ana", "zybo")
    s.join("u0", "nexys4")
    for i in range(1, 4):
        s.join(f"u{i}", "nexys4")
    with pytest.raises(QueueFull):
        s.join("u4", "nexys4")


def test_turn_expires_after_ten_minutes():
    s, clock, log = make()
    s.join("ana", "nexys4")
    for _ in range(9):  # latidos cada 60 s: 540 s
        clock.advance(60)
        s.status("ana")
        s.tick()
    clock.advance(59)
    s.tick()
    assert s.status("ana")["state"] == "active"
    clock.advance(2)
    s.tick()
    assert s.status("ana")["state"] == "none"
    assert log["end"] == [("a", "ana")]
    with pytest.raises(NoTurn):
        s.require_board("ana")


def test_an_expired_turn_does_not_count_even_before_the_tick():
    s, clock, _ = make()
    s.join("ana", "nexys4")
    clock.advance(601)
    assert s.board_of("ana") is None


def test_idle_user_loses_the_turn_but_heartbeats_keep_it():
    s, clock, _ = make()
    s.join("ana", "nexys4")
    for _ in range(8):  # 8 x 60 s con latidos: sigue activo
        clock.advance(60)
        s.status("ana")
        s.tick()
    assert s.status("ana")["state"] == "active"
    s2, clock2, _ = make()
    s2.join("ana", "nexys4")
    clock2.advance(121)
    s2.tick()
    assert s2.status("ana")["state"] == "none"


def test_actions_also_count_as_heartbeat():
    s, clock, _ = make()
    s.join("ana", "nexys4")
    clock.advance(100)
    s.require_board("ana")
    clock.advance(100)
    s.tick()
    assert s.status("ana")["state"] == "active"


def test_waiting_user_without_heartbeat_leaves_the_queue():
    s, clock, _ = make()
    s.join("ana", "nexys4")
    s.join("beto", "nexys4")
    s.join("carla", "nexys4")
    clock.advance(20)
    s.status("carla")
    clock.advance(20)
    s.status("ana")
    s.tick()
    assert s.status("beto")["state"] == "none"
    assert s.status("carla")["position"] == 1


def run_for(s, clock, user, seconds, step=10, also=()):
    """Deja pasar `seconds` con latidos del usuario (si no, perdería el turno por inactividad)."""
    for _ in range(int(seconds / step)):
        clock.advance(step)
        for who in (user, *also):
            s.status(who)
        s.tick()


def test_extension_is_only_available_in_the_last_three_minutes():
    s, clock, _ = make()
    s.join("ana", "nexys4")
    with pytest.raises(TurnConflict, match="últimos 3 minutos"):
        s.extend("ana")  # nada más empezar: no vale
    run_for(s, clock, "ana", 390)  # quedan 210 s
    assert s.status("ana")["can_extend"] is False
    with pytest.raises(TurnConflict, match="últimos 3 minutos"):
        s.extend("ana")
    run_for(s, clock, "ana", 60)  # quedan 150 s
    assert s.status("ana")["can_extend"] is True
    status = s.extend("ana")
    assert status["remaining_s"] == 450 and status["can_extend"] is False
    with pytest.raises(TurnConflict, match="prórroga"):
        s.extend("ana")


def test_extension_is_refused_when_someone_waits():
    s, clock, _ = make()
    s.join("ana", "nexys4")
    s.join("beto", "nexys4")
    run_for(s, clock, "ana", 450, also=("beto",))
    assert s.status("ana")["can_extend"] is False
    with pytest.raises(TurnConflict, match="esperando"):
        s.extend("ana")
    with pytest.raises(NoTurn):
        s.extend("beto")


def test_someone_who_arrives_after_the_extension_waits_at_most_eight_minutes():
    s, clock, _ = make()
    s.join("ana", "nexys4")
    run_for(s, clock, "ana", 420)  # quedan 180 s: justo en la ventana
    s.extend("ana")
    s.join("beto", "nexys4")
    assert s.status("ana")["remaining_s"] <= 480


def test_boards_are_shared_by_model():
    s, _, _ = make((("a", "nexys4"), ("b", "nexys4"), ("c", "nexys4ddr")))
    assert s.join("u1", "nexys4")["board"] == "a"
    assert s.join("u2", "nexys4")["board"] == "b"
    assert s.join("u3", "nexys4")["state"] == "waiting"
    assert s.join("u4", "nexys4ddr")["board"] == "c"
    s.leave("u2")
    assert s.status("u3")["board"] == "b"
    assert {b["id"]: b["state"] for b in s.boards()} == {"a": "busy", "b": "busy", "c": "busy"}
    assert s.owner("a") == "u1" and s.owner("c") == "u4"


def test_callback_errors_do_not_break_the_scheduler():
    def boom(board, user):
        raise RuntimeError("fallo")

    s = Scheduler([("a", "nexys4")], clock=Clock(), on_end=boom, runner=lambda f: f())
    s.join("ana", "nexys4")
    s.join("beto", "nexys4")
    s.leave("ana")
    assert s.status("beto")["state"] == "active"


def test_background_thread_ticks():
    clock = Clock()
    done = threading.Event()
    s = Scheduler(
        [("a", "nexys4")],
        turn_s=5,
        clock=clock,
        on_end=lambda b, u: done.set(),
        runner=lambda f: f(),
    )
    s.join("ana", "nexys4")
    clock.advance(10)
    s.start()
    try:
        assert done.wait(5)
    finally:
        s.stop()
