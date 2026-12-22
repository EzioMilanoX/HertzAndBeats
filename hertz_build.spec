# -*- mode: python ; coding: utf-8 -*-
r"""
hertz_build.spec -- empacotamento standalone do Hertz & Beats via PyInstaller.

FLUXO COMPLETO, um unico comando (venv de build LIMPA -- nunca a venv de
desenvolvimento com a engine em modo editavel):

    .\tools\build_exe.ps1

(o que esse script faz passo a passo, se preferir rodar na mao ou algo
falhar no meio -- ver `requirements-frozen.txt` pro motivo do
`--no-deps` no passo 3):
    1. python -m venv .build_venv
    2. .build_venv\Scripts\pip install -r requirements-frozen.txt
    3. .build_venv\Scripts\pip install --no-deps -r requirements-engine.txt   (a engine pela tag)
    4. .build_venv\Scripts\pyinstaller hertz_build.spec --clean
    5. dist\HertzAndBeats\HertzAndBeats.exe --conferir-pacote   (codigo 0 = pacote completo)

Gera `dist/HertzAndBeats/` (modo --onedir, NAO --onefile de proposito --
ver nota abaixo) com `HertzAndBeats.exe`/`HertzAndBeats` + tudo que ele
precisa ao lado.

POR QUE --onedir E NAO --onefile: um `--onefile` extrai o bundle inteiro
pra uma pasta temporaria (`sys._MEIPASS`) TODA VEZ que o jogo abre, e
apaga ao fechar -- com o `ffmpeg` embutido (a dezenas de MB) dentro de
`datas`, isso vira alguns segundos de espera ANTES da Tela de Titulo
aparecer, em TODA execucao. `--onedir` paga esse custo de extracao so
UMA vez (na instalacao/no build) e abre quase instantaneo depois --
melhor experiencia pra um jogo que o jogador abre repetidas vezes.

RESOLUCAO DE CAMINHOS EM RUNTIME: todo caminho relativo consumido pelo
jogo passa por `utils.path_resolver.get_resource_path` (recurso
SOMENTE LEITURA -- `assets/`, `data/stages/stages.json`,
`data/input_bindings/default_keyboard.json`, `bin/ffmpeg*`) ou
`get_writable_data_path` (dado GRAVAVEL -- SFX/faixas sintetizadas,
saves, `musicas/`) -- ver o modulo pra a distincao completa. Isso e'
resolvido NA CARGA/COMPOSICAO (`RhythmCompositionRoot.build`, Tela de
Titulo/Loading), nunca em `ISystem.update()` -- este `.spec` so'
precisa GARANTIR que os arquivos certos existam ao lado do executavel
gerado, a logica de runtime ja esta pronta no codigo.
"""
import json
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

from ouroboros.bootstrap.bundle_check import BUNDLE_MANIFEST, bundle_datas, write_bundle_manifest

block_cipher = None

# `SPECPATH` e' injetado pelo PyInstaller no namespace de execucao do
# .spec (caminho absoluto da PASTA deste arquivo) -- nunca `__file__`
# (um .spec nao e' importado como modulo comum). `workpath` tambem (a
# pasta de trabalho do build, `--workpath`): o manifesto mora la'.
PROJECT_ROOT = Path(SPECPATH)


def curated_beatmaps(project_root):
    """Os beatmaps curados que o executavel TEM de levar: todo
    `beatmap_path` do `stages.json`, sem repetir, na ordem das fases.

    Lidos do `stages.json` em vez de listados a mao: a v0.1.0 saiu sem 4
    dos 8 (as 3 trilhas originais e o banco de provas) porque a lista do
    `.spec` ficou para tras quando as fases novas entraram. Caminho exato
    (nao glob) no `PACOTE`: um beatmap que nao existe no disco derruba o
    BUILD (`bundle_files` levanta `FileNotFoundError`). So' caminhos sob
    `data/beatmaps/` e fora de `data/beatmaps/user/` (as musicas
    importadas NESTA maquina nunca entram no pacote)."""
    stages = json.loads((project_root / "data" / "stages" / "stages.json").read_text(encoding="utf-8"))
    paths = []
    for stage in stages["stages"]:
        rel = stage["beatmap_path"].replace("\\", "/")
        if rel in paths:
            continue
        if not rel.startswith("data/beatmaps/") or rel.startswith("data/beatmaps/user/"):
            raise SystemExit(f"hertz_build.spec: beatmap fora de data/beatmaps/ curado: {rel}")
        paths.append(rel)
    return paths


