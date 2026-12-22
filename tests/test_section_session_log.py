"""Erro por secao gravado: o `SessionLog` da engine recebe uma linha por
secao da musica (acertos, erro medio, misses, emperramentos) e uma no fim
da fase. Sempre em `tmp_path`, nunca na pasta de save de verdade."""
import math

import numpy as np
from ouroboros.bootstrap.session_log import SessionLog, read_session_log

from hertzbeats.bootstrap.hertz_game_loop import FLOW_GAME_OVER, FLOW_RESULTS
from hertzbeats.section_diagnostics import section_hit_stats

from tests.test_match_flow import DT, _basic, _goto_preflight, _press, flow_game  # noqa: F401

# 120 BPM: compasso = 2 s. intro [0, 2), verso [2, 6).
SECTIONED = {"bpm": 120.0, "sections": [{"name": "intro", "bars": 1}, {"name": "verso", "bars": 2}]}


def _aim(null_input, lane: int) -> None:
    angle = 2.0 * math.pi * lane / 8.0
    null_input.set_axis("aim_x", math.cos(angle))
    null_input.set_axis("aim_y", math.sin(angle))


def _run_until(loop, clock, until_seconds: float) -> None:
    while clock.now_seconds() < until_seconds and loop.flow not in (FLOW_RESULTS, FLOW_GAME_OVER):
        clock.advance(DT)
        loop.advance_frame(DT)


def _start(flow_game, null_input, tmp_path, threats, overrides=None):
    log_path = tmp_path / "sessao.jsonl"
    loop, clock = flow_game(
        [threats], synth_list=[SECTIONED], overrides_list=[overrides or {}],
        session_log=SessionLog(log_path),
    )
    _goto_preflight(loop, null_input, "campaign")
    _press(loop, null_input, "confirm")  # PREFLIGHT -> jogo
    return loop, clock, log_path


def _events(log_path, kind):
    return [e for e in read_session_log(log_path) if e["tipo"] == kind]


def test_each_section_gets_its_own_line_with_hits_misses_and_jams(flow_game, null_input, tmp_path):
    loop, clock, log_path = _start(
        flow_game, null_input, tmp_path,
        [_basic(2.5, lane=0), _basic(3.5, lane=2), _basic(5.0, lane=4)],
        overrides={"max_health": 10},
    )
    # verso: acerta a 1a nota 20 ms atrasado, perde a 2a, erra 1 tiro no vazio
    _run_until(loop, clock, 2.52)
    _aim(null_input, 0)
    _press(loop, null_input, "fire")
    _run_until(loop, clock, 4.2)
    _aim(null_input, 6)  # nada desse lado: misfire
    _press(loop, null_input, "fire")
    _run_until(loop, clock, 4.98)
    _aim(null_input, 4)
    _press(loop, null_input, "fire")  # acerta a 3a ~20 ms adiantado
    _run_until(loop, clock, 30.0)
    assert loop.flow == FLOW_RESULTS
    loop.close_session_log()

    sections = {e["secao"]: e for e in _events(log_path, "secao")}
    assert set(sections) == {"intro", "verso"}
    assert sections["intro"]["acertos"] == 0 and sections["intro"]["misses"] == 0
    verso = sections["verso"]
    assert verso["acertos"] == 2 and verso["misses"] == 1 and verso["emperramentos"] == 1
    assert abs(verso["erro_mediano_ms"]) < 25.0 and verso["dispersao_ms"] < 40.0
    assert verso["parcial"] is False
    (start,) = _events(log_path, "fase_inicio")
    assert start["fase"] == "stage0"
    (end,) = _events(log_path, "fase_fim")
    assert end["resultado"] == "concluida" and end["acertos"] == 2 and end["miss"] == 1
    assert read_session_log(log_path)[-1]["tipo"] == "sessao_fim"


def test_leaving_mid_stage_marks_the_cut_section_as_partial(flow_game, null_input, tmp_path):
    loop, clock, log_path = _start(flow_game, null_input, tmp_path, [_basic(2.5), _basic(5.0)])
    _run_until(loop, clock, 3.0)
    loop.close_session_log()  # fechou o jogo no meio do verso
    sections = _events(log_path, "secao")
    assert [s["secao"] for s in sections] == ["intro", "verso"]
    assert sections[1]["parcial"] is True
    (end,) = _events(log_path, "fase_fim")
    assert end["resultado"] == "abandonada"


def test_no_session_log_means_no_file(flow_game, null_input, tmp_path):
    loop, clock = flow_game([[_basic(2.5)]], synth_list=[SECTIONED])
    _goto_preflight(loop, null_input, "campaign")
    _press(loop, null_input, "confirm")
    _run_until(loop, clock, 30.0)
    loop.close_session_log()
    assert not list(tmp_path.glob("*.jsonl"))


def test_section_hit_stats_uses_the_note_time_not_the_order():
    deltas = np.array([0.010, -0.020, 0.030, 0.5])
    times = np.array([1.0, 3.0, 2.5, 9.0])
    stats = section_hit_stats(deltas, times, 3, 2.0, 4.0)  # o 4o (9 s) esta fora do preenchido
    assert stats["acertos"] == 2
    assert stats["erro_medio_ms"] == 5.0
    assert section_hit_stats(deltas, times, 3, 10.0, 12.0) == {"acertos": 0}
