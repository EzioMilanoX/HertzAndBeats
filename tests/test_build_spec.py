"""O `hertz_build.spec` leva tudo que o jogo precisa (e nada que nao deve).

A v0.1.0 saiu sem 4 dos 8 beatmaps curados: o `.spec` listava arquivo por
arquivo e a lista ficou para tras quando as trilhas originais e o banco de
provas entraram no `stages.json`. Estes testes executam o `.spec` de
verdade com o PyInstaller trocado por dublês (so' capturam os argumentos),
sem build nenhum -- rapido o bastante para a suite comum.
"""
from __future__ import annotations

import json
import shutil
import sys
import types
from pathlib import Path

import pytest
from ouroboros.bootstrap.bundle_check import BUNDLE_FLAG, BUNDLE_MANIFEST

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = PROJECT_ROOT / "hertz_build.spec"


def _run_spec(spec_dir: Path, monkeypatch, workpath: Path) -> dict:
    """Executa o `.spec` com `SPECPATH=spec_dir` (e o manifesto gravado em
    `workpath`) e devolve os kwargs do `Analysis` (com `datas` ja como
    pares `(origem, destino)`)."""
    captured: dict = {}

    class _Analysis:
        def __init__(self, scripts, **kwargs):
            captured.update(kwargs)
            self.datas = []
            self.pure = self.zipped_data = self.scripts = self.binaries = self.zipfiles = []

    hooks = types.ModuleType("PyInstaller.utils.hooks")
    hooks.collect_data_files = lambda _pkg: []
    for name in ("PyInstaller", "PyInstaller.utils"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "PyInstaller.utils.hooks", hooks)

    namespace = {
        "SPECPATH": str(spec_dir),
        "workpath": str(workpath),
        "Analysis": _Analysis,
        "PYZ": lambda *a, **k: None,
        "EXE": lambda *a, **k: None,
        "COLLECT": lambda *a, **k: None,
    }
    exec(compile(SPEC_PATH.read_text(encoding="utf-8"), str(SPEC_PATH), "exec"), namespace)
    return captured


def _bundled(captured: dict) -> set:
    """`destino/nome` de cada arquivo isolado nos `datas`."""
    return {f"{dest}/{Path(src).name}" for src, dest in captured["datas"]}


def test_every_stage_beatmap_is_in_the_bundle(monkeypatch, tmp_path):
    captured = _run_spec(PROJECT_ROOT, monkeypatch, tmp_path)
    stages = json.loads((PROJECT_ROOT / "data/stages/stages.json").read_text(encoding="utf-8"))["stages"]
    expected = {stage["beatmap_path"] for stage in stages}
    assert len(expected) >= 8  # tutorial, 3 de treino, banco de provas, 3 trilhas originais
    assert expected <= _bundled(captured)


def test_bundle_never_takes_the_players_files(monkeypatch, tmp_path):
    captured = _run_spec(PROJECT_ROOT, monkeypatch, tmp_path)
    sources = [Path(src).as_posix() for src, _dest in captured["datas"]]
    assert not any("/data/beatmaps/user" in src for src in sources)
    assert not any(src.endswith("/data/beatmaps") for src in sources)  # nunca a pasta inteira
    names = {Path(src).name for src in sources}
    assert not names & {"user_settings.json", "player_progress.json", "player_lifetime_stats.json"}


def test_public_bundle_has_no_youtube_import(monkeypatch, tmp_path):
    """Versao publica sem a Importacao Direta: nada de `bin/` (ffmpeg) nem
    do yt-dlp, e o `tkinter` (so' lia o clipboard daquela tela) fora."""
    captured = _run_spec(PROJECT_ROOT, monkeypatch, tmp_path)
    destinations = {dest for _src, dest in captured["datas"]}
    assert "bin" not in destinations
    assert {"yt_dlp", "tkinter"} <= set(captured["excludes"])


def test_missing_curated_beatmap_fails_the_build(tmp_path, monkeypatch):
    """Um beatmap do `stages.json` que nao existe no disco derruba o build
    (`bundle_files` da engine), em vez de sair um executavel sem a fase."""
    project = tmp_path / "projeto"
    for rel in ("assets", "data/stages/stages.json", "data/input_bindings/default_keyboard.json",
                "data/config/hertz_beats.config.json"):
        source, destination = PROJECT_ROOT / rel, project / rel
        if source.is_dir():
            shutil.copytree(source, destination)
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(source, destination)
    beatmaps = project / "data" / "beatmaps"
    beatmaps.mkdir(parents=True)
    for source in (PROJECT_ROOT / "data" / "beatmaps").glob("*.beatmap.json"):
        if source.name != "original_contratempo.beatmap.json":
            shutil.copy(source, beatmaps / source.name)
    with pytest.raises(FileNotFoundError, match="original_contratempo"):
        _run_spec(project, monkeypatch, tmp_path / "build")
    shutil.copy(PROJECT_ROOT / "data/beatmaps/original_contratempo.beatmap.json", beatmaps)
    _run_spec(project, monkeypatch, tmp_path / "build")  # com ele de volta, o build segue


def test_manifest_lists_every_bundled_file_and_ships_with_the_game(monkeypatch, tmp_path):
    """O `bundle_manifest.json` (o que `--conferir-pacote` confere no
    executavel) sai da MESMA lista dos `datas` e vai junto, na raiz do pacote."""
    captured = _run_spec(PROJECT_ROOT, monkeypatch, tmp_path)
    manifest_path = tmp_path / BUNDLE_MANIFEST
    files = json.loads(manifest_path.read_text(encoding="utf-8"))["files"]
    assert (str(manifest_path), ".") in captured["datas"]
    bundled = {f"{dest}/{Path(src).name}" for src, dest in captured["datas"] if dest != "."}
    assert set(files) == bundled
    stages = json.loads((PROJECT_ROOT / "data/stages/stages.json").read_text(encoding="utf-8"))["stages"]
    assert {stage["beatmap_path"] for stage in stages} <= set(files)


def test_conferir_pacote_answers_before_opening_the_game(monkeypatch, tmp_path):
    """`--conferir-pacote` sai com 0/1 no comeco do `main`, sem compor o jogo."""
    import hertzbeats.__main__ as entry

    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "a.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(entry, "get_resource_path", lambda _rel: str(tmp_path))
    monkeypatch.setattr(entry, "RhythmCompositionRoot", None)  # compor o jogo quebraria o teste
    (tmp_path / BUNDLE_MANIFEST).write_text(json.dumps({"files": ["data/a.json"]}), encoding="utf-8")
    with pytest.raises(SystemExit) as complete:
        entry.main([BUNDLE_FLAG])
    assert complete.value.code == 0
    (tmp_path / BUNDLE_MANIFEST).write_text(json.dumps({"files": ["data/a.json", "data/b.json"]}), encoding="utf-8")
    with pytest.raises(SystemExit) as incomplete:
        entry.main([BUNDLE_FLAG])
    assert incomplete.value.code == 1
