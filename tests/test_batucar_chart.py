"""`tools/batucar_chart.py`: toques -> grade -> linhas comentadas da DSL."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from hertzbeats.offline.beatmap_dsl import compile_beatmap_source

BPM = 120.0  # batida = 0.5 s, compasso = 2 s


def _tool():
    path = Path(__file__).resolve().parent.parent / "tools" / "batucar_chart.py"
    spec = importlib.util.spec_from_file_location("_tool_batucar_chart", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_taps_snap_to_bar_and_beat():
    tool = _tool()
    snapped = tool.snap_taps([0.0, 0.51, 2.0, 2.24, 3.76], BPM)
    assert [(bar, beat) for bar, beat, _ in snapped] == [(1, 1.0), (1, 2.0), (2, 1.0), (2, 1.5), (2, 4.5)]
    assert abs(snapped[1][2] - 0.01) < 1e-9  # desvio guardado para o comentario


def test_latency_is_discounted_before_snapping():
    tool = _tool()
    # com 80 ms de latencia, bater em 1.08 s e' bater no 1:3 (1.0 s)
    snapped = tool.snap_taps([1.08], BPM, latency=0.08)
    assert [(bar, beat) for bar, beat, _ in snapped] == [(1, 3.0)]
    assert abs(snapped[0][2]) < 1e-9


def test_grid_dedupes_double_taps_and_drops_taps_before_the_start():
    tool = _tool()
    snapped = tool.snap_taps([-0.4, 1.0, 1.02], BPM, grid=2)
    assert [(bar, beat) for bar, beat, _ in snapped] == [(1, 3.0)]


def test_triplet_grid():
    tool = _tool()
    snapped = tool.snap_taps([0.5 / 3.0], BPM, grid=3)
    assert snapped[0][0] == 1 and abs(snapped[0][1] - (1 + 1 / 3)) < 1e-3


def test_block_is_commented_and_compiles_once_uncommented():
    tool = _tool()
    block = tool.block_text(tool.snap_taps([0.0, 0.75, 2.5], BPM), lane=3)
    header = "bpm 120\nlane_count 8\n8:1 basic 0\n"  # 1 nota de verdade (chart vazio e' erro)
    assert len(compile_beatmap_source(header + block, track_id="t")["threats"]) == 1  # bloco todo comentado
    uncommented = "\n".join(
        line[2:] if line.startswith("# ") and ":" in line.split()[1] else line
        for line in block.splitlines()
    )
    threats = compile_beatmap_source(header + uncommented, track_id="t")["threats"]
    assert [round(t["timestamp_seconds"], 3) for t in threats] == [0.0, 0.75, 2.5, 14.0]
    assert [t["lane"] for t in threats[:3]] == [3, 3, 3]
