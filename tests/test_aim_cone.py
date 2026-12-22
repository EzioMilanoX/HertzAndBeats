"""Mostrar o cone de mira e o emperramento (Defensor)."""
import math

from hertzbeats.adapters.hb_pygame_renderer import HBPygameRenderer
from hertzbeats.bootstrap.hertz_game_loop import FLOW_PLAYING, FLOW_RESULTS

from tests.test_match_flow import DT, _basic, _goto_preflight, _press, flow_game  # noqa: F401


def _spy(loop) -> list:
    calls = []
    loop._renderer.set_aim_cone = lambda *args: calls.append(args)  # NullRenderer nao tem
    return calls


def _start(flow_game, null_input):
    loop, clock = flow_game([[_basic(3.0)]])
    _goto_preflight(loop, null_input, "campaign")
    _press(loop, null_input, "confirm")  # PREFLIGHT -> jogo
    assert loop.flow == FLOW_PLAYING
    return loop, clock


def test_cone_follows_the_aim_with_the_stage_tolerance(flow_game, null_input):
    loop, _ = _start(flow_game, null_input)
    calls = _spy(loop)
    null_input.set_axis("aim_x", 0.0)
    null_input.set_axis("aim_y", 1.0)
    loop.advance_frame(DT)
    loop._sync_aim_cone()
    active, angle, half, jam, _x, _y = calls[-1]
    assert active is True
    assert abs(half - math.radians(loop._stage_config.aim_tolerance_degrees)) < 1e-6
    assert abs(angle - math.pi / 2.0) < 1e-3
    assert jam == 0.0


def test_misfire_shows_the_jam_and_it_runs_out(flow_game, null_input):
    loop, clock = _start(flow_game, null_input)
    calls = _spy(loop)
    null_input.set_axis("aim_x", -1.0)  # mira longe da unica ameaca (lane 0 = angulo 0)
    null_input.set_axis("aim_y", 0.0)
    clock.set_now_seconds(1.0)
    _press(loop, null_input, "fire")  # nada no cone: misfire
    loop._sync_aim_cone()
    jam = calls[-1][3]
    assert loop._stage_config.misfire_jam_seconds > 0.0
    assert 0.0 < jam <= 1.0
    for _ in range(int(1.0 / DT)):
        clock.advance(DT)
        loop.advance_frame(DT)
    loop._sync_aim_cone()
    assert calls[-1][3] == 0.0


def test_cone_is_off_outside_play(flow_game, null_input):
    loop, clock = _start(flow_game, null_input)
    calls = _spy(loop)
    for _ in range(400):
        clock.advance(DT)
        loop.advance_frame(DT)
        if loop.flow == FLOW_RESULTS:
            break
    loop._sync_aim_cone()
    assert calls[-1][0] is False


def test_renderer_draws_cone_and_jam_arc():
    renderer = HBPygameRenderer()
    renderer.initialize(320, 240, "test")
    renderer.set_playfield("radial", center_x=160, center_y=120, judgment_radius=40, spawn_radius=100)
    renderer.set_aim_cone(True, 0.0, math.radians(30.0), 0.5, 200.0, 120.0)
    renderer.begin_frame()
    inside = renderer._surface.get_at((220, 120))[:3]
    outside = renderer._surface.get_at((100, 120))[:3]
    assert inside != outside  # o setor aponta pra direita (angulo 0)