# O que o jogo le em tempo de execucao, relativo a raiz -- a MESMA lista
# vira os `datas` (`bundle_datas`) e o `bundle_manifest.json` que o
# executavel confere com `--conferir-pacote` (`ouroboros.bootstrap.
# bundle_check`, chamado no comeco de `hertzbeats.__main__.main`).
# SEM `bin/`: o ffmpeg de la' so' servia a Importacao Direta do YouTube,
# que a versao publica nao tem (`hertzbeats.build_flags`) -- e embutir um
# ffmpeg posto ali na maquina de build redistribuiria um binario LGPL/GPL.
# De `data/config/` SO' o JSON curado -- NUNCA a pasta inteira, que tambem
# tem `user_settings.json`/`player_progress.json`/`player_lifetime_stats.json`
# (save/config LOCAL desta maquina de build: embutir vazaria o progresso
# do DESENVOLVEDOR pro jogador). E os beatmaps um por um, nunca
# `data/beatmaps/` inteira (tem `data/beatmaps/user/`).
PACOTE = [
    "assets/**/*",
    "data/stages/stages.json",
    "data/input_bindings/default_keyboard.json",
    "data/config/hertz_beats.config.json",
] + curated_beatmaps(PROJECT_ROOT)

manifesto = write_bundle_manifest(PROJECT_ROOT, PACOTE, Path(workpath) / BUNDLE_MANIFEST)

a = Analysis(
    ["hertzbeats/__main__.py"],
    pathex=[str(PROJECT_ROOT)],  # garante que `utils.path_resolver`/`hertzbeats` sejam encontrados na analise
    binaries=[],
    datas=bundle_datas(PROJECT_ROOT, PACOTE) + [(str(manifesto), ".")],
    hiddenimports=[
        # pygame-ce/numpy tem hooks proprios que o PyInstaller ja
        # descobre sozinho na maioria dos casos. Se o .exe gerado
        # fechar sozinho ao abrir (sem stacktrace com console=False),
        # rode com console=True abaixo pra ver o ModuleNotFoundError
        # exato e adicionar o modulo faltante aqui.
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Dieta: librosa/scipy carregam esse ecossistema de VISUALIZACAO
        # (plot/notebook) so' como dependencia OPCIONAL de submodulos
        # que este jogo nunca importa (so' HPSS/onset/beat-tracking
        # puros, numpy/scipy) -- cada um tira dezenas de MB do build.
        "matplotlib",
        "IPython",
        "jupyter",
        "notebook",
        "pandas",
        "PyQt5",
        # So' a analise offline de ritmo (librosa) usa -- o jogo nunca.
        "librosa",
        "numba",
        "scipy",
        "sklearn",
        # Versao publica sem a Importacao Direta do YouTube
        # (`hertzbeats.build_flags.is_public_build`: o executavel e'
        # sempre publico). `yt_dlp` so' por garantia (o jogo o chama como
        # subprocess, nunca importa); `tkinter` so' servia pra ler o
        # clipboard no Ctrl+V dessa tela (`youtube_import.read_system_clipboard`).
        "yt_dlp",
        "tkinter",
    ],
    noarchive=False,
    cipher=block_cipher,
)

# Dados de runtime do proprio pygame-ce (fonte padrao interna, etc.) --
# normalmente ja cobertos pelo hook oficial, mas incluido explicitamente
# aqui como salvaguarda pra um build --onedir nunca ficar sem eles.
#
# `collect_data_files` devolve pares (dest, src) de 2 elementos, mas
# `a.datas` exige tuplas de 3 (dest, src, typecode) -- um `+=` direto
# (sem completar o typecode) faz o COLLECT() final falhar tentando
# desempacotar essas entradas (`ValueError: not enough values to
# unpack`), erro real encontrado rodando o build pela 1a vez.
a.datas += [(dest, src, "DATA") for dest, src in collect_data_files("pygame")]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="HertzAndBeats",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,  # trocar pra True temporariamente se o .exe fechar sozinho sem explicar por que
    icon=str(PROJECT_ROOT / "assets" / "hertz_beats.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="HertzAndBeats",
)
