"""A partida sugere a latencia: so' com amostra grande, erro de um lado so' e pouca dispersao."""
import numpy as np

from hertzbeats.latency_suggestion import MAX_STEP_SECONDS, MIN_HITS, suggest_latency


def _deltas(center: float, spread: float = 0.004, count: int = 40) -> np.ndarray:
    offsets = np.linspace(-spread, spread, count)
    return center + offsets


def test_consistently_late_player_gets_more_latency():
    proposed = suggest_latency(_deltas(0.020), 40, current_latency=0.050, max_latency=0.30)
    assert proposed is not None and abs(proposed - 0.070) < 0.0015


def test_consistently_early_player_gets_less_latency():
    proposed = suggest_latency(_deltas(-0.025), 40, current_latency=0.050, max_latency=0.30)
    assert proposed is not None and abs(proposed - 0.025) < 0.0015


def test_too_few_hits_suggests_nothing():
    assert suggest_latency(_deltas(0.040, count=MIN_HITS - 1), MIN_HITS - 1, 0.05, 0.30) is None


def test_centered_player_suggests_nothing():
    assert suggest_latency(_deltas(0.005), 40, 0.05, 0.30) is None


def test_scattered_player_suggests_nothing():
    """Espalhado nao e' deslocado: o relogio nao e' o problema."""
    assert suggest_latency(_deltas(0.030, spread=0.120), 40, 0.05, 0.30) is None


def test_step_is_capped_and_latency_stays_in_range():
    proposed = suggest_latency(_deltas(0.200), 40, current_latency=0.05, max_latency=0.30)
    assert abs(proposed - (0.05 + MAX_STEP_SECONDS)) < 1e-9
    assert suggest_latency(_deltas(-0.050), 40, current_latency=0.0, max_latency=0.30) is None
    assert suggest_latency(_deltas(0.050), 40, current_latency=0.30, max_latency=0.30) is None


def test_only_the_filled_part_of_the_buffer_counts():
    buffer = np.zeros(256)
    buffer[:40] = _deltas(0.030)
    buffer[40:] = 0.5  # lixo de uma partida anterior: nao entra
    proposed = suggest_latency(buffer, 40, 0.05, 0.30)
    assert proposed is not None and abs(proposed - 0.080) < 0.0015


# -- Na tela de resultados ----------------------------------------------------

from hertzbeats.bootstrap.hertz_game_loop import FLOW_RESULTS  # noqa: E402

from tests.test_match_flow import (  # noqa: E402, F401
    _basic,
    _goto_preflight,
    _play_to_results,
    _press,
    flow_game,
)


def _results_with_late_hits(flow_game, null_input):
    loop, clock = flow_game([[_basic(3.0)], [_basic(3.0)]])
    _goto_preflight(loop, null_input, "campaign")
    _press(loop, null_input, "confirm")  # PREFLIGHT -> jogo
    _play_to_results(loop, clock, null_input)
    assert loop.flow == FLOW_RESULTS
    assert loop.results_latency_suggestion is None  # 1 acerto: amostra pequena
    state = loop.composed.game_state
    for delta in _deltas(0.020):
        state.record_hit_delta(float(delta))
    loop._propose_latency_from_match(state)
    return loop, clock


def test_results_offer_the_suggestion_and_l_applies_it(flow_game, null_input, tmp_path):
    loop, clock = _results_with_late_hits(flow_game, null_input)
    before = clock.get_output_latency_seconds()
    proposed = loop.results_latency_suggestion
    assert proposed is not None and proposed > before
    _press(loop, null_input, "accept_latency")
    assert abs(clock.get_output_latency_seconds() - proposed) < 1e-9
    assert loop.results_latency_suggestion is None
    assert loop.flow == FLOW_RESULTS  # aceitar nao sai da tela
    assert (tmp_path / "user_settings.json").exists()


def test_leaving_results_without_l_keeps_the_latency(flow_game, null_input):
    loop, clock = _results_with_late_hits(flow_game, null_input)
    before = clock.get_output_latency_seconds()
    _press(loop, null_input, "retry")
    assert clock.get_output_latency_seconds() == before


def test_renderer_draws_the_suggestion_on_the_results_screen():
    from hertzbeats.adapters.hb_pygame_renderer import HBPygameRenderer
    from hertzbeats.adapters.texture_bank import build_and_register_overlay_surfaces
    from hertzbeats.stages import StageDef

    stage = StageDef(
        stage_id="s", name="FASE", subtitle="", track_path="", beatmap_path="unused",
        synth=None, beatmap_params={}, overrides={},
    )
    renderer = HBPygameRenderer()
    renderer.initialize(320, 240, "test")
    build_and_register_overlay_surfaces(renderer, (stage,))
    renderer.set_overlay("results", rank="A", hit_error_histogram=(0,) * 9)
    renderer.set_latency_suggestion(-16)
    assert renderer._latency_suggestion_surface is not None
    renderer._draw_overlay()
    renderer.set_latency_suggestion(None)
    assert renderer._latency_suggestion_surface is None
