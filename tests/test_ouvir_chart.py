"""`tools/ouvir_chart.py`: um clique em cada nota, por cima da musica."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np

from hertzbeats.audio.demo_track_synth import write_wav

RATE = 8000


def _tool():
    path = Path(__file__).resolve().parent.parent / "tools" / "ouvir_chart.py"
    spec = importlib.util.spec_from_file_location("_tool_ouvir_chart", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_click_lands_exactly_on_the_note():
    tool = _tool()
    mixed = tool.mix_clicks(np.zeros(RATE), [(0.5, False)], RATE)
    first = int(np.flatnonzero(np.abs(mixed) > 1e-6)[0])
    assert abs(first - RATE // 2) <= 1  # o seno comeca em 0: a 1a amostra nao nula e' a seguinte


def test_heavy_note_gets_a_longer_click():
    tool = _tool()
    light = np.count_nonzero(np.abs(tool.mix_clicks(np.zeros(RATE), [(0.1, False)], RATE)) > 1e-3)
    heavy = np.count_nonzero(np.abs(tool.mix_clicks(np.zeros(RATE), [(0.1, True)], RATE)) > 1e-3)
    assert heavy > light


def test_mix_never_clips_and_keeps_a_note_past_the_end():
    tool = _tool()
    mixed = tool.mix_clicks(np.full(RATE, 0.9), [(0.2, True), (1.5, False)], RATE, 1.0, 1.0)
    assert np.max(np.abs(mixed)) <= 1.0
    assert mixed.shape[0] > int(1.5 * RATE)


def test_cli_with_beatmap_and_audio(tmp_path, capsys):
    tool = _tool()
    audio = tmp_path / "musica.wav"
    write_wav(np.zeros(RATE * 2), audio, sample_rate=RATE)
    beatmap = tmp_path / "musica.beatmap.json"
    beatmap.write_text(json.dumps({"threats": [
        {"timestamp_seconds": 0.5, "threat_type": "rhythm_threat_basic", "lane": 0, "strength": 0.5},
        {"timestamp_seconds": 1.0, "threat_type": "rhythm_threat_heavy", "lane": 1, "strength": 0.5},
    ]}), encoding="utf-8")
    output = tmp_path / "saida.wav"
    assert tool.main(["--beatmap", str(beatmap), "--audio", str(audio), "--saida", str(output)]) == 0
    assert "2 notas" in capsys.readouterr().out
    samples, rate = tool.read_wav_mono(output)
    assert rate == RATE and np.max(np.abs(samples)) > 0.1
