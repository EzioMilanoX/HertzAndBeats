"""GameLoop da engine estendido com o fluxo de partida: menu de fases, pausa, derrota e resultados."""
from __future__ import annotations

import dataclasses
import math
import queue
import random
import shutil
import threading
import time
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

import numpy as np

from ouroboros.bootstrap.game_loop import GameLoop
from ouroboros.core.memory.component_pool import intersect_entity_indices
from ouroboros.interfaces.audio_clock import IAudioClock
from ouroboros.interfaces.audio_engine import IAudioEngine
from ouroboros.interfaces.input_provider import IInputProvider
from ouroboros.interfaces.renderer import IRenderer

from hertzbeats.audio.demo_track_synth import (
    STEM_INSTRUMENTAL,
    section_time_windows,
    STEM_LEAD,
    ensure_stem_tracks,
    ensure_track,
)
from hertzbeats.rate_scaling import scaled_synth_spec
from hertzbeats.section_diagnostics import accumulate_section_misses, section_hit_stats, worst_section
from hertzbeats.build_flags import is_public_build
from hertzbeats.latency_suggestion import suggest_latency
from hertzbeats.audio.sfx_synth import SFX_ANNOUNCER_COMBO, SFX_ANNOUNCER_RANK, SFX_BOMB, SFX_UNLOCK_ALL
from hertzbeats.bootstrap.rhythm_composition_root import (
    ComposedGame,
    compose_world,
    lane_center_positions,
)
from hertzbeats.components.schemas import MODE_TAG_LANES
from hertzbeats.components.texture_ids import TEX_DIGIT_BASE, TEX_DIGIT_PALETTE_BASE
from hertzbeats.config import HertzConfig
from hertzbeats.modchart import chapters_to_modchart_events
from hertzbeats.game_state import RANK_ORDER, compute_hit_error_histogram, compute_rank
from hertzbeats.music_library import USER_BEATMAP_DIR, USER_MUSIC_DIR
from hertzbeats.player_progress import (
    PLAYER_PROGRESS_PATH,
    delete_progress,
    load_progress,
    record_stage_cleared,
)
from hertzbeats.player_stats import PLAYER_STATS_PATH, load_stats, record_match_stats
from hertzbeats.rogue_lite import (
    ROGUE_PERK_CATALOG,
    PERK_PERFECT_WINDOW_MULTIPLIER,
    PERK_VAMPIRISM_THRESHOLD,
    RogueRunState,
    roll_map_choices,
    roll_perk_choices,
)
from hertzbeats.stages import StageDef, campaign_ids, read_stage_bpm_and_duration, resolve_stage_config
from hertzbeats.palettes import DEFAULT_PALETTE_ID, PALETTE_CATALOG, unlocked_palette_ids
from hertzbeats.user_settings import USER_SETTINGS_PATH, save_user_latency, save_user_palette_id
from hertzbeats.youtube_import import (
    download_and_analyze_youtube_song,
    extract_youtube_url,
    fetch_youtube_preview,
    read_system_clipboard,
)

# Lotes vazios para limpar a tela sem alocar (a engine guarda os dela como privados em ouroboros.bootstrap.scene).
_EMPTY_XY = np.zeros((0, 2), dtype=np.float32)
_EMPTY_F32 = np.zeros(0, dtype=np.float32)
_EMPTY_U32 = np.zeros(0, dtype=np.uint32)
_EMPTY_RGBA = np.zeros((0, 4), dtype=np.uint8)
_EMPTY_I16 = np.zeros(0, dtype=np.int16)

FLOW_TITLE = "title"
FLOW_HUB = "hub"
FLOW_CAROUSEL = "carousel"
FLOW_DOWNLOAD_HUB = "download_hub"
FLOW_PREFLIGHT = "preflight"
FLOW_VAULT = "vault"
FLOW_CALIBRATION = "calibration"
FLOW_PLAYING = "playing"
FLOW_PAUSED = "paused"
FLOW_GAME_OVER = "game_over"
FLOW_RESULTS = "results"
FLOW_ROGUELITE_MAP = "roguelite_map"
FLOW_ROGUELITE_REWARD = "roguelite_reward"

HUB_CATEGORIES = (
    "campaign", "free_play", "vault", "calibration", "ironman", "roguelite", "download_music",
)
"""O Novo Fluxo de Menus (Experiencia Arcade): 7 categorias grandes do
HUB principal, nesta ORDEM fixa -- `HertzGameLoop._hub_cursor` e um
indice nesta tupla. "campaign"/"free_play" levam ao Carrossel
(`FLOW_CAROUSEL`, filtrado por `StageDef.selectable_mode`); "vault" e
"calibration" sao telas dedicadas proprias; "ironman"/"roguelite" NAO
tem tela propria -- confirma-las ja inicia o gauntlet/a corrida
(`_start_ironman_run`/`_start_rogue_run`), pulando Carrossel/Pre-Voo
por completo (ver `_advance_hub`); "download_music" leva a
`FLOW_DOWNLOAD_HUB` (Pipeline de Importacao Direta -- tela DEDICADA,
substituindo o antigo Ctrl+V escondido dentro do Carrossel, fragil pra
navegacao).

Menu que cresce: o HUB mostra so' `HertzGameLoop.hub_categories()`, um
subconjunto desta tupla na MESMA ordem -- os modos de fim de jogo
(`HUB_ENDGAME_CATEGORIES`) aparecem ao vencer o Defensor, e a Importacao
Direta some na versao publica (`build_flags.is_public_build`).
`hub_cursor` e' um indice NESSA lista visivel, e o renderer a recebe
pronta em `set_overlay(hub_categories=...)` -- nao ha mais uma copia da
tupla no adapter (ja causou bug: uma categoria nova nao era desenhada)."""

HUB_ENDGAME_CATEGORIES = ("ironman", "roguelite")
"""Escondidas do HUB ate o jogador vencer a primeira campanha (o
Defensor): quem abre o jogo pela primeira vez ve so' o caminho de quem
comeca. O codigo e os testes delas continuam iguais."""

_DOWNLOAD_STAGE_WAITING = "waiting"
_DOWNLOAD_STAGE_FETCHING_PREVIEW = "fetching_preview"
_DOWNLOAD_STAGE_PREVIEW_READY = "preview_ready"
_DOWNLOAD_STAGE_DOWNLOADING = "downloading"
_DOWNLOAD_STAGE_SUCCESS = "success"
_DOWNLOAD_STAGE_ERROR = "error"
"""Sub-estados de UMA UNICA tela (`FLOW_DOWNLOAD_HUB`) -- nunca FLOW_*
separados, ja que e' sempre a MESMA tela mudando so a mensagem/prompt
exibido (`HBPygameRenderer._draw_download_hub_overlay`). Transicoes:
WAITING -(Ctrl+V, URL valida)-> FETCHING_PREVIEW -(previa OK)->
PREVIEW_READY -(ENTER)-> DOWNLOADING -(sucesso)-> SUCCESS; qualquer
etapa pode cair em ERROR. So WAITING/PREVIEW_READY(cancelar)/SUCCESS/
ERROR aceitam ESC -- FETCHING_PREVIEW/DOWNLOADING sao NAO-cancelaveis
(encerrar a thread no meio de subprocess/rede nao e seguro)."""

_RESULTS_GRACE_SECONDS = 1.0
"""Pausa dramatica entre a ultima ameaca resolvida e a tela de resultados."""

_LATENCY_STEP_SECONDS = 0.01
_LATENCY_MAX_SECONDS = 0.30
_NOTICE_SECONDS = 1.6
_CHEAT_FLASH_SECONDS = 1.8

_DEV_MODE_SEQUENCE = (
    "menu_up", "menu_up", "menu_down", "menu_down",
    "menu_left", "menu_right", "menu_left", "menu_right",
)
"""Developer Tools -- gate MESTRE dos 3 cheats: "W W S S A D A D" via as
acoes de menu JA existentes (`menu_up`/`menu_down`/`menu_left`/
`menu_right` -- setas OU WASD, `data/input_bindings/default_keyboard.json`),
nenhuma tecla nova precisou ser mapeada. Escutado em QUALQUER tela/estado
EXCETO `FLOW_PLAYING`/`FLOW_PAUSED` (`HertzGameLoop._advance_dev_mode_code`)
-- diferenca deliberada do pedido literal ("em qualquer tela/estado"):
o Arcade 4K usa as MESMAS teclas fisicas W/A/S/D pras colunas
(`lane_0..3`), entao um beatmap com o padrao certo de notas durante o
gameplay disparia o cheat por acidente -- risco que nao existe fora de
PLAYING/PAUSED. Ao completar, alterna `_dev_mode` (liga/desliga os 3
cheats -- F12/F9/CTRL+SHIFT+DEL nao fazem NADA enquanto desligado)."""

_NEUTRAL_PALETTE_RGB = (255, 255, 255)
"""Estetica Reativa -- Paleta Dinamica: "sem tint ativo" (multiplicar
por branco nao muda nada) -- o valor pra QUALQUER fase sem miniatura
cacheada (todo o repositorio curado hoje)."""

REACTIVE_BACKGROUND_LOOKAHEAD_SECONDS = 0.5
REACTIVE_BACKGROUND_MAX_COUNT = 6
"""Fundo Reativo (Juice Visual): a intensidade do visualizer de fundo
vem de quantos EVENTOS (`ComposedGame.hit_times`) caem nos proximos
`REACTIVE_BACKGROUND_LOOKAHEAD_SECONDS` -- o jogo "sabe" que o som vai
estourar antes mesmo de tocar, ja que o beatmap inteiro esta na memoria
desde a composicao. `REACTIVE_BACKGROUND_MAX_COUNT` satura a 1.0
(intensidade maxima) -- alem disso vira ruido visual, nao informacao."""

ANNOUNCER_COMBO_THRESHOLD = 100
"""Meta-Jogo -- Announcer: `SFX_ANNOUNCER_COMBO` toca ao CRUZAR um
multiplo deste valor (`combo_count // ANNOUNCER_COMBO_THRESHOLD` antes/
depois do frame, MESMO criterio de tier-crossing ja usado pela UI Bump --
nunca `% == 0`, pra um combo perfurante que soma varios de uma vez nao
pular por cima do marco exato sem tocar nada)."""
_ANNOUNCER_RANK_TIERS = ("S", "SS")
"""Ranks que disparam `SFX_ANNOUNCER_RANK` na tela de Resultados."""


def compute_duck_multiplier(
    duck_timer_seconds: float, duck_duration_seconds: float, duck_volume_fraction: float
) -> float:
    """Audio Ducking: fracao MULTIPLICATIVA do volume da faixa (1.0 =
    normal). `duck_timer_seconds` (contagem regressiva, MESMO idioma dos
    outros timers do jogo) em `duck_duration_seconds`: `duck_volume_fraction`
    (MINIMO) no instante do erro, subindo linearmente ate `1.0` conforme
    o timer esgota. Fora da janela de ducking (`duck_timer_seconds <= 0`),
    e sempre `1.0` -- um no-op transparente. Pura e sem estado, testavel
    sem `HertzGameLoop`/audio real."""
    if duck_timer_seconds <= 0.0 or duck_duration_seconds <= 0.0:
        return 1.0
    recovered_fraction = 1.0 - (duck_timer_seconds / duck_duration_seconds)
    return duck_volume_fraction + (1.0 - duck_volume_fraction) * recovered_fraction

MODIFIER_SCORE_BONUS = {
    "roleta_russa": 0.30,
    "orbital_eclipses": 0.20,
    "twin_threats": 0.20,
    "boomerang": 0.20,
    "corrupcao": 0.15,
    "orbital_shields": 0.15,
    "overload": 0.15,
    "vision_tunnel": 0.15,
    "bombs": 0.15,
    "polarity": 0.10,
    "holds": 0.10,
    "telegraph_rings": 0.0,
    "heal": -0.05,
}
"""Meta-Jogo -- Multiplicador de Pontuacao (tela de Pre-Voo): bonus
FRACIONARIO por modifier ligado, somado a 1.0. Modifiers mais cruéis
(Eclipses, Gemeos, Overload, Colapso de Visao, Bombas) valem mais --
incentiva o jogador a ligar as mecanicas dificeis pra tentar um Rank SS
com pontuacao maior. "roleta_russa" (1 de vida, Game Over no primeiro
erro) e' o MAIOR bonus do catalogo -- o risco mais alto tambem. "heal"
reduz levemente (ajuda o jogador, entao vale menos); "telegraph_rings" e
puramente decorativo (0). Modifiers ausentes daqui (ex.: nenhum -- todo
modifier do catalogo tem uma entrada) valem 0 por seguranca
(`dict.get(m, 0.0)`)."""

PRACTICE_MODE_SCORE_PENALTY = 0.5
"""Meta-Jogo: Modo Treino ("Facil / Dano Reduzido") custa -50% na
pontuacao -- ele já reduz densidade E remove risco de vida, um desafio
bem menor merece uma pontuacao bem menor."""

MIN_SCORE_MULTIPLIER = 0.1
"""Piso do multiplicador -- nunca deixa a pontuacao cair a zero/negativa
mesmo empilhando Modo Treino com poucos modifiers."""


def compute_score_multiplier(active_modifiers, practice_mode: bool) -> float:
    """Meta-Jogo -- Multiplicador de Pontuacao: pura e sem estado,
    testavel sem `HertzGameLoop`. Chamada tanto para a PREVIA ao vivo na
    tela de Pre-Voo (`HertzGameLoop._current_score_multiplier`) quanto
    para o valor final aplicado na composicao (`HertzConfig.
    score_multiplier`, resolvido em `_compose_stage`) -- a MESMA formula
    em ambos os lugares, nunca calculada duas vezes de jeitos diferentes."""
    multiplier = 1.0 + sum(MODIFIER_SCORE_BONUS.get(m, 0.0) for m in active_modifiers)
    if practice_mode:
        multiplier -= PRACTICE_MODE_SCORE_PENALTY
    return max(MIN_SCORE_MULTIPLIER, multiplier)


GAME_MODE_ROW = "game_mode"
"""Sentinela: SEMPRE a PRIMEIRA linha do menu de opcoes do seletor de
minigame (`modifier_rows_for_game_mode`) -- linha de MULTIPLA ESCOLHA
(A/D alternam Defensor/Arcade 4K), nao um modifier booleano. Nao e uma
string de `HertzConfig.active_modifiers` de verdade (nunca aparece
dentro de `chosen_modifiers(...)`), so um marcador de linha consumido
por `_advance_menu_options`/`hb_pygame_renderer._draw_overlay` -- os
dois precisam concordar no MESMO literal (`hb_pygame_renderer.py` nao
importa este modulo pra evitar dependencia invertida adapter->loop, so
duplica a string com um comentario cruzado)."""

HEAVY_MECHANIC_ROW = "heavy_mechanic"
"""Sentinela: SEMPRE a SEGUNDA linha -- outra de MULTIPLA ESCOLHA (A/D
alternam `HEAVY_MECHANIC_VALUES_BY_GAME_MODE[game_mode]`). Substitui os
antigos checkboxes independentes "polarity"/"holds": as duas mecanicas
sao MUTUAMENTE EXCLUSIVAS (reusam o mesmo `threat_type` "pesada" com
significados incompativeis -- Hold-Start vs Parry -- e o
`JudgmentSystem` checa Hold ANTES de Parry, entao os dois ligados ao
mesmo tempo fariam toda pesada virar Hold silenciosamente, nunca Parry)
-- uma multipla escolha de 3 valores torna a exclusividade estrutural
(nunca dá pra escolher os dois), em vez de dois booleanos com logica de
"desliga o outro" escondida."""

START_ROW = "start"
"""Sentinela: SEMPRE a ULTIMA linha -- o botao de ACAO "Iniciar Fase".
So inicia a fase (`_start_stage`) quando ESPACO/ENTER e pressionado com
o cursor EXATAMENTE aqui -- em qualquer outra linha, ESPACO/ENTER agem
sobre AQUELA linha (liga/desliga um modifier booleano; nas linhas de
multipla escolha, ESPACO/ENTER nao fazem nada, so A/D alteram o valor)."""

DEFENDER_MODIFIER_ROWS = (
    "telegraph_rings",
    "orbital_shields",
    "twin_threats",
    "orbital_eclipses",
    "overload",
    "boomerang",
    "corrupcao",
    "roleta_russa",
    "phalanx",
    "focus_beam",
    "radial_slash",
)
LANES_MODIFIER_ROWS = ("corrupcao", "roleta_russa")
"""Linhas de modifier BOOLEANO (checkbox) mostradas por `game_mode`,
ENTRE `HEAVY_MECHANIC_ROW` e `START_ROW` -- "holds"/"polarity" NAO
aparecem aqui (viraram a multipla escolha `HEAVY_MECHANIC_ROW`).
"vision_tunnel", "bombs" e "heal" ficam de fora: so fazem algo
visivel em cima de dado especifico de fase CURADA (eventos
`modchart_events`; ameacas desses tipos no beatmap) que uma musica do
jogador nunca tem (`music_library.py` sempre cria
`StageDef(modchart_events=())` e o mapeador offline nunca emite
`rhythm_threat_bomb`/`rhythm_threat_heal`) -- ligar so o modifier seria
um checkbox que nao muda NADA na tela. "roleta_russa" (Meta-Jogo) e' a
excecao: nao depende de nenhum dado de fase, so forca `max_health=1` na
composicao (ver `_compose_stage`) -- funciona identico nos 2 modos,
entao e' a UNICA linha booleana que o Arcade 4K tem hoje."""

HEAVY_MECHANIC_VALUES_BY_GAME_MODE = {
    "defender": ("none", "polarity", "holds"),
    "lanes": ("none", "holds"),
}
"""Valores ciclaveis (A/D) de `HEAVY_MECHANIC_ROW` por `game_mode` --
"polarity" so existe no Defensor (Arcade 4K nunca teve a mecanica)."""

_HEAVY_MECHANIC_DISPLAY_ORDER = ("none", "polarity", "holds")
"""Ordem FIXA de ciclagem (independente do `game_mode` atual) -- usada
por `_cycle_heavy_mechanic` pra sempre andar na mesma direcao logica
(Nenhuma -> Polaridade -> Holds -> Nenhuma), mesmo quando o subconjunto
valido do modo atual pula "polarity" (Arcade 4K)."""


def modifier_rows_for_game_mode(game_mode: str) -> Tuple[str, ...]:
    """Linhas do menu de opcoes pro `game_mode` dado: SEMPRE
    `GAME_MODE_ROW`, `HEAVY_MECHANIC_ROW`, os modifiers booleanos
    daquele modo, e por fim `START_ROW`."""
    rows = LANES_MODIFIER_ROWS if game_mode == "lanes" else DEFENDER_MODIFIER_ROWS
    return (GAME_MODE_ROW, HEAVY_MECHANIC_ROW) + rows + (START_ROW,)


def carousel_neighbor_window(entry_stage_ids: Tuple[str, ...], position: int) -> Tuple[Optional[str], ...]:
    """Carrossel Horizontal: janela de ate 5 `stage_id`s ao REDOR de
    `position` (o do meio e' sempre o foco) -- PURA, sem estado,
    testavel isolada. `half_window` (`min(2, (len-1)//2)`) ENCOLHE em
    catalogos pequenos especificamente pra NUNCA repetir a MESMA musica
    duas vezes por causa do wraparound (ex.: 4 entradas com
    half_window=2 mostrariam a oposta duas vezes, uma de cada lado --
    `(4-1)//2 == 1` evita exatamente esse caso). Tupla vazia se
    `entry_stage_ids` estiver vazia (visao sem nenhuma musica)."""
    count = len(entry_stage_ids)
    if count == 0:
        return ()
    half_window = min(2, (count - 1) // 2)
    return tuple(entry_stage_ids[(position + offset) % count] for offset in range(-half_window, half_window + 1))


class HertzGameLoop(GameLoop):
    """
    `GameLoop` da engine estendido com a maquina de estados da partida --
    O Novo Fluxo de Menus (Experiencia Arcade):

        TITLE -> (confirmar) -> HUB -> CAMPANHA/FREE PLAY -> CAROUSEL
        CAROUSEL -> (confirmar) -> PREFLIGHT -> (START) -> PLAYING <-> PAUSED
        HUB -> IMPORTAR MUSICA -> DOWNLOAD_HUB (CTRL+V -> Previa -> ENTER
                                   confirma -> Download -> HUB, Free Play
                                   na musica nova)
        HUB -> ARQUIVOS -> VAULT (so-leitura)
        HUB -> CALIBRACAO -> CALIBRATION (metronomo + tecla no tempo)
        PLAYING -> vida zerada -> GAME_OVER -> (R) repete / (M) HUB
        PLAYING -> fase limpa  -> RESULTS  -> (ENTER) proxima fase /
                                              (R) repete / (M) HUB

    Papel arquitetural: o fluxo NAO vive em nenhum `ISystem` -- sistemas
    julgam UMA fase em andamento; trocar/reiniciar fase e recomposicao
    (fase de carregamento, onde alocar e permitido). Cada
    `_start_stage` recompoe o `World` inteiro via `compose_world` (pools
    novas, `GameState` zerado, cursor do spawner em 0) e reinicia a
    faixa do zero -- nenhum estado de partida anterior sobrevive por
    acidente.

    PAUSA SEM DRIFT: pausar congela a musica (`pause_track`, quando o
    backend oferece -- `pygame.mixer.music.pause` congela `get_pos`).
    Como TODOS os sistemas ritmicos leem exclusivamente o `IAudioClock`,
    o gameplay inteiro congela em sincronia; ao retomar, nada precisa
    ser re-calibrado. `world.step` simplesmente nao e chamado enquanto
    pausado/menu/telas finais -- mas o frame continua sendo renderizado
    (arena visivel ao fundo dos overlays).

    Os overlays (title/hub/carousel/preflight/vault/calibration/
    paused/game_over/results) sao desenhados pelo adapter concreto via
    `set_overlay` (superficies pre-renderizadas na composicao); com um
    renderer sem esse metodo (ex.: `NullRenderer` nos testes headless),
    o fluxo roda identico, apenas sem apresentacao.
    """

    def __init__(
        self,
        base_config: HertzConfig,
        stages: Tuple[StageDef, ...],
        renderer: IRenderer,
        input_provider: IInputProvider,
        audio_engine: IAudioEngine,
        audio_clock: IAudioClock,
        title_track_path: Optional[str] = None,
        calibration_track_path: Optional[str] = None,
        player_progress_path: str = PLAYER_PROGRESS_PATH,
        player_stats_path: str = PLAYER_STATS_PATH,
        user_settings_path: str = USER_SETTINGS_PATH,
        palette_id: str = DEFAULT_PALETTE_ID,
        music_dir: str = USER_MUSIC_DIR,
        beatmap_dir: str = USER_BEATMAP_DIR,
        clipboard_reader: Callable[[], str] = read_system_clipboard,
        preview_fetcher: Callable[..., Dict] = fetch_youtube_preview,
        song_downloader: Callable[..., Tuple[str, Tuple[StageDef, ...]]] = download_and_analyze_youtube_song,
        session_log=None,
    ) -> None:
        """Compoe a fase 0 imediatamente (sem tocar musica) para que a
        Tela de Titulo ja tenha uma arena renderizavel ao fundo.
        `title_track_path`/`calibration_track_path` (opcionais -- `None`
        e um no-op gracioso, usado pelos testes headless) sao faixas
        JA GARANTIDAS em disco por `RhythmCompositionRoot.build()`.
        `player_progress_path`/`player_stats_path`/`user_settings_path`
        (default os saves reais do jogador) existem para os testes
        isolarem em `tmp_path` -- sem isso, qualquer teste que completa
        uma fase OU calibra a latencia (Calibracao dedicada) escreveria
        nos saves de VERDADE do jogo. `palette_id` (Meta-Jogo -- Paletas
        Cosmeticas) e' a escolha JA RESOLVIDA pelo `RhythmCompositionRoot.
        build()` a partir de `user_settings.load_user_palette_id` -- as
        cores em si ja vem prontas em `base_config.threat_blue_rgb`/
        `threat_pink_rgb`, este parametro so serve para o Vault
        mostrar/ciclar QUAL id esta selecionado. `music_dir`/`beatmap_dir`
        (default os caminhos reais de `musicas/`) e `clipboard_reader`/
        `preview_fetcher`/`song_downloader` (default a leitura REAL do
        clipboard/`youtube_import.fetch_youtube_preview`/
        `youtube_import.download_and_analyze_youtube_song`) existem pro
        Pipeline de Importacao Direta (FLOW_DOWNLOAD_HUB) -- testes
        isolam em `tmp_path` e injetam FAKEs, nunca tocando o clipboard,
        a rede ou `yt-dlp` de verdade."""
        self._base_config = base_config
        self._stages = stages
        self._audio_clock = audio_clock
        self._input_provider = input_provider  # tambem setado por GameLoop.__init__
        self._audio_engine = audio_engine  # idem -- precisa existir ANTES de _compose_stage(0) abaixo
        self._renderer = renderer  # idem -- Estetica Reativa (palette/fundo) tambem le o renderer na composicao
        self._title_track_path = title_track_path
        self._calibration_track_path = calibration_track_path
        self._music_dir = music_dir
        self._beatmap_dir = beatmap_dir
        self._clipboard_reader = clipboard_reader
        self._preview_fetcher = preview_fetcher
        self._song_downloader = song_downloader
        # Pipeline de Importacao Direta (FLOW_DOWNLOAD_HUB): UMA thread
        # de background PERSISTENTE (iniciada sob demanda, nunca no
        # construtor -- nao vale gastar uma thread ociosa se o jogador
        # nunca abrir essa tela) consome requisicoes desta fila e
        # devolve status/resultados pela fila de resultado.
        self._download_worker_thread: Optional[threading.Thread] = None
        self._download_request_queue: "queue.Queue" = queue.Queue()
        self._download_result_queue: "queue.Queue" = queue.Queue()
        self._download_stage = _DOWNLOAD_STAGE_WAITING
        self._download_preview: Optional[Dict] = None
        self._download_error_message: Optional[str] = None
        self._download_new_stage_id: Optional[str] = None
        self._loaded_stage = 0
        self._flow = FLOW_TITLE
        self._results_grace = 0.0
        self._notice_key: Optional[str] = None
        self._notice_timer = 0.0
        self._chosen_game_mode: dict = {}  # fase selectable_mode -> "defender"/"lanes"
        self._chosen_heavy_mechanic: dict = {}  # fase selectable_mode -> "none"/"polarity"/"holds"
        self._chosen_modifiers: dict = {}  # fase selectable_mode -> frozenset dos modifiers booleanos ligados
        self._menu_cursor_index: dict = {}  # fase selectable_mode -> indice da linha em foco no Pre-Voo
        self._practice_mode: dict = {}  # fase selectable_mode -> Modo Treino ligado?
        self._preflight_b_side_chosen: dict = {}  # fase curada com b_side_name -> Lado B escolhido?
        self._ironman_active = False  # Progressao de Campanha -- Ironman: gauntlet em andamento?
        self._ironman_queue: tuple = ()  # indices (em `self._stages`) ainda por jogar no gauntlet
        self._ironman_total = 0  # tamanho FIXO do gauntlet atual, pro aviso "FASE N/M"
        self._ironman_stage_number = 0  # posicao ATUAL (1-based) dentro do gauntlet
        self._ironman_carried_health: Optional[int] = None  # vida da fase anterior, carregada pra proxima

        # Rogue-lite Endgame: `_rogue_run` e a MESMA instancia de
        # `RogueRunState` injetada em `GameState.rogue_run` a cada
        # `_compose_stage` (nunca uma copia -- ver `RogueRunState`),
        # `None` fora de uma corrida. `_rogue_rng` e proprio (nao o
        # modulo `random` global usado pelo Camera Shake) para que os
        # testes possam substitui-lo por um `random.Random(seed)`
        # determinista sem afetar mais nada.
        self._rogue_run: Optional[RogueRunState] = None
        self._rogue_rng = random.Random()
        self._rogue_map_choices: tuple = ()  # ((indice, modifiers), (indice, modifiers)) do Mapa atual
        self._rogue_map_cursor = 0
        self._rogue_map_active_modifiers: tuple = ()  # modifiers FORCADOS da opcao escolhida, ver `_compose_stage`
        self._rogue_reward_choices: tuple = ()  # (perk_id, perk_id) da tela de Recompensa atual
        self._rogue_reward_cursor = 0

        self._composed: Optional[ComposedGame] = None
        self._was_in_flow = False
        self._was_frozen = False
        self._last_miss_count_seen = 0  # Audio Ducking: baseline pra detectar um NOVO miss/dano
        # Diagnostico por Secao: baseline PROPRIO, deliberadamente separado
        # do baseline do Ducking -- duas features lendo/escrevendo o mesmo
        # contador viram bug quando uma delas mudar de ponto no frame.
        self._last_miss_count_for_sections = 0
        self._section_windows: tuple = ()
        self._section_miss_counts: dict = {}
        # Erro por Secao gravado: um `ouroboros.bootstrap.session_log.SessionLog`
        # (ou `None` = nao grava, o padrao dos testes). Uma linha "secao" no
        # fim de cada secao da musica e uma "fase_fim" no fim da fase.
        self._session_log = session_log
        self._stage_log_open = False
        self._log_section_cursor = 0
        self._log_miss_base = 0
        self._log_misfire_base = 0
        self._duck_timer_seconds = 0.0
        self._last_announcer_combo_tier = 0  # Announcer: baseline do cruzamento de ANNOUNCER_COMBO_THRESHOLD
        self._results_rank = "-"  # Meta-Jogo -- Rank: calculado ao entrar em FLOW_RESULTS
        self._results_histogram = ()  # Acessibilidade -- Histograma: idem, calculado 1x em FLOW_RESULTS
        self._results_latency_suggestion: Optional[float] = None  # latencia NOVA proposta (s), idem
        self._player_progress_path = player_progress_path
        self._player_progress = load_progress(player_progress_path)  # lido 1x, atualizado in-memory
        self._player_stats_path = player_stats_path
        self._player_stats = load_stats(player_stats_path)  # Meta-Jogo -- Estatisticas Globais, idem
        self._session_playtime_seconds = 0.0  # tempo desta tentativa, zerado a cada RESULTS/GAME_OVER
        self._user_settings_path = user_settings_path
        self._palette_id = palette_id if palette_id in PALETTE_CATALOG else DEFAULT_PALETTE_ID

        # Developer Tools (Cheats): flags de SESSAO (sobrevivem a troca
        # de `GameState` entre fases, ao contrario de `GameState.bot_mode`
        # em si, recriado do zero a cada `_compose_stage`).
        self._dev_mode = False
        """Gate MESTRE dos 3 cheats (F12/F9/CTRL+SHIFT+DEL) -- liga/
        desliga ao completar `_DEV_MODE_SEQUENCE` (`_advance_dev_mode_code`).
        Enquanto `False`, os 3 cheats nao fazem NADA (nem checam a
        propria tecla)."""
        self._dev_mode_code_progress = 0  # posicao atual dentro de `_DEV_MODE_SEQUENCE`
        self._bot_mode_enabled = False
        """Auto-Play (Modo Deus): ligado/desligado por F12 em
        `FLOW_PREFLIGHT` (`_advance_preflight`, SO' com `_dev_mode`
        ligado); copiado pra `GameState.bot_mode` no instante exato de
        `_start_stage`, ja que aquele objeto e' recriado a cada fase e
        nao sobrevive sozinho."""
        self._debug_unlock_all = False
        """Unlock All: liga permanentemente pelo resto da sessao ao
        pressionar F9 com `_dev_mode` ligado (`_activate_unlock_all_cheat`)
        -- consultado por `is_campaign_entry_locked` (fonte unica ja
        usada tanto pelo aviso "FASE TRANCADA" do Carrossel quanto pelo
        guard de confirmar em `_advance_carousel`), NUNCA em `GameState`
        (o travamento de campanha e' um conceito do `HertzGameLoop`/
        `player_progress`, sem nenhuma relacao com o placar de uma
        fase)."""

        # O Novo Fluxo de Menus (Experiencia Arcade)
        self._hub_cursor = 0
        self._carousel_category: Optional[str] = None  # um `campaign_id` (ex. "defender_core") ou "free_play"
        self._carousel_index_by_category: dict = {}  # visao -> posicao lembrada (criada sob demanda)
        # Carrossel Horizontal -- Audio Preview: cursor "repousando" na
        # musica em foco por `carousel_preview_hover_seconds` antes do
        # preview comecar (ver `_sync_carousel_preview`).
        self._carousel_hover_stage_id: Optional[str] = None
        self._carousel_hover_seconds: float = 0.0
        self._carousel_preview_stage_id: Optional[str] = None
        self._preflight_stage_index: Optional[int] = None
        self._calibration_taps: list = []
        self._calibration_last_offset_seconds: Optional[float] = None

        composed = self._compose_stage(0)
        super().__init__(
            composed.world,
            renderer,
            input_provider,
            audio_engine,
            target_fps=base_config.target_fps,
        )
        self._apply_playfield()
        self._enter_title()

    @property
    def flow(self) -> str:
        """Estado atual do fluxo de partida (telemetria/testes)."""
        return self._flow

    @property
    def composed(self) -> ComposedGame:
        """Composicao da fase atualmente carregada."""
        return self._composed

    @property
    def loaded_stage(self) -> int:
        """Indice da fase atualmente composta/carregada."""
        return self._loaded_stage

    @property
    def hub_cursor(self) -> int:
        """Categoria em foco no HUB principal (indice em `hub_categories()`)."""
        return self._hub_cursor

    def defender_cleared(self) -> bool:
        """A primeira campanha (o Defensor, `campaign_ids()[0]`) foi
        vencida: a ULTIMA fase dela esta no progresso salvo. Unlock All
        (F9 no modo de desenvolvedor) conta como vencida, e um jogo sem
        campanha nenhuma nao tem o que vencer (nada fica escondido)."""
        if self._debug_unlock_all:
            return True
        ids = self.campaign_ids()
        if not ids:
            return True
        entries = self.campaign_entries_for(ids[0])
        return bool(entries) and entries[-1][1].stage_id in self._player_progress

    def hub_categories(self) -> Tuple[str, ...]:
        """As categorias VISIVEIS do HUB agora, na ordem de
        `HUB_CATEGORIES` (ver "Menu que cresce" la)."""
        endgame = self.defender_cleared()
        public = is_public_build()
        return tuple(
            category for category in HUB_CATEGORIES
            if (endgame or category not in HUB_ENDGAME_CATEGORIES)
            and not (public and category == "download_music")
        )

    @property
    def carousel_category(self) -> Optional[str]:
        """Visao do Carrossel ATUAL: um `campaign_id` (ex.
        "defender_core"/"arcade_matrix") ou o sentinela "free_play", ou
        `None` fora do Carrossel. Alternada por `cycle_view_next`/
        `cycle_view_prev` (TAB/Q/E) sem precisar voltar ao HUB."""
        return self._carousel_category

    # -- carga/troca de fase (fase de carregamento: alocacao permitida) --

    def chosen_game_mode(self, stage_index: int) -> str:
        """Modo (Defensor/Arcade 4K) escolhido no menu pra uma fase
        `selectable_mode` (as musicas do jogador); fases curadas usam o
        modo dos `overrides` do `stages.json`. Default "defender"."""
        return self._chosen_game_mode.get(stage_index, "defender")

    def chosen_heavy_mechanic(self, stage_index: int) -> str:
        """Valor ATUAL da multipla escolha `HEAVY_MECHANIC_ROW":
        "none"/"polarity"/"holds". Default "none" -- nenhuma mecanica
        pesada ligada."""
        return self._chosen_heavy_mechanic.get(stage_index, "none")

    def chosen_modifiers(self, stage_index: int) -> frozenset:
        """`active_modifiers` efetivos pro seletor de minigame: os
        modifiers booleanos marcados MAIS o que `chosen_heavy_mechanic`
        resolver (se nao for "none") -- a leitura publica ja funde os 2,
        `_compose_stage` nao precisa saber que "polarity"/"holds" vem de
        uma multipla escolha em vez de um checkbox independente."""
        modifiers = set(self._chosen_modifiers.get(stage_index, frozenset()))
        heavy_mechanic = self.chosen_heavy_mechanic(stage_index)
        if heavy_mechanic != "none":
            modifiers.add(heavy_mechanic)
        return frozenset(modifiers)

    def modifier_rows(self, stage_index: int) -> Tuple[str, ...]:
        """Linhas do menu de opcoes pro `game_mode` ATUAL dessa fase
        (muda se o jogador alternar Defensor/Arcade 4K)."""
        return modifier_rows_for_game_mode(self.chosen_game_mode(stage_index))

    def menu_cursor_index(self, stage_index: int) -> int:
        """Indice da linha em foco no menu de opcoes (0 =
        `GAME_MODE_ROW`), sempre dentro dos limites da lista ATUAL de
        linhas (que pode ter menos linhas no Arcade 4K que no Defensor)
        -- o `% len(rows)` AQUI e a unica reenquadracao necessaria, ja
        que so e possivel trocar de `game_mode` com o cursor JA em
        `GAME_MODE_ROW` (indice 0, presente em qualquer lista)."""
        rows = self.modifier_rows(stage_index)
        return self._menu_cursor_index.get(stage_index, 0) % len(rows)

    def _cycle_game_mode(self, stage_index: int, direction: int) -> None:
        """A/D na linha `GAME_MODE_ROW`: alterna Defensor<->Arcade 4K.
        Se a mecanica pesada escolhida deixar de existir no modo novo
        (ex.: "polarity" nao existe no Arcade 4K), reseta pra "none" --
        nunca deixa `chosen_heavy_mechanic` num valor invalido pro modo
        atual."""
        modes = ("defender", "lanes")
        current = modes.index(self.chosen_game_mode(stage_index))
        new_mode = modes[(current + direction) % len(modes)]
        self._chosen_game_mode[stage_index] = new_mode
        if self.chosen_heavy_mechanic(stage_index) not in HEAVY_MECHANIC_VALUES_BY_GAME_MODE[new_mode]:
            self._chosen_heavy_mechanic[stage_index] = "none"

    def _cycle_heavy_mechanic(self, stage_index: int, direction: int) -> None:
        """A/D na linha `HEAVY_MECHANIC_ROW`: percorre so os valores
        validos pro `game_mode` ATUAL (`_HEAVY_MECHANIC_DISPLAY_ORDER`
        filtrada), entao "polarity" nunca aparece ciclando no Arcade
        4K."""
        stage_index_mode = self.chosen_game_mode(stage_index)
        order = [v for v in _HEAVY_MECHANIC_DISPLAY_ORDER if v in HEAVY_MECHANIC_VALUES_BY_GAME_MODE[stage_index_mode]]
        current = self.chosen_heavy_mechanic(stage_index)
        if current not in order:
            current = order[0]
        index = order.index(current)
        self._chosen_heavy_mechanic[stage_index] = order[(index + direction) % len(order)]

    def _toggle_modifier(self, stage_index: int, modifier_name: str) -> None:
        """Liga/desliga UM modifier booleano (nunca "polarity"/"holds",
        que agora sao a multipla escolha `HEAVY_MECHANIC_ROW` -- ver
        `_cycle_heavy_mechanic`)."""
        current = set(self._chosen_modifiers.get(stage_index, frozenset()))
        if modifier_name in current:
            current.discard(modifier_name)
        else:
            current.add(modifier_name)
        self._chosen_modifiers[stage_index] = frozenset(current)

    def practice_mode_on(self, stage_index: int) -> bool:
        """Modo Treino ligado para uma fase `selectable_mode` (musicas
        do jogador) -- densidade de onsets reduzida e sem dano de vida.
        Fases curadas do repositorio nunca tem Modo Treino (so a fase
        escolhida no menu, tecla T)."""
        return self._practice_mode.get(stage_index, False)

    def b_side_chosen(self, stage_index: int) -> bool:
        """Progressao de Campanha -- Lado B/Remix: True so se a fase
        `stage_index` tem `StageDef.b_side_name` E o jogador alternou
        A/D no Pre-Voo pra ele (default False -- toda fase comeca no
        Modo Normal, mesmo tendo Lado B disponivel)."""
        stage = self._stages[stage_index]
        if stage.b_side_name is None:
            return False
        return self._preflight_b_side_chosen.get(stage_index, False)

    @property
    def ironman_active(self) -> bool:
        """Progressao de Campanha -- Ironman: True enquanto um gauntlet
        estiver em andamento (entre `_start_ironman_run` e a fila se
        esvaziar ou o jogador voltar ao HUB)."""
        return self._ironman_active

    def ironman_progress(self) -> Tuple[int, int]:
        """`(fase_atual, total)` (1-based) do gauntlet Ironman em
        andamento -- `(0, 0)` fora dele."""
        if not self._ironman_active:
            return (0, 0)
        return (self._ironman_stage_number, self._ironman_total)

    def _compose_stage(self, stage_index: int) -> ComposedGame:
        """Recompoe o `World` inteiro para a fase `stage_index` e garante
        que a faixa exista (re-sintese deterministica se necessario)."""
        stage = self._stages[stage_index]
        stage_config = resolve_stage_config(self._base_config, stage)
        if stage.selectable_mode:
            # Rogue-lite Endgame: a musica sorteada no Mapa usa o
            # modifier FORCADO (`_rogue_map_active_modifiers`), nunca
            # `chosen_modifiers` -- essa mesma musica pode ter modifiers
            # DIFERENTES ligados no menu normal de Free Play/Pre-Voo, e
            # gravar no dict compartilhado por `stage_index` vazaria o
            # modifier forcado pra fora da corrida (o jogador veria
            # "wormholes" ainda ligado ao jogar a musica normalmente
            # depois).
            active_modifiers = (
                self._rogue_map_active_modifiers if self._rogue_run is not None
                else tuple(self.chosen_modifiers(stage_index))
            )
            stage_config = dataclasses.replace(
                stage_config,
                practice_mode=self._practice_mode.get(stage_index, False),
                game_mode=self.chosen_game_mode(stage_index),
                active_modifiers=active_modifiers,
            )
        elif self.b_side_chosen(stage_index):
            # Progressao de Campanha -- Lado B/Remix: SUBSTITUI overrides/
            # active_modifiers por completo (mesma disciplina de
            # `resolve_stage_config`, nunca mesclado com o Modo Normal).
            stage_config = dataclasses.replace(
                stage_config,
                active_modifiers=stage.b_side_active_modifiers,
                **stage.b_side_overrides,
            )
        # Meta-Jogo -- Multiplicador de Pontuacao: resolvido AQUI, depois
        # que `active_modifiers`/`practice_mode` ja estao no valor FINAL
        # (curada ou escolhida no Pre-Voo) -- a MESMA formula da previa
        # ao vivo (`_current_score_multiplier`), nunca calculada por
        # acerto em tempo real (so uma vez, na composicao). "roleta_russa"
        # forca 1 de vida MAXIMA aqui -- nenhum sistema novo precisa saber
        # do modifier, MISS ja custa exatamente 1 de vida nos 2 modos.
        max_health = 1 if "roleta_russa" in stage_config.active_modifiers else stage_config.max_health
        stage_config = dataclasses.replace(
            stage_config,
            max_health=max_health,
            score_multiplier=compute_score_multiplier(
                frozenset(stage_config.active_modifiers), stage_config.practice_mode
            ),
        )
        # Rogue-lite Endgame -- Perks: resolvidos AQUI (uma unica vez,
        # na composicao) em multiplicadores/limiares PRIMITIVOS -- o
        # `JudgmentSystem` nunca sabe que "Perks"/"Rogue-lite" existem,
        # so recebe `perfect_window_seconds`/`vampirism_combo_threshold`
        # ja prontos (Zero-GC: nenhuma checagem de string sobrevive ate
        # o loop de gameplay). Mesmo criterio do bloco "roleta_russa"
        # logo acima -- um `dataclasses.replace` a mais sobre o
        # `stage_config` ja quase final.
        if self._rogue_run is not None:
            perks = self._rogue_run.perks
            perfect_window = stage_config.perfect_window_seconds
            if PERK_PERFECT_WINDOW_MULTIPLIER in perks:
                multiplier = ROGUE_PERK_CATALOG[PERK_PERFECT_WINDOW_MULTIPLIER]["perfect_window_multiplier"]
                perfect_window = perfect_window * multiplier
            vampirism_threshold = (
                ROGUE_PERK_CATALOG[PERK_VAMPIRISM_THRESHOLD]["vampirism_combo_threshold"]
                if PERK_VAMPIRISM_THRESHOLD in perks else 0
            )
            stage_config = dataclasses.replace(
                stage_config,
                perfect_window_seconds=perfect_window,
                vampirism_combo_threshold=vampirism_threshold,
                vampirism_max_health=stage_config.max_health,
            )
        if stage.track_path:
            # Escala de Tempo: `stage_config.track_path` ja e o caminho da
            # variante (`resolve_stage_config`), e a spec vai com o BPM
            # escalado -- as duas taxas coexistem em disco.
            ensure_track(
                stage_config.track_path,
                scaled_synth_spec(stage.synth, stage_config.playback_rate),
            )

        # Estetica Reativa -- Paleta Dinamica/Fundo Imersivo: resolvidos
        # ANTES de compor. `renderer` pode nao existir ainda na 1a
        # chamada (dentro de `__init__`, ANTES de `super().__init__`
        # guardar `self._renderer`) -- `getattr` com default cobre isso,
        # mesmo criterio ja usado por `_apply_playfield`.
        renderer = getattr(self, "_renderer", None)
        palette_rgb = _NEUTRAL_PALETTE_RGB
        neutral_digit_texture_base = TEX_DIGIT_BASE
        if renderer is not None and hasattr(renderer, "thumbnail_average_color"):
            cached_rgb = renderer.thumbnail_average_color(stage.stage_id)
            if cached_rgb != _NEUTRAL_PALETTE_RGB:
                palette_rgb = cached_rgb
                neutral_digit_texture_base = TEX_DIGIT_PALETTE_BASE
                if hasattr(renderer, "apply_palette_tint"):
                    renderer.apply_palette_tint(palette_rgb)
            elif hasattr(renderer, "clear_palette_tint"):
                renderer.clear_palette_tint()
        if renderer is not None and hasattr(renderer, "set_background_image"):
            background = (
                renderer.thumbnail_background(stage.stage_id)
                if hasattr(renderer, "thumbnail_background") else None
            )
            renderer.set_background_image(background)

        # Eventos de Gameplay via Capitulos do YouTube: `StageDef.chapters`
        # (metadata.json) viram eventos de Modchart SINTETICOS (funcao
        # pura, `modchart.chapters_to_modchart_events`) e se juntam aos
        # `modchart_events` normais da fase -- fases sem `chapters`
        # (todo o repositorio curado hoje) nao ganham nada extra aqui.
        modchart_events = stage.modchart_events + chapters_to_modchart_events(
            stage.chapters,
            self._base_config.chapter_event_keywords,
            stage_config.game_mode,
            self._base_config.arena_warp_shake_px,
        )

        composed = compose_world(
            stage_config,
            self._input_provider,
            self._audio_clock,
            tutorial_steps=stage.tutorial_steps,
            stage_ordinal=stage_index,
            audio_engine=self._audio_engine,
            modchart_events=modchart_events,
            palette_rgb=palette_rgb,
            neutral_digit_texture_base=neutral_digit_texture_base,
        )
        self._composed = composed
        self._stage_config = stage_config
        self._loaded_stage = stage_index
        self._world = composed.world  # GameLoop renderiza sempre o world da fase carregada
        return composed

    def _apply_playfield(self) -> None:
        """Sincroniza a decoracao de arena do renderer com o MODO da fase
        carregada (no-op com renderer sem suporte, ex. NullRenderer)."""
        renderer = getattr(self, "_renderer", None)
        if renderer is None or not hasattr(renderer, "set_playfield"):
            return
        config = self._stage_config
        mode = config.game_mode
        if mode == "defender":
            center_x, center_y = config.center_xy
            renderer.set_playfield(
                "radial",
                center_x=center_x,
                center_y=center_y,
                spawn_radius=config.spawn_radius,
                judgment_radius=config.core_half_extent
                + config.threat_half_extents.get("rhythm_threat_basic", 10.0),
                width=config.window_width,
                height=config.window_height,
            )
        elif mode == "lanes":
            renderer.set_playfield(
                "lanes",
                lane_xs=lane_center_positions(config).tolist(),
                lane_half_width=config.lane_spacing * 0.42,
                judgment_y=config.window_height - config.judgment_line_offset,
                width=config.window_width,
                height=config.window_height,
            )
        else:
            renderer.set_playfield(None)

    def _sync_defender_playfield(self) -> None:
        """Colapso de Visao (Defensor, "vision_tunnel"): mantem o campo
        de luz desenhado (`renderer.set_playfield("radial", ...,
        tunnel_radius=...)`) em sincronia com `GameState.tunnel_radius`
        -- sem isso, o overlay ficaria parado no raio ORIGINAL enquanto
        o Colapso ja encolheu o campo de verdade. `judgment_radius`
        continua publicado aqui tambem por conveniencia (identico ao
        valor FIXO desde a composicao -- ver `GameState.
        current_judgment_radius`, que nenhum sistema muta mais). Mesma
        familia de `_sync_lane_playfield` (Modcharts do Arcade 4K).
        No-op fora do Defensor ou com um renderer sem suporte a
        playfield."""
        if self._composed is None or self._stage_config.game_mode != "defender":
            return
        renderer = getattr(self, "_renderer", None)
        if renderer is None or not hasattr(renderer, "set_playfield"):
            return
        config = self._stage_config
        center_x, center_y = config.center_xy
        renderer.set_playfield(
            "radial",
            center_x=center_x,
            center_y=center_y,
            spawn_radius=config.spawn_radius,
            judgment_radius=self._composed.game_state.current_judgment_radius,
            tunnel_radius=self._composed.game_state.tunnel_radius,
            width=config.window_width,
            height=config.window_height,
        )

    def _sync_lane_playfield(self) -> None:
        """Modcharts (Arcade 4K): mantem a decoracao de fundo das
        colunas (`renderer.set_playfield("lanes", ...)`) em sincronia
        com a posicao ATUAL calculada pelo `LaneChoreographySystem`
        (Swap com Lerp + Pistas Dinamicas) e, no eixo Y, pelo
        `ReverseScrollSystem` (Inversao de Gravidade) -- sem isso, a
        decoracao de fundo ficaria parada enquanto notas/receptores se
        movem por cima dela. No-op fora do modo Arcade 4K ou com um
        renderer sem suporte a playfield (ex. NullRenderer)."""
        if self._composed is None or self._stage_config.game_mode != "lanes":
            return
        choreography = self._composed.lane_choreography_system
        renderer = getattr(self, "_renderer", None)
        if choreography is None or renderer is None or not hasattr(renderer, "set_playfield"):
            return
        config = self._stage_config
        geometry_y = self._composed.lane_geometry_y
        judgment_y = (
            float(geometry_y[1]) if geometry_y is not None
            else config.window_height - config.judgment_line_offset
        )
        renderer.set_playfield(
            "lanes",
            lane_xs=choreography.current_lane_xs.tolist(),
            lane_half_width=config.lane_spacing * 0.42,
            judgment_y=judgment_y,
            width=config.window_width,
            height=config.window_height,
        )

    def _flow_base_volume(self) -> float:
        """Volume 'normal' da faixa fora do Flow State: um pouco abaixo
        do maximo, para que a entrada no Flow tenha um SWELL real ate
        1.0 (ver `HBPygameAudioEngine.set_track_volume`)."""
        return max(0.0, 1.0 - self._stage_config.flow_volume_boost)

    def _start_stage(self, stage_index: int) -> None:
        """Recompoe a fase e inicia a musica do zero -> PLAYING."""
        self._finish_stage_log("abandonada", complete=False)  # retry no meio da fase
        self._compose_stage(stage_index)
        # Developer Tools -- Auto-Play: `GameState` acabou de ser
        # recriado do zero por `_compose_stage` -- copia o TOGGLE de
        # sessao (F12 em Preflight) pra cada fase nova, ja que o objeto
        # em si nao sobrevive sozinho de uma fase pra outra.
        self._composed.game_state.bot_mode = self._bot_mode_enabled
        # Rogue-lite Endgame: injeta a MESMA instancia de `RogueRunState`
        # (nunca uma copia -- ver docstring de `GameState.rogue_run`) e
        # clampa a vida carregada ao teto da fase nova, mesmo criterio
        # ja usado pela vida carregada do Ironman logo abaixo em
        # `_start_ironman_next_stage`.
        if self._rogue_run is not None:
            self._composed.game_state.rogue_run = self._rogue_run
            self._composed.game_state.health = min(
                self._rogue_run.health, self._composed.game_state.health
            )
        self._apply_playfield()
        stage = self._stages[stage_index]
        if stage.track_path:
            # Crossfading Vocal (opt-in por `karaoke_sync`): quando ha
            # stems, o INSTRUMENTAL vai pra `music` (que segue sendo a
            # unica fonte do IAudioClock -- gameplay/pausa/calibracao
            # intactos) e a MELODIA vai pra um canal Sound a parte, cujo
            # volume abaixa quando o combo cai. Sem stems (musica do
            # jogador, faixa sem melodia), toca a mixagem completa como
            # sempre.
            stage_config = self._stage_config
            track_to_play = stage_config.track_path
            stems = None
            if stage_config.karaoke_sync:
                stems = ensure_stem_tracks(
                    stage_config.track_path,
                    scaled_synth_spec(stage.synth, stage_config.playback_rate),
                )
            if stems is not None and hasattr(self._audio_engine, "load_vocal_layer"):
                track_to_play = stems[STEM_INSTRUMENTAL]
                self._audio_engine.load_vocal_layer(stems[STEM_LEAD])
            elif hasattr(self._audio_engine, "stop_vocal_layer"):
                self._audio_engine.stop_vocal_layer()
            self._audio_engine.load_track(stage.stage_id, track_to_play)
            # Treino por Secao: comeca a musica no inicio da secao pedida
            # (0.0 = fase inteira). O relogio de audio ja sabe compensar o
            # offset (`_set_start_offset`), entao o julgamento segue lendo
            # instantes ABSOLUTOS da faixa -- nada a reindexar.
            self._audio_engine.play_track(
                stage.stage_id,
                start_offset_seconds=stage_config.practice_section_start_seconds,
            )
            if stems is not None and hasattr(self._audio_engine, "start_vocal_layer"):
                # imediatamente depois do instrumental: qualquer trabalho
                # entre as 2 chamadas vira deriva audivel entre as camadas
                self._audio_engine.start_vocal_layer()
        self._was_in_flow = False
        # Audio Ducking: fase nova, GameState.miss_count novo -- nunca
        # carrega um "erro" da fase ANTERIOR para a de agora (o valor
        # real e recalculado no proximo `_sync_track_volume`, chamado
        # ainda neste mesmo frame).
        self._last_miss_count_seen = 0
        # Diagnostico por Secao: janelas da faixa DESTA fase (ja escaladas
        # pela taxa, senao as fronteiras nao casariam com o audio) e
        # contagem zerada -- nunca carrega os misses da fase anterior.
        self._section_windows = tuple(
            (name, start, end)
            for name, start, end, _raw in section_time_windows(
                scaled_synth_spec(stage.synth, self._stage_config.playback_rate) or {}
            )
        )
        self._section_miss_counts = {name: 0 for name, _s, _e in self._section_windows}
        self._last_miss_count_for_sections = 0
        self._open_stage_log(stage)
        self._duck_timer_seconds = 0.0
        self._last_announcer_combo_tier = 0
        if hasattr(self._renderer, "reset_ghost_trail"):
            self._renderer.reset_ghost_trail()
        if hasattr(self._renderer, "set_flow_mode"):
            self._renderer.set_flow_mode(False)
        self._flow = FLOW_PLAYING
        self._results_grace = 0.0

    def start_stage(self, stage_index: int) -> None:
        """Entrada publica: pula direto pra `stage_index` (usada pelo
        atalho de CLI `--stage`), sem passar por Titulo/HUB/Carrossel/
        Pre-Voo."""
        self._start_stage(stage_index % len(self._stages))

    def _start_ironman_run(self) -> None:
        """Progressao de Campanha -- Ironman: enfileira TODAS as fases
        curadas da Campanha (`campaign_entries`), exceto o tutorial
        (`StageDef.tutorial_steps` nao-vazio -- didatico, nao faz parte
        do desafio) e inicia a primeira, pulando Carrossel/Pre-Voo por
        completo ("sem menu" entre fases e' o proprio ponto do
        gauntlet). Vida comeca cheia SO na primeira fase
        (`_ironman_carried_health = None`); as seguintes carregam a
        vida da anterior (ver `_start_ironman_next_stage`)."""
        self._ironman_queue = tuple(
            i for i, stage in self.campaign_entries() if not stage.tutorial_steps
        )
        self._ironman_total = len(self._ironman_queue)
        self._ironman_stage_number = 0
        self._ironman_active = True
        self._ironman_carried_health = None
        self._start_ironman_next_stage()

    def _start_ironman_next_stage(self) -> None:
        """Consome a proxima fase da fila e a inicia. Fila vazia =
        gauntlet inteiro vencido -> HUB. A vida CARREGADA (se houver)
        so e clampada ao `max_health` da fase nova -- nunca restaurada
        ao maximo, e' exatamente a ausencia de "cura entre fases" que
        define o Ironman; uma fase com teto MENOR (ex.: Roleta Russa)
        ainda assim nunca deixa a vida acima do proprio teto."""
        if not self._ironman_queue:
            self._ironman_active = False
            self._flow = FLOW_HUB
            return
        stage_index = self._ironman_queue[0]
        self._ironman_queue = self._ironman_queue[1:]
        self._ironman_stage_number += 1
        self._start_stage(stage_index)
        if self._ironman_carried_health is not None:
            self._composed.game_state.health = min(
                self._ironman_carried_health, self._composed.game_state.health
            )
        self._notice_key = f"ironman_progress_{self._ironman_stage_number}"
        self._notice_timer = _NOTICE_SECONDS

    @property
    def rogue_run_active(self) -> bool:
        """Rogue-lite Endgame: True enquanto uma corrida estiver em
        andamento (entre `_start_rogue_run` e uma derrota/saida pro
        HUB)."""
        return self._rogue_run is not None

    def rogue_run_state(self) -> Optional[RogueRunState]:
        """A `RogueRunState` da corrida atual, ou `None` fora dela --
        usado pelo renderer pra mostrar vida/nivel/Perks acumulados nas
        telas de Mapa/Recompensa."""
        return self._rogue_run

    def rogue_map_choices(self) -> tuple:
        """`((indice_original, modifiers), (indice_original, modifiers))`
        das 2 opcoes de musica do Mapa ATUAL -- `()` fora do Mapa."""
        return self._rogue_map_choices

    def rogue_reward_choices(self) -> tuple:
        """`(perk_id, perk_id)` das 2 opcoes de Perk da tela de
        Recompensa ATUAL -- `()` fora dela."""
        return self._rogue_reward_choices

    def _start_rogue_run(self) -> None:
        """Rogue-lite Endgame: comeca uma corrida NOVA (vida cheia,
        nenhum Perk, nivel 1) e vai direto pro Mapa -- pula Carrossel/
        Pre-Voo por completo, mesmo espirito "sem menu convencional
        entre fases" do Ironman."""
        self._rogue_run = RogueRunState(health=self._base_config.max_health)
        self._roll_rogue_map()
        self._flow = FLOW_ROGUELITE_MAP

    def _roll_rogue_map(self) -> None:
        """Sorteia as 2 opcoes de musica (jogador) do Mapa, cada uma com
        UM modifier de Mind Games distinto forcado -- ver
        `hertzbeats.rogue_lite.roll_map_choices`."""
        self._rogue_map_choices = roll_map_choices(self.free_play_entries(), self._rogue_rng)
        self._rogue_map_cursor = 0

    def _advance_roguelite_map(self) -> None:
        """Esquerda/Direita alterna entre as 2 opcoes; confirmar guarda o
        modifier sorteado em `_rogue_map_active_modifiers` (lido por
        `_compose_stage`, NUNCA `_chosen_modifiers` -- ver o comentario
        la, vazaria pro menu normal de Free Play) e comeca a fase
        direto, sem passar por Pre-Voo. Sair cancela a corrida inteira
        -- mesmo criterio de `_advance_paused` cancelar o Ironman."""
        inp = self._input_provider
        if not self._rogue_map_choices:
            if inp.is_action_pressed("pause") or inp.is_action_pressed("to_menu"):
                self._rogue_run = None
                self._flow = FLOW_HUB
            return
        if inp.is_action_pressed("menu_left") or inp.is_action_pressed("menu_right"):
            self._rogue_map_cursor = 1 - self._rogue_map_cursor
        if inp.is_action_pressed("confirm") or inp.is_action_pressed("fire"):
            stage_index, forced_modifiers = self._rogue_map_choices[self._rogue_map_cursor]
            self._rogue_map_active_modifiers = forced_modifiers
            self._start_stage(stage_index)
        elif inp.is_action_pressed("pause") or inp.is_action_pressed("to_menu"):
            self._rogue_run = None
            self._flow = FLOW_HUB

    def _advance_roguelite_reward(self) -> None:
        """Esquerda/Direita alterna entre os 2 Perks sorteados; confirmar
        o adiciona a `RogueRunState.perks` (uniao -- Perks nunca somem),
        sobe `stage_level` e volta pro Mapa com um novo sorteio. Sair
        encerra a corrida (o Perk desta vitoria fica perdido -- mesma
        disciplina de "sem cura/recompensa de graca" do Ironman)."""
        inp = self._input_provider
        if not self._rogue_reward_choices:
            if inp.is_action_pressed("pause") or inp.is_action_pressed("to_menu"):
                self._rogue_run = None
                self._flow = FLOW_HUB
            return
        if inp.is_action_pressed("menu_left") or inp.is_action_pressed("menu_right"):
            self._rogue_reward_cursor = 1 - self._rogue_reward_cursor
        if inp.is_action_pressed("confirm") or inp.is_action_pressed("fire"):
            perk_id = self._rogue_reward_choices[self._rogue_reward_cursor]
            self._rogue_run.perks = self._rogue_run.perks | frozenset({perk_id})
            self._rogue_run.stage_level += 1
            self._roll_rogue_map()
            self._flow = FLOW_ROGUELITE_MAP
        elif inp.is_action_pressed("pause") or inp.is_action_pressed("to_menu"):
            self._rogue_run = None
            self._flow = FLOW_HUB

    def _stop_music(self) -> None:
        self._finish_stage_log("abandonada", complete=False)  # sair pro menu no meio da fase
        stage = self._stages[self._loaded_stage]
        if stage.track_path:
            self._audio_engine.stop_track(stage.stage_id)

    def _pause_music(self) -> None:
        # pause_track/resume_track agora sao da IAudioEngine (engine M2): congelam a faixa E o relogio.
        self._audio_engine.pause_track(self._stages[self._loaded_stage].stage_id)
        if hasattr(self._audio_engine, "pause_vocal_layer"):
            self._audio_engine.pause_vocal_layer(True)

    def _resume_music(self) -> None:
        self._audio_engine.resume_track(self._stages[self._loaded_stage].stage_id)
        if hasattr(self._audio_engine, "pause_vocal_layer"):
            self._audio_engine.pause_vocal_layer(False)

    # -- maquina de estados por frame ------------------------------------

    def _adjust_latency(self, direction: int) -> None:
        """Calibracao AO VIVO da latencia de audio (teclas +/-): se as
        ameacas parecem chegar ANTES do som, aumente; DEPOIS, diminua.
        O novo valor vale imediatamente (spawner/julgamento leem o
        relogio compensado) e e persistido ao sair do jogo."""
        current = self._audio_clock.get_output_latency_seconds()
        new_value = current + direction * _LATENCY_STEP_SECONDS
        new_value = min(max(round(new_value, 2), 0.0), _LATENCY_MAX_SECONDS)
        self._audio_clock.calibrate_latency(new_value)
        self._notice_key = f"latency_{int(round(new_value * 100))}"
        self._notice_timer = _NOTICE_SECONDS

    def _handle_latency_keys(self) -> None:
        inp = self._input_provider
        if inp.is_action_pressed("latency_up"):
            self._adjust_latency(+1)
        if inp.is_action_pressed("latency_down"):
            self._adjust_latency(-1)

    def advance_frame(self, delta_time: float) -> None:
        """Um frame do fluxo: trata as acoes de meta-jogo do estado atual
        e, apenas em PLAYING, avanca a simulacao (`world.step`).

        Developer Tools: o gate mestre (`_advance_dev_mode_code`) e' o
        UNICO checado fora de PLAYING/PAUSED tambem (ver docstring de
        `_DEV_MODE_SEQUENCE`); os 3 cheats (`_advance_dev_mode_cheats`)
        rodam em QUALQUER estado, sem excecao -- ACHADO REAL (usuario
        reportou "as teclas nao funcionam"): F12/CTRL+SHIFT+DEL viviam
        escondidos dentro de `_advance_preflight`/`_advance_hub`/
        `_advance_vault`, cada um so' reagindo NAQUELA tela especifica
        (F12 exigia estar EXATAMENTE em `FLOW_PREFLIGHT`, o wipe exigia
        HUB/Vault) -- testar de qualquer OUTRA tela parecia "quebrado"
        mesmo com o gate ligado. Centralizado aqui, igual F9 sempre foi,
        pra nenhum dos 3 depender de estar na tela "certa"."""
        if self._notice_timer > 0.0:
            self._notice_timer -= delta_time
        if self._flow not in (FLOW_PLAYING, FLOW_PAUSED):
            self._advance_dev_mode_code(self._input_provider)
        if self._dev_mode:
            self._advance_dev_mode_cheats(self._input_provider)
        if self._flow in (FLOW_PLAYING, FLOW_PAUSED):
            self._handle_latency_keys()
        self._sync_carousel_preview(delta_time)
        if self._flow == FLOW_TITLE:
            self._advance_title()
        elif self._flow == FLOW_HUB:
            self._advance_hub()
        elif self._flow == FLOW_CAROUSEL:
            self._advance_carousel()
        elif self._flow == FLOW_DOWNLOAD_HUB:
            self._advance_download_hub()
        elif self._flow == FLOW_PREFLIGHT:
            self._advance_preflight()
        elif self._flow == FLOW_VAULT:
            self._advance_vault()
        elif self._flow == FLOW_CALIBRATION:
            self._advance_calibration()
        elif self._flow == FLOW_PLAYING:
            self._advance_playing(delta_time)
        elif self._flow == FLOW_PAUSED:
            self._advance_paused()
        elif self._flow == FLOW_GAME_OVER:
            self._advance_game_over()
        elif self._flow == FLOW_RESULTS:
            self._advance_results()
        elif self._flow == FLOW_ROGUELITE_MAP:
            self._advance_roguelite_map()
        elif self._flow == FLOW_ROGUELITE_REWARD:
            self._advance_roguelite_reward()

    # -- Tela de Titulo ---------------------------------------------------

    def _enter_title(self) -> None:
        """Titulo pulsando com `beat_phase` + BGM em loop (faixa JA
        garantida por `RhythmCompositionRoot.build()`, opcional -- `None`
        e um no-op gracioso, o caso comum dos testes headless)."""
        self._flow = FLOW_TITLE
        if self._title_track_path and hasattr(self._audio_engine, "load_track"):
            self._audio_engine.load_track("title", self._title_track_path)
            self._audio_engine.play_track("title", loop=True)

    def _advance_title(self) -> None:
        inp = self._input_provider
        if inp.is_action_pressed("confirm") or inp.is_action_pressed("fire"):
            if self._title_track_path and hasattr(self._audio_engine, "stop_track"):
                self._audio_engine.stop_track("title")
            self._flow = FLOW_HUB
        elif inp.is_action_pressed("pause"):
            self.stop()  # ESC na Tela de Titulo encerra o jogo (e a tela mais externa)

    # -- Developer Tools (Cheats) -----------------------------------------

    def _advance_dev_mode_code(self, inp: IInputProvider) -> None:
        """Gate MESTRE dos 3 cheats: buffer invisivel de 8 posicoes
        escutando `_DEV_MODE_SEQUENCE`. Qualquer acao de menu ERRADA
        reinicia o progresso do zero -- exceto quando a propria tecla
        errada JA e' o 1o passo certo, caso em que o progresso reinicia
        A PARTIR dali em vez de exigir soltar tudo primeiro (mesma
        tolerancia de implementacoes classicas de codigo secreto). Ao
        completar, ALTERNA `_dev_mode` (liga E desliga -- ao contrario
        do Unlock All, que so' liga) e dispara o flash visual de
        confirmacao (`_notice_key`, `_CHEAT_FLASH_SECONDS`)."""
        pressed = [
            action for action in ("menu_up", "menu_down", "menu_left", "menu_right")
            if inp.is_action_pressed(action)
        ]
        if not pressed:
            return
        expected = _DEV_MODE_SEQUENCE[self._dev_mode_code_progress]
        if expected in pressed:
            self._dev_mode_code_progress += 1
            if self._dev_mode_code_progress == len(_DEV_MODE_SEQUENCE):
                self._dev_mode = not self._dev_mode
                self._dev_mode_code_progress = 0
                self._notice_key = "dev_mode_on_notice" if self._dev_mode else "dev_mode_off_notice"
                self._notice_timer = _CHEAT_FLASH_SECONDS
        else:
            self._dev_mode_code_progress = 1 if pressed[0] == _DEV_MODE_SEQUENCE[0] else 0

    def _advance_dev_mode_cheats(self, inp: IInputProvider) -> None:
        """Os 3 cheats, checados em QUALQUER tela/estado (chamado so'
        quando `_dev_mode` ja esta ligado) -- nenhum deles exige estar
        numa tela especifica. F12 aplica `_bot_mode_enabled` IMEDIATAMENTE
        no `GameState` ja composto (se houver um carregado), alem de
        guardar o toggle de sessao pro PROXIMO `_start_stage` -- assim
        ligar/desligar o Auto-Play funciona na hora mesmo se o jogador
        estiver DENTRO de uma fase em andamento (pausada ou nao), sem
        precisar reiniciar a fase pra ver efeito."""
        if inp.is_action_pressed("cheat_unlock_all"):
            self._activate_unlock_all_cheat()
        if inp.is_action_pressed("toggle_bot_mode"):
            self._bot_mode_enabled = not self._bot_mode_enabled
            if self._composed is not None:
                self._composed.game_state.bot_mode = self._bot_mode_enabled
        if inp.is_action_pressed("wipe_save"):
            self._reset_player_progress()

    def _activate_unlock_all_cheat(self) -> None:
        """F9 (SO' com `_dev_mode` ligado): desbloqueia toda a Campanha
        permanentemente pelo RESTO da sessao (ver `_debug_unlock_all`),
        com o MESMO flash visual de confirmacao dos outros cheats + o
        chime ja existente (`SFX_UNLOCK_ALL`)."""
        self._debug_unlock_all = True
        self._notice_key = "cheat_unlock_all_notice"
        self._notice_timer = _CHEAT_FLASH_SECONDS
        self._audio_engine.play_one_shot(SFX_UNLOCK_ALL, 0.8)

    # -- HUB Principal ------------------------------------------------------

    def _advance_hub(self) -> None:
        inp = self._input_provider
        categories = self.hub_categories()
        # A lista pode ter encolhido (Reset de Save no modo de dev): o
        # cursor nunca aponta pra fora dela.
        self._hub_cursor %= len(categories)
        if inp.is_action_pressed("menu_down"):
            self._hub_cursor = (self._hub_cursor + 1) % len(categories)
        if inp.is_action_pressed("menu_up"):
            self._hub_cursor = (self._hub_cursor - 1) % len(categories)

        if inp.is_action_pressed("confirm") or inp.is_action_pressed("fire"):
            category = categories[self._hub_cursor]
            if category == "campaign":
                # entra na PRIMEIRA campanha (ordem de `stages.json`) --
                # de dentro do Carrossel, TAB/Q-E ja alcancam as demais
                # sem precisar voltar aqui (ver `_advance_carousel`).
                ids = self.campaign_ids()
                self._enter_carousel(ids[0] if ids else "free_play")
            elif category == "free_play":
                self._enter_carousel("free_play")
            elif category == "vault":
                self._flow = FLOW_VAULT
            elif category == "calibration":
                self._enter_calibration()
            elif category == "ironman":
                self._start_ironman_run()
            elif category == "roguelite":
                self._start_rogue_run()
            elif category == "download_music":
                self._enter_download_hub()
        elif inp.is_action_pressed("pause"):
            self._enter_title()  # ESC no HUB volta pra Tela de Titulo (nunca encerra o jogo daqui)

    def _reset_player_progress(self) -> None:
        """Developer Tools -- Reset de Save (Wipe): CTRL+SHIFT+DEL no HUB
        ou no Vault, SO' com `_dev_mode` ligado, apaga `player_progress.json`
        do disco (`delete_progress`, cross-platform via `pathlib`) e zera
        o cache em-memoria na MESMA chamada -- sem isso,
        `self._player_progress` continuaria com o conteudo antigo ate o
        proximo restart do jogo, mesmo com o arquivo ja apagado. NAO
        mexe em `player_lifetime_stats.json`/`user_settings.json`
        (Estatisticas Globais/paleta escolhida sobrevivem ao reset -- so'
        o progresso de fases/musicas e' o "save" aqui). Flash visual de
        confirmacao (`_notice_key`, `_CHEAT_FLASH_SECONDS`) + SFX de
        explosao/erro (`SFX_BOMB`, ja existente -- nenhum som novo
        precisou ser sintetizado so' pra isso)."""
        delete_progress(self._player_progress_path)
        self._player_progress = {}
        self._notice_key = "cheat_wipe_save_notice"
        self._notice_timer = _CHEAT_FLASH_SECONDS
        self._audio_engine.play_one_shot(SFX_BOMB, 0.9)

    # -- Carrossel de Musicas ------------------------------------------------

    def _enter_carousel(self, category: str) -> None:
        """Entra no Carrossel numa VISAO especifica (`campaign_id` ou
        "free_play") -- ponto UNICO onde a Estetica Reativa pre-cacheia
        miniatura/fundo/paleta de TODO o catalogo (`cache_carousel_visuals`,
        so fases com `StageDef.thumbnail_path` custam algo), UMA vez ao
        entrar, nunca por frame; ciclar visoes com Q/E/TAB dentro do
        Carrossel (`_cycle_carousel_view`) NAO re-executa isso, o
        catalogo inteiro ja foi cacheado aqui."""
        self._carousel_category = category
        self._flow = FLOW_CAROUSEL
        if hasattr(self._renderer, "cache_carousel_visuals"):
            self._renderer.cache_carousel_visuals(
                self._stages, darken_fraction=self._base_config.carousel_background_darken_fraction
            )

    def campaign_ids(self) -> Tuple[str, ...]:
        """Ids de campanha distintos entre as fases curadas de
        `self._stages`, na ordem de primeira aparicao (`stages.
        campaign_ids`, fonte unica compartilhada com a pre-renderizacao
        de texturas em `texture_bank.py`)."""
        return campaign_ids(self._stages)

    def carousel_views(self) -> Tuple[str, ...]:
        """Todas as visoes que `cycle_view_next`/`cycle_view_prev`
        (TAB/Q/E) alcancam dentro do Carrossel: cada campanha (na ordem
        de `campaign_ids()`) mais o sentinela "free_play" por ultimo
        (musicas do jogador -- sempre uma visao disponivel, mesmo
        vazia)."""
        return self.campaign_ids() + ("free_play",)

    def campaign_entries(self):
        """Lista `(indice_original, StageDef)` de TODAS as fases
        CURADAS (`not selectable_mode`), na mesma ordem de
        `self._stages`, cruzando QUALQUER `campaign_id` -- usado por
        quem precisa da Campanha inteira de uma vez (ex.: o gauntlet
        Ironman). O Carrossel usa `campaign_entries_for` (uma campanha
        por vez); os dois nunca divergem porque ambos so filtram
        `self._stages`, nunca mantem uma copia paralela."""
        return [(i, s) for i, s in enumerate(self._stages) if not s.selectable_mode]

    def campaign_entries_for(self, campaign_id: str):
        """Lista `(indice_original, StageDef)` das fases CURADAS de UMA
        campanha especifica, na mesma ordem de `self._stages` -- a ordem
        em que aparecem em `stages.json` E a ordem de progressao
        DAQUELA campanha (cada campanha progride de forma independente,
        ver `is_campaign_entry_locked`)."""
        return [
            (i, s) for i, s in enumerate(self._stages)
            if not s.selectable_mode and s.campaign_id == campaign_id
        ]

    def free_play_entries(self):
        """Lista `(indice_original, StageDef)` das musicas do jogador
        (`selectable_mode`)."""
        return [(i, s) for i, s in enumerate(self._stages) if s.selectable_mode]

    def carousel_entries(self):
        """Entradas da VISAO atual do Carrossel (`self._carousel_category`
        -- um `campaign_id` ou o sentinela "free_play")."""
        if self._carousel_category == "free_play":
            return self.free_play_entries()
        return self.campaign_entries_for(self._carousel_category)

    def carousel_index(self) -> int:
        """Posicao em foco DENTRO da lista filtrada da visao atual
        (nao um indice de `self._stages`)."""
        return self._carousel_index_by_category.get(self._carousel_category, 0)

    def carousel_focused_stage_index(self) -> Optional[int]:
        """Indice ORIGINAL em `self._stages` da entrada em foco no
        Carrossel, ou `None` se a visao estiver vazia (ex.: nenhuma
        musica ainda em `musicas/`)."""
        entries = self.carousel_entries()
        if not entries:
            return None
        return entries[self.carousel_index() % len(entries)][0]

    def is_campaign_entry_locked(self, campaign_id: str, position: int) -> bool:
        """Progressao de UMA campanha: a fase curada na posicao
        `position` (dentro da lista SO daquela campanha) fica trancada
        ate a ANTERIOR (na MESMA campanha) ter sido vencida ao menos uma
        vez (`stage_id in player_progress`) -- a PRIMEIRA posicao de
        CADA campanha nunca tranca (progressoes independentes: comecar
        o Arcade nao exige terminar o Defensor antes).

        Developer Tools -- Unlock All: `_debug_unlock_all` (F9, com
        `_dev_mode` ligado -- ver `_activate_unlock_all_cheat`) faz TUDO
        destrancar -- fonte UNICA lida tanto pelo aviso "FASE TRANCADA"
        do Carrossel quanto pelo guard de confirmar em
        `_advance_carousel`, entao os 2 lugares nunca divergem."""
        if self._debug_unlock_all:
            return False
        if position <= 0:
            return False
        entries = self.campaign_entries_for(campaign_id)
        previous_stage_id = entries[position - 1][1].stage_id
        return previous_stage_id not in self._player_progress

    def _cycle_carousel_view(self, direction: int) -> None:
        """TAB/Q-E no Carrossel: alterna `self._carousel_category` entre
        `carousel_views()` (cada campanha + Free Play), enrolando nas
        duas pontas -- a posicao lembrada de CADA visao (`_carousel_index_by_category`)
        e' preservada entre trocas, nunca reiniciada."""
        views = self.carousel_views()
        if not views:
            return
        current = views.index(self._carousel_category) if self._carousel_category in views else 0
        self._carousel_category = views[(current + direction) % len(views)]

    def _advance_carousel(self) -> None:
        inp = self._input_provider
        if inp.is_action_pressed("cycle_view_next"):
            self._cycle_carousel_view(+1)
        elif inp.is_action_pressed("cycle_view_prev"):
            self._cycle_carousel_view(-1)

        entries = self.carousel_entries()
        if not entries:
            if inp.is_action_pressed("pause"):
                self._flow = FLOW_HUB
            return

        index = self.carousel_index() % len(entries)
        if inp.is_action_pressed("menu_down"):
            index = (index + 1) % len(entries)
        if inp.is_action_pressed("menu_up"):
            index = (index - 1) % len(entries)
        self._carousel_index_by_category[self._carousel_category] = index

        if inp.is_action_pressed("confirm") or inp.is_action_pressed("fire"):
            if self._carousel_category != "free_play" and self.is_campaign_entry_locked(
                self._carousel_category, index
            ):
                self._notice_key = "stage_locked"
                self._notice_timer = _NOTICE_SECONDS
            else:
                original_index, _stage = entries[index]
                self._preflight_stage_index = original_index
                self._flow = FLOW_PREFLIGHT
        elif inp.is_action_pressed("pause"):
            self._flow = FLOW_HUB

    # -- Pipeline de Importacao Direta (FLOW_DOWNLOAD_HUB) -------------------
    #
    # Tela DEDICADA (substitui o antigo Ctrl+V escondido dentro do
    # Carrossel, fragil pra navegacao -- o jogador nao sabia que aquele
    # atalho existia nem via feedback claro de progresso/erro). Fluxo
    # em 2 ETAPAS: Previa (so metadados+miniatura, nunca audio) exige
    # confirmacao explicita (ENTER) antes do Download de verdade
    # (audio+beatmap) comecar -- colar uma URL errada nunca desperdica
    # uma chamada de rede pesada.

    def _enter_download_hub(self) -> None:
        """HUB -> `[ IMPORTAR MUSICA ]` -> `FLOW_DOWNLOAD_HUB`: sempre
        comeca limpo (WAITING), mesmo se a ultima visita terminou em
        sucesso/erro."""
        self._flow = FLOW_DOWNLOAD_HUB
        self._reset_download_hub_state()

    def _reset_download_hub_state(self) -> None:
        self._download_stage = _DOWNLOAD_STAGE_WAITING
        self._download_preview = None
        self._download_error_message = None
        self._download_new_stage_id = None
        if hasattr(self._renderer, "clear_download_preview"):
            self._renderer.clear_download_preview()

    def _advance_download_hub(self) -> None:
        """Maquina de sub-estados de UMA UNICA tela -- so WAITING/
        PREVIEW_READY(cancelar)/SUCCESS/ERROR respondem a input;
        FETCHING_PREVIEW/DOWNLOADING sao NAO-cancelaveis (a thread de
        background continua rodando de qualquer forma)."""
        self._poll_download_worker()
        inp = self._input_provider
        stage = self._download_stage

        if stage == _DOWNLOAD_STAGE_WAITING:
            if inp.is_action_pressed("paste"):
                self._try_paste_youtube_url()
            elif inp.is_action_pressed("pause"):
                self._flow = FLOW_HUB
        elif stage == _DOWNLOAD_STAGE_PREVIEW_READY:
            if inp.is_action_pressed("confirm") or inp.is_action_pressed("fire"):
                self._confirm_download()
            elif inp.is_action_pressed("pause"):
                self._cancel_preview()
        elif stage == _DOWNLOAD_STAGE_SUCCESS:
            if inp.is_action_pressed("confirm") or inp.is_action_pressed("fire"):
                self._go_to_new_song_in_carousel()
            elif inp.is_action_pressed("pause"):
                self._flow = FLOW_HUB
        elif stage == _DOWNLOAD_STAGE_ERROR:
            if inp.is_action_pressed("confirm") or inp.is_action_pressed("fire") or inp.is_action_pressed("pause"):
                self._download_stage = _DOWNLOAD_STAGE_WAITING
                self._download_error_message = None

    def _try_paste_youtube_url(self) -> None:
        """CTRL+V em WAITING: valida com REGEX (`extract_youtube_url`,
        PURA) ANTES de cogitar qualquer thread -- uma URL invalida vira
        so' um aviso transitorio (`_notice_key`, mesmo mecanismo de
        `stage_locked`), nunca aciona I/O de rede. Uma URL valida tambem
        publica o link colado pro renderer (`set_download_pasted_url`,
        conteudo DINAMICO, UMA vez aqui -- nunca por frame) -- confirmacao
        visual do que foi colado, visivel durante toda a Previa/Download/
        Sucesso/Erro, pra navegacao mais clara sobre qual link esta em
        andamento."""
        text = self._clipboard_reader()
        url = extract_youtube_url(text)
        if url is None:
            self._notice_key = "invalid_url_notice"
            self._notice_timer = _NOTICE_SECONDS
            return
        self._download_stage = _DOWNLOAD_STAGE_FETCHING_PREVIEW
        if hasattr(self._renderer, "set_download_pasted_url"):
            self._renderer.set_download_pasted_url(url)
        self._enqueue_download_request(("preview", url))

    def _confirm_download(self) -> None:
        """ENTER na Previa: manda a ETAPA 2 (Download de verdade) pra
        fila da thread -- `self._download_preview` (guardado quando a
        Previa chegou) carrega tudo que a etapa 2 precisa (URL, pasta
        ja criada, video_id), nenhuma nova chamada de rede duplicada."""
        self._download_stage = _DOWNLOAD_STAGE_DOWNLOADING
        self._enqueue_download_request(("download", self._download_preview))

    def _cancel_preview(self) -> None:
        """ESC na Previa: descarta a pasta parcial (so tem a miniatura
        da Previa, nunca audio) e volta pra WAITING, pronto pra outra
        URL -- "cancelar" fica DENTRO da tela, nunca kicks o jogador
        pro HUB (so ESC em WAITING faz isso)."""
        if self._download_preview is not None:
            shutil.rmtree(Path(self._download_preview["preview_folder"]), ignore_errors=True)
        self._reset_download_hub_state()

    def _go_to_new_song_in_carousel(self) -> None:
        """Tela de Sucesso, ENTER: sai de `FLOW_DOWNLOAD_HUB` e ja
        aponta o Carrossel (Free Play) pra musica recem-importada --
        "instantaneo" do ponto de vista do jogador (o catalogo ja foi
        mesclado em `_apply_download_success`, no exato instante em que
        o resultado chegou -- esta funcao so' NAVEGA)."""
        self._enter_carousel("free_play")
        if self._download_new_stage_id is not None:
            for position, (_original_index, stage) in enumerate(self.free_play_entries()):
                if stage.stage_id == self._download_new_stage_id:
                    self._carousel_index_by_category["free_play"] = position
                    break

    def _ensure_download_worker_started(self) -> None:
        """Inicia a thread de background PERSISTENTE sob demanda -- SO'
        quando a 1a requisicao chega, nunca no construtor (nao vale
        gastar uma thread ociosa se o jogador nunca abrir esta tela).
        UMA so' thread pro jogo inteiro: se a anterior ainda estiver
        viva (nunca deveria, ja que so enfileiramos DEPOIS de receber o
        resultado da requisicao anterior), reusa em vez de duplicar."""
        if self._download_worker_thread is None or not self._download_worker_thread.is_alive():
            self._download_worker_thread = threading.Thread(
                target=self._download_worker_loop, daemon=True,
            )
            self._download_worker_thread.start()

    def _enqueue_download_request(self, request: Tuple[str, object]) -> None:
        self._ensure_download_worker_started()
        self._download_request_queue.put(request)

    def _download_worker_loop(self) -> None:
        """Corpo da thread de background PERSISTENTE -- consome
        requisicoes de `self._download_request_queue` (bloqueante,
        custo ZERO enquanto ociosa) e devolve status/resultados por
        `self._download_result_queue`. NUNCA toca pygame/Surface aqui
        (regra de thread-safety do SDL) -- so' dicts simples pela fila."""
        while True:
            kind, payload = self._download_request_queue.get()
            if kind == "preview":
                self._run_preview_request(payload)
            elif kind == "download":
                self._run_download_request(payload)

    def _run_preview_request(self, url: str) -> None:
        """ETAPA 1 (Previa) dentro da thread -- qualquer excecao
        (`yt-dlp`/rede/JSON invalido) vira `{"status": "error"}` na
        fila, NUNCA derruba a thread (ela precisa continuar viva pra
        aceitar a proxima requisicao)."""
        try:
            preview = self._preview_fetcher(url, music_dir=self._music_dir)
            self._download_result_queue.put({"status": "preview_ready", "preview": preview})
        except Exception as exc:  # noqa: BLE001 -- qualquer falha vira mensagem, nunca derruba a thread
            self._download_result_queue.put({"status": "error", "msg": str(exc)})

    def _run_download_request(self, preview: Dict) -> None:
        """ETAPA 2 (Download+Beatmap) dentro da thread -- MESMO
        criterio de blindagem de excecao da Previa (inclui
        `FFmpegNotFoundError`, que `download_and_analyze_youtube_song`
        levanta ANTES de chamar `yt-dlp --extract-audio` se `ffmpeg`
        nao estiver no PATH)."""
        try:
            video_id, stages = self._song_downloader(
                preview, music_dir=self._music_dir, beatmap_dir=self._beatmap_dir,
            )
            self._download_result_queue.put({"status": "success", "video_id": video_id, "stages": stages})
        except Exception as exc:  # noqa: BLE001
            self._download_result_queue.put({"status": "error", "msg": str(exc)})

    def _poll_download_worker(self) -> None:
        """Consome UMA mensagem de status/resultado por frame, sem
        bloquear (`get_nowait`) -- chamado todo frame que
        `FLOW_DOWNLOAD_HUB` estiver ativo, de dentro de
        `_advance_download_hub`."""
        try:
            message = self._download_result_queue.get_nowait()
        except queue.Empty:
            return
        status = message["status"]
        if status == "preview_ready":
            self._download_preview = message["preview"]
            self._download_stage = _DOWNLOAD_STAGE_PREVIEW_READY
            if hasattr(self._renderer, "set_download_preview"):
                self._renderer.set_download_preview(
                    self._download_preview["title"],
                    self._download_preview["uploader"],
                    self._download_preview["thumbnail_path"],
                )
        elif status == "success":
            self._apply_download_success(message["video_id"], message["stages"])
            self._download_stage = _DOWNLOAD_STAGE_SUCCESS
        elif status == "error":
            self._download_error_message = message["msg"]
            self._download_stage = _DOWNLOAD_STAGE_ERROR
            if hasattr(self._renderer, "set_download_error"):
                self._renderer.set_download_error(self._download_error_message)

    def _apply_download_success(self, video_id: str, youtube_stages: Tuple[StageDef, ...]) -> None:
        """Substitui SO a fatia `youtube_*` do catalogo (preserva fases
        curadas e musicas soltas intactas -- `youtube_stages` ja vem
        COMPLETA de `scan_youtube_songs`, incluindo importacoes
        anteriores). NAO navega ainda -- so guarda `video_id` pra
        `_go_to_new_song_in_carousel` usar quando o jogador confirmar a
        tela de Sucesso (ENTER); ate la o jogador pode ficar lendo "Sucesso!"
        sem pressa.

        Limitacao aceita: indices de preferencia por-musica
        (`_chosen_game_mode`/`_chosen_modifiers`/etc., chaveados por
        posicao em `self._stages`) de OUTRAS musicas do YouTube podem
        deslocar se o `video_id` novo ordenar alfabeticamente antes
        delas -- edge case raro (configurar uma musica enquanto outra
        importa), documentado aqui em vez de re-arquitetar os ~6 dicts
        de preferencia pra chavear por `stage_id`."""
        other_stages = tuple(s for s in self._stages if not s.stage_id.startswith("youtube_"))
        self._stages = other_stages + youtube_stages
        self._download_new_stage_id = f"youtube_{video_id}"

    def _sync_carousel_preview(self, delta_time: float) -> None:
        """Audio Preview: chamado TODO frame (nao so dentro do
        Carrossel) -- fora dele, para qualquer preview tocando e sai. O
        cursor "repousa" na musica em foco por
        `carousel_preview_hover_seconds` (zerado a cada troca de foco OU
        de visao) antes do preview comecar; mudar de musica ANTES disso
        so cancela o timer, nunca chega a tocar nada."""
        if self._flow != FLOW_CAROUSEL:
            if self._carousel_preview_stage_id is not None:
                self._stop_carousel_preview()
            return

        focused_index = self.carousel_focused_stage_index()
        focused_stage_id = self._stages[focused_index].stage_id if focused_index is not None else None
        if focused_stage_id != self._carousel_hover_stage_id:
            self._carousel_hover_stage_id = focused_stage_id
            self._carousel_hover_seconds = 0.0
            if self._carousel_preview_stage_id is not None:
                self._stop_carousel_preview()
            return
        if focused_stage_id is None or self._carousel_preview_stage_id == focused_stage_id:
            return

        self._carousel_hover_seconds += delta_time
        if self._carousel_hover_seconds >= self._base_config.carousel_preview_hover_seconds:
            self._start_carousel_preview(focused_index)

    def _start_carousel_preview(self, stage_index: int) -> None:
        """Audio Preview: toca a partir de `carousel_preview_start_fraction`
        (30% por padrao -- pula a intro, cai perto do groove principal)
        da duracao TOTAL da musica, com fade-in de
        `carousel_preview_fade_ms` -- so' com um `IAudioEngine` que
        suporte (`play_preview`, ver `HBPygameAudioEngine`; `NullAudioEngine`
        dos testes de fluxo nao precisa, o preview e' puramente
        cosmetico/audio, nunca afeta `carousel_entries()`/navegacao)."""
        stage = self._stages[stage_index]
        if not stage.track_path or not hasattr(self._audio_engine, "play_preview"):
            return
        config = self._base_config
        _bpm, duration_seconds = read_stage_bpm_and_duration(stage)
        start_offset = max(0.0, duration_seconds * config.carousel_preview_start_fraction)
        self._audio_engine.load_track(stage.stage_id, stage.track_path)
        self._audio_engine.play_preview(stage.stage_id, start_offset, fade_ms=config.carousel_preview_fade_ms)
        self._carousel_preview_stage_id = stage.stage_id

    def _stop_carousel_preview(self) -> None:
        if self._carousel_preview_stage_id is not None and hasattr(self._audio_engine, "stop_track"):
            self._audio_engine.stop_track(self._carousel_preview_stage_id)
        self._carousel_preview_stage_id = None

    # -- Pre-Voo (Modificadores + Multiplicador de Pontuacao) ----------------

    def _current_score_multiplier(self, stage_index: int) -> float:
        """Previa AO VIVO do Multiplicador de Pontuacao pra tela de
        Pre-Voo -- MESMA formula (`compute_score_multiplier`) aplicada de
        verdade na composicao (`_compose_stage`), nunca recalculada de
        um jeito diferente."""
        stage = self._stages[stage_index]
        if stage.selectable_mode:
            modifiers = self.chosen_modifiers(stage_index)
            practice = self.practice_mode_on(stage_index)
        elif self.b_side_chosen(stage_index):
            modifiers = frozenset(stage.b_side_active_modifiers)
            practice = False
        else:
            stage_config = resolve_stage_config(self._base_config, stage)
            modifiers = frozenset(stage_config.active_modifiers)
            practice = stage_config.practice_mode
        return compute_score_multiplier(modifiers, practice)

    def _advance_preflight(self) -> None:
        """Tela de Pre-Voo: musicas do jogador (`selectable_mode`) tem o
        painel de opcoes completo e interativo (`_advance_preflight_options`,
        o antigo "menu de opcoes" -- MESMA logica, agora sua PROPRIA tela
        em vez de aninhada); fases curadas mostram os modifiers FIXOS
        (so leitura -- a Campanha existe justamente pela dificuldade
        curada e crescente), so A/D (Lado B/Remix, quando a fase tiver um
        -- ver `StageDef.b_side_name`) e START sao interativos.

        Developer Tools -- Auto-Play (F12): checado CENTRALMENTE em
        `advance_frame`/`_advance_dev_mode_cheats`, nao aqui -- F12
        funciona em QUALQUER tela (nao so' Preflight), ver o achado real
        na docstring de `advance_frame`."""
        inp = self._input_provider
        stage_index = self._preflight_stage_index
        stage = self._stages[stage_index]

        if stage.selectable_mode:
            if inp.is_action_pressed("toggle_practice"):
                self._practice_mode[stage_index] = not self.practice_mode_on(stage_index)
            self._advance_preflight_options(stage_index)
        else:
            if stage.b_side_name is not None and (
                inp.is_action_pressed("menu_left") or inp.is_action_pressed("menu_right")
            ):
                self._preflight_b_side_chosen[stage_index] = not self.b_side_chosen(stage_index)
            if inp.is_action_pressed("confirm") or inp.is_action_pressed("fire"):
                self._start_stage(stage_index)
            elif inp.is_action_pressed("pause"):
                self._flow = FLOW_CAROUSEL

    def _advance_preflight_options(self, stage_index: int) -> None:
        """W/S navegam as linhas do painel; A/D alteram a linha de
        multipla escolha focada (`GAME_MODE_ROW`/`HEAVY_MECHANIC_ROW`,
        nao fazem nada nas demais); ESPACO/ENTER agem sobre a linha
        focada (liga/desliga um modifier booleano, ou inicia a fase se
        for `START_ROW` -- SO nesse caso, nunca em outra linha); ESC
        volta pro Carrossel sem iniciar nada."""
        inp = self._input_provider
        rows = self.modifier_rows(stage_index)

        if inp.is_action_pressed("menu_down"):
            self._menu_cursor_index[stage_index] = (self.menu_cursor_index(stage_index) + 1) % len(rows)
        if inp.is_action_pressed("menu_up"):
            self._menu_cursor_index[stage_index] = (self.menu_cursor_index(stage_index) - 1) % len(rows)

        row = rows[self.menu_cursor_index(stage_index)]
        direction = 0
        if inp.is_action_pressed("menu_right"):
            direction = 1
        if inp.is_action_pressed("menu_left"):
            direction = -1
        if direction != 0:
            if row == GAME_MODE_ROW:
                self._cycle_game_mode(stage_index, direction)
            elif row == HEAVY_MECHANIC_ROW:
                self._cycle_heavy_mechanic(stage_index, direction)

        if inp.is_action_pressed("confirm") or inp.is_action_pressed("fire"):
            if row == START_ROW:
                self._start_stage(stage_index)
            elif row not in (GAME_MODE_ROW, HEAVY_MECHANIC_ROW):
                self._toggle_modifier(stage_index, row)
        elif inp.is_action_pressed("pause"):
            self._flow = FLOW_CAROUSEL  # ESC volta pro Carrossel, sem iniciar nada

    # -- Arquivos (Vault) -----------------------------------------------------

    def vault_stats(self) -> dict:
        """Meta-Jogo -- Arquivos (Vault): agregados simples sobre
        `player_progress.json` -- quantas fases distintas ja foram
        vencidas (de quantas existem ao todo), quantas medalhas de
        modificador ao todo, e quantas vezes cada Rank ja foi o MELHOR
        alcancado nalguma fase -- mais as Estatisticas Globais VITALICIAS
        (`player_lifetime_stats.json`, cache em `self._player_stats`)."""
        rank_counts = {rank: 0 for rank in RANK_ORDER}
        total_medals = 0
        for entry in self._player_progress.values():
            total_medals += len(entry["modifiers"])
            if entry["best_rank"] in rank_counts:
                rank_counts[entry["best_rank"]] += 1
        return {
            "stages_cleared": len(self._player_progress),
            "total_stages": len(self._stages),
            "total_medals": total_medals,
            "rank_counts": rank_counts,
            "lifetime_perfect_count": self._player_stats["lifetime_perfect_count"],
            "lifetime_shots_fired": self._player_stats["lifetime_shots_fired"],
            "lifetime_playtime_seconds": self._player_stats["lifetime_playtime_seconds"],
            "palette_id": self._palette_id,
            "unlocked_palettes": unlocked_palette_ids(self._player_progress),
        }

    @property
    def palette_id(self) -> str:
        """Meta-Jogo -- Paletas Cosmeticas: id ATUALMENTE selecionado
        (`hertzbeats.palettes.PALETTE_CATALOG`)."""
        return self._palette_id

    def _cycle_palette(self, direction: int) -> None:
        """A/D no Vault: percorre so as paletas JA DESBLOQUEADAS
        (`unlocked_palette_ids`, Rank ja alcancado nalguma fase/musica) --
        aplica as cores em `self._base_config` (vale a partir da PROXIMA
        fase carregada, nunca muda a fase em andamento) e persiste
        IMEDIATAMENTE, mesmo criterio da Calibracao dedicada."""
        unlocked = unlocked_palette_ids(self._player_progress)
        if not unlocked:
            return
        current = self._palette_id if self._palette_id in unlocked else unlocked[0]
        index = (unlocked.index(current) + direction) % len(unlocked)
        self._palette_id = unlocked[index]
        palette = PALETTE_CATALOG[self._palette_id]
        self._base_config = dataclasses.replace(
            self._base_config,
            threat_blue_rgb=palette["threat_blue_rgb"],
            threat_pink_rgb=palette["threat_pink_rgb"],
        )
        save_user_palette_id(self._palette_id, path=self._user_settings_path)

    def _advance_vault(self) -> None:
        inp = self._input_provider
        if inp.is_action_pressed("menu_right"):
            self._cycle_palette(+1)
        if inp.is_action_pressed("menu_left"):
            self._cycle_palette(-1)
        if inp.is_action_pressed("confirm") or inp.is_action_pressed("fire") or inp.is_action_pressed("pause"):
            self._flow = FLOW_HUB

    # -- Calibracao (metronomo + tecla no tempo) -----------------------------

    def _enter_calibration(self) -> None:
        self._calibration_taps = []
        self._calibration_last_offset_seconds = None
        self._flow = FLOW_CALIBRATION
        if self._calibration_track_path and hasattr(self._audio_engine, "load_track"):
            self._audio_engine.load_track("calibration", self._calibration_track_path)
            self._audio_engine.play_track("calibration", loop=True)

    def _stop_calibration_track(self) -> None:
        if self._calibration_track_path and hasattr(self._audio_engine, "stop_track"):
            self._audio_engine.stop_track("calibration")

    def calibration_progress(self) -> Tuple[int, int, Optional[float]]:
        """`(taps_dados, taps_alvo, ultimo_offset_segundos)` -- pro
        renderer mostrar um contador `N/alvo` e um feedback de
        cedo/tarde por tecla."""
        return (
            len(self._calibration_taps),
            self._base_config.calibration_target_taps,
            self._calibration_last_offset_seconds,
        )

    def _advance_calibration(self) -> None:
        """Bate a tecla `confirm`/`fire` no tempo do metronomo
        (`calibration_bpm`, faixa dedicada) -- cada aperto grava o
        DESVIO assinado ate a batida mais proxima (negativo = cedo,
        positivo = tarde). Apos `calibration_target_taps` batidas, a
        MEDIA dos desvios ajusta `IAudioClock.calibrate_latency` (clamp
        em `[0, _LATENCY_MAX_SECONDS]`, mesmo limite de `_adjust_latency`)
        e persiste via `save_user_latency` IMEDIATAMENTE -- uma tela
        dedicada de calibracao deve confirmar o resultado na hora, nao
        so ao fechar o jogo."""
        inp = self._input_provider
        if inp.is_action_pressed("pause"):
            self._stop_calibration_track()
            self._flow = FLOW_HUB
            return
        if not (inp.is_action_pressed("confirm") or inp.is_action_pressed("fire")):
            return

        beat_duration = 60.0 / self._base_config.calibration_bpm
        now_seconds = self._audio_clock.now_seconds()
        phase = now_seconds % beat_duration
        offset = phase if phase <= beat_duration / 2.0 else phase - beat_duration
        self._calibration_taps.append(offset)
        self._calibration_last_offset_seconds = offset

        if len(self._calibration_taps) < self._base_config.calibration_target_taps:
            return
        average_offset = sum(self._calibration_taps) / len(self._calibration_taps)
        current_latency = self._audio_clock.get_output_latency_seconds()
        new_latency = min(max(round(current_latency + average_offset, 3), 0.0), _LATENCY_MAX_SECONDS)
        self._audio_clock.calibrate_latency(new_latency)
        save_user_latency(new_latency, path=self._user_settings_path)
        self._notice_key = f"latency_{int(round(new_latency * 100))}"
        self._notice_timer = _NOTICE_SECONDS
        self._stop_calibration_track()
        self._calibration_taps = []
        self._flow = FLOW_HUB

    def _advance_playing(self, delta_time: float) -> None:
        inp = self._input_provider
        if inp.is_action_pressed("pause"):
            self._flow = FLOW_PAUSED
            self._pause_music()
            return

        # Meta-Jogo -- Estatisticas Globais: tempo REAL de gameplay desta
        # tentativa, acumulado so enquanto PLAYING de verdade avanca (nao
        # soma tempo pausado) -- dobrado ao total vitalicio em
        # `_accumulate_lifetime_stats`, no instante exato em que a
        # tentativa termina (RESULTS ou GAME_OVER), nunca por frame.
        self._session_playtime_seconds += delta_time

        self._world.step(delta_time)
        self._log_due_sections()

        state = self._composed.game_state
        self._advance_flow_state(state)
        if state.health <= 0:
            self._finish_stage_log("game_over", complete=False)
            self._accumulate_lifetime_stats()
            # Rogue-lite Endgame: uma derrota encerra a corrida inteira
            # (Perks acumulados/nivel se perdem) -- mesma disciplina
            # "sem cura entre fases" do Ironman (`_ironman_active = False`
            # logo abaixo, no `_advance_game_over`/`_advance_paused`).
            self._rogue_run = None
            self._flow = FLOW_GAME_OVER
            self._stop_music()
            return

        # Fase concluida quando TODOS os spawners consumiram seus
        # beatmaps (o Hibrido tem dois) E (todas as ameacas foram
        # resolvidas OU a musica acabou). O segundo caso e o guard
        # anti-softlock: quando a faixa termina, o relogio de audio
        # congela (pygame get_pos() volta -1 -> 0) e qualquer ameaca
        # restante ficaria eternamente sem veredito -- a fase encerra
        # mesmo assim, pela carencia em tempo real de frame.
        threat_pool = self._composed.memory_manager.get_pool("rhythm_threat")
        music_over = not self._audio_clock.is_playing()
        if self._composed.all_spawners_finished and (threat_pool.count == 0 or music_over):
            self._results_grace += delta_time
            if self._results_grace >= _RESULTS_GRACE_SECONDS:
                # Meta-Jogo -- Rank: calculado UMA vez aqui, no instante
                # exato da transicao (nao a cada frame na tela de
                # resultados -- os contadores ja pararam de mudar).
                self._results_rank = compute_rank(state.perfect_count, state.good_count, state.miss_count)
                self._results_histogram = compute_hit_error_histogram(
                    state.hit_delta_buffer, state.hit_delta_filled_count
                )
                self._propose_latency_from_match(state)
                self._finish_stage_log("concluida", complete=True)
                self._save_stage_medal()
                self._accumulate_lifetime_stats()
                # Meta-Jogo -- Announcer: stinger triunfante SO nos 2
                # melhores Ranks -- celebra o desempenho excepcional, nao
                # qualquer fase concluida.
                if self._results_rank in _ANNOUNCER_RANK_TIERS:
                    self._audio_engine.play_one_shot(SFX_ANNOUNCER_RANK, 0.9)
                # Rogue-lite Endgame: uma vitoria vai pra Recompensa (2
                # Perks a escolher) em vez da tela de Resultados normal
                # -- a corrida continua, "resultado" e o proprio Mapa
                # seguinte. Sincroniza a vida de volta pra `RogueRunState`
                # ANTES do `GameState` desta fase ser descartado (a
                # PROXIMA fase recompoe um `GameState` do zero).
                if self._rogue_run is not None:
                    self._rogue_run.health = state.health
                    self._rogue_reward_choices = roll_perk_choices(self._rogue_run.perks, self._rogue_rng)
                    self._rogue_reward_cursor = 0
                    self._flow = FLOW_ROGUELITE_REWARD
                else:
                    self._flow = FLOW_RESULTS
        else:
            self._results_grace = 0.0

    def _accumulate_lifetime_stats(self) -> None:
        """Meta-Jogo -- Estatisticas Globais: soma os contadores desta
        tentativa (vencida OU perdida -- um PERFECT continua contando
        mesmo num Game Over) ao total vitalicio em `player_lifetime_stats.
        json`, e zera o acumulador de tempo desta tentativa. "Tiros
        Disparados" reusa os contadores JA existentes do julgamento
        (`perfect_count`/`good_count`/`miss_count`/`misfire_count`) em vez
        de instrumentar um contador novo no caminho de input -- todo tiro
        disparado numa ameaca de verdade vira PERFECT/GOOD/MISS, e todo
        tiro fora do tempo vira misfire; a soma dos 4 e' exatamente
        "quantas vezes o jogador atirou"."""
        state = self._composed.game_state
        shots_fired = state.perfect_count + state.good_count + state.miss_count + state.misfire_count
        self._player_stats = record_match_stats(
            perfect_count=state.perfect_count,
            shots_fired=shots_fired,
            playtime_seconds=self._session_playtime_seconds,
            path=self._player_stats_path,
        )
        self._session_playtime_seconds = 0.0

    def _save_stage_medal(self) -> None:
        """Meta-Jogo -- Medalhas + Rank Maximo: registra os
        `active_modifiers` da fase RECEM-CONCLUIDA e o `_results_rank`
        desta partida em `player_progress.json` (uniao de modifiers,
        Rank so melhora -- ver `record_stage_cleared`) -- chamado UMA
        vez, no instante exato da transicao pra resultados. Atualiza o
        cache em-memoria (`self._player_progress`) na mesma chamada, pro
        Carrossel/Vault ja mostrarem o glifo/rank novo sem precisar reler
        o arquivo."""
        stage = self._stages[self._loaded_stage]
        self._player_progress = record_stage_cleared(
            stage.stage_id, self._stage_config.active_modifiers,
            rank=self._results_rank, path=self._player_progress_path,
        )

    def _advance_flow_state(self, state) -> None:
        """Flow State ("vidro quebrado", Arcade 4K): detecta a
        TRANSICAO de combo cruzando `flow_combo_threshold` (o
        `UIRenderSystem` ja decide isso por conta propria a cada frame
        para o HUD -- aqui so replicamos a mesma condicao para acionar os
        efeitos que vivem FORA do ECS: escurecimento de fundo do
        renderer; a saida (um Miss zera o combo) dispara o aviso de
        "vidro quebrado". O VOLUME da faixa (swell do Flow + Audio
        Ducking) e recalculado TODO frame por `_sync_track_volume`, nao
        aqui -- so a transicao dispara o resto (fundo/aviso).

        Sem HUD, o jogador perde a nocao de progresso alem do limiar --
        `tier` (`combo // limiar`, 0 fora do Flow) e sincronizado com o
        renderer TODO frame (nao so na transicao: o tier sobe DENTRO do
        Flow, sem cruzar o limiar de novo), pulsando a linha de
        julgamento a cada 50 acertos extras."""
        config = self._stage_config
        if config.game_mode != "lanes":
            return
        in_flow_now = state.combo_count >= config.flow_combo_threshold
        if hasattr(self._renderer, "set_flow_tier"):
            tier = (state.combo_count // config.flow_combo_threshold) if in_flow_now else 0
            self._renderer.set_flow_tier(tier)
        if in_flow_now == self._was_in_flow:
            return
        if hasattr(self._renderer, "set_flow_mode"):
            self._renderer.set_flow_mode(in_flow_now)
        if not in_flow_now:
            self._notice_key = "flow_shatter"
            self._notice_timer = config.flow_shatter_seconds
        self._was_in_flow = in_flow_now

    def _advance_paused(self) -> None:
        inp = self._input_provider
        if inp.is_action_pressed("pause"):
            self._flow = FLOW_PLAYING
            self._resume_music()
        elif inp.is_action_pressed("to_menu"):
            self._ironman_active = False  # Ironman: sair pro HUB cancela o gauntlet em andamento
            self._rogue_run = None  # Rogue-lite: idem -- sair pro HUB encerra a corrida em andamento
            self._stop_music()
            self._flow = FLOW_HUB

    def _advance_game_over(self) -> None:
        """Ironman (Progressao de Campanha): "retry" reinicia o
        gauntlet INTEIRO da primeira fase (`_start_ironman_run`), nunca
        so a fase atual -- a ausencia de cura entre fases so faz
        sentido se uma derrota custar o progresso acumulado."""
        inp = self._input_provider
        if inp.is_action_pressed("retry"):
            if self._ironman_active:
                self._start_ironman_run()
            else:
                self._start_stage(self._loaded_stage)
        elif inp.is_action_pressed("to_menu") or inp.is_action_pressed("pause"):
            self._ironman_active = False
            self._flow = FLOW_HUB

    # -- Erro por Secao gravado (SessionLog) -------------------------------

    def _open_stage_log(self, stage: StageDef) -> None:
        """Comeco da fase: linha "fase_inicio" e as bases dos contadores.
        No Treino por Secao, as secoes que a musica pula nao sao gravadas."""
        self._stage_log_open = self._session_log is not None
        if not self._stage_log_open:
            return
        state = self._composed.game_state
        self._log_miss_base = state.miss_count
        self._log_misfire_base = state.misfire_count
        start_offset = self._stage_config.practice_section_start_seconds
        self._log_section_cursor = 0
        while (
            self._log_section_cursor < len(self._section_windows)
            and self._section_windows[self._log_section_cursor][2] <= start_offset
        ):
            self._log_section_cursor += 1
        self._session_log.event(
            "fase_inicio",
            fase=stage.stage_id,
            modo=self._stage_config.game_mode,
            taxa=self._stage_config.playback_rate,
            treino=bool(self._stage_config.practice_mode),
            secao_treino=self._stage_config.practice_section,
            modificadores=list(self._stage_config.active_modifiers),
        )

    def _log_due_sections(self, final_now: Optional[float] = None) -> None:
        """Grava cada secao que ja terminou. Por frame, espera a janela de
        MISS passar do fim da secao (o acerto da ultima nota ainda pode vir).
        Com `final_now`, fecha tudo que comecou antes dele (a ultima,
        cortada, sai com `parcial: true`). Por frame so' le floats."""
        if not self._stage_log_open:
            return
        windows = self._section_windows
        if final_now is None:
            now = self._audio_clock.now_seconds()
            grace = self._stage_config.miss_window_seconds
        while self._log_section_cursor < len(windows):
            name, start, end = windows[self._log_section_cursor]
            if final_now is None:
                if now < end + grace:
                    return
                partial = False
            else:
                if start >= final_now:
                    return
                partial = final_now < end
            self._log_section(name, start, end, partial)
            self._log_section_cursor += 1

    def _log_section(self, name: str, start: float, end: float, partial: bool) -> None:
        state = self._composed.game_state
        stats = section_hit_stats(
            state.hit_delta_buffer, state.hit_time_buffer, state.hit_delta_filled_count, start, end
        )
        self._session_log.event(
            "secao",
            fase=self._stages[self._loaded_stage].stage_id,
            secao=name,
            inicio=round(start, 2),
            fim=round(end, 2),
            misses=state.miss_count - self._log_miss_base,
            emperramentos=state.misfire_count - self._log_misfire_base,
            parcial=partial,
            **stats,
        )
        self._log_miss_base = state.miss_count
        self._log_misfire_base = state.misfire_count

    def _finish_stage_log(self, outcome: str, complete: bool) -> None:
        """Fim da fase (concluida, game over ou abandonada): grava as secoes
        que faltam e uma "fase_fim" com o placar -- `critical`, grava na
        hora (um travamento logo depois nao perde a partida)."""
        if not self._stage_log_open:
            return
        self._log_due_sections(final_now=float("inf") if complete else self._audio_clock.now_seconds())
        self._stage_log_open = False
        state = self._composed.game_state
        overall = section_hit_stats(
            state.hit_delta_buffer, state.hit_time_buffer, state.hit_delta_filled_count,
            float("-inf"), float("inf"),
        )
        self._session_log.critical(
            "fase_fim",
            fase=self._stages[self._loaded_stage].stage_id,
            resultado=outcome,
            rank=(self._results_rank if outcome == "concluida" else None),
            pontos=state.score,
            perfect=state.perfect_count,
            good=state.good_count,
            miss=state.miss_count,
            emperramentos=state.misfire_count,
            **overall,
        )

    def close_session_log(self) -> None:
        """Ao sair do jogo: fecha a fase em andamento (se houver) e grava
        "sessao_fim". Nunca levanta (`SessionLog` engole erro de disco)."""
        if self._session_log is None:
            return
        if self._composed is not None:
            self._finish_stage_log("abandonada", complete=False)
        self._session_log.close()

    @property
    def results_latency_suggestion(self) -> Optional[float]:
        """A partida sugere a latencia: a latencia NOVA proposta na tela de
        resultados (segundos), ou `None`."""
        return self._results_latency_suggestion

    def _propose_latency_from_match(self, state) -> None:
        """Calculado 1x na transicao para os resultados, sobre o MESMO
        RingBuffer do Hit-Error Meter (`latency_suggestion.suggest_latency`).
        So' propoe; quem aplica e' o jogador, com `accept_latency` (L)."""
        current = self._audio_clock.get_output_latency_seconds()
        proposed = suggest_latency(
            state.hit_delta_buffer, state.hit_delta_filled_count, current, _LATENCY_MAX_SECONDS
        )
        self._results_latency_suggestion = proposed
        if hasattr(self._renderer, "set_latency_suggestion"):
            delta_ms = None if proposed is None else int(round((proposed - current) * 1000))
            self._renderer.set_latency_suggestion(delta_ms)

    def _accept_latency_suggestion(self) -> None:
        """L na tela de resultados: aplica a latencia proposta e grava na
        hora (mesmo destino da Calibracao)."""
        new_latency = self._results_latency_suggestion
        if new_latency is None:
            return
        self._audio_clock.calibrate_latency(new_latency)
        save_user_latency(new_latency, path=self._user_settings_path)
        self._results_latency_suggestion = None
        if hasattr(self._renderer, "set_latency_suggestion"):
            self._renderer.set_latency_suggestion(None)
        self._notice_key = f"latency_{int(round(new_latency * 100))}"
        self._notice_timer = _NOTICE_SECONDS

    def _advance_results(self) -> None:
        """Ironman: "confirm" avanca pra PROXIMA fase da fila
        (`_start_ironman_next_stage`, carregando a vida com que esta
        fase terminou) em vez do `loaded_stage + 1` normal -- e' o
        "sem menu entre fases" do gauntlet. "retry" continua reiniciando
        SO a fase atual (com vida cheia) mesmo dentro de um gauntlet --
        util pra tentar de novo uma unica fase sem perder o progresso
        das anteriores."""
        inp = self._input_provider
        if inp.is_action_pressed("accept_latency"):
            self._accept_latency_suggestion()
        if inp.is_action_pressed("confirm"):
            if self._ironman_active:
                self._ironman_carried_health = self._composed.game_state.health
                self._start_ironman_next_stage()
            else:
                self._start_stage((self._loaded_stage + 1) % len(self._stages))
        elif inp.is_action_pressed("retry"):
            self._start_stage(self._loaded_stage)
        elif inp.is_action_pressed("to_menu") or inp.is_action_pressed("pause"):
            self._ironman_active = False
            self._stop_music()
            self._flow = FLOW_HUB

    # -- laco principal ---------------------------------------------------

    def _sync_overlay(self) -> None:
        """Publica o estado do fluxo no renderer concreto (no-op com um
        renderer sem suporte a overlay, ex. NullRenderer). O Carrossel
        so publica a entrada EM FOCO (o "carrossel" mostra uma musica
        por vez no centro da tela, ver o pedido) -- nunca a lista
        inteira."""
        if hasattr(self._renderer, "set_overlay"):
            overlay_mode = None if self._flow == FLOW_PLAYING else self._flow

            modifier_panel = None
            practice_enabled = None
            score_multiplier = 1.0
            b_side_info = None
            if self._flow == FLOW_PREFLIGHT:
                stage_index = self._preflight_stage_index
                stage = self._stages[stage_index]
                if stage.selectable_mode:
                    modifier_panel = {
                        "game_mode": self.chosen_game_mode(stage_index),
                        "heavy_mechanic": self.chosen_heavy_mechanic(stage_index),
                        "modifiers": self.chosen_modifiers(stage_index),
                        "rows": self.modifier_rows(stage_index),
                        "cursor": self.menu_cursor_index(stage_index),
                        "focused": True,
                    }
                    practice_enabled = self.practice_mode_on(stage_index)
                elif stage.b_side_name is not None:
                    b_side_info = {"name": stage.b_side_name, "chosen": self.b_side_chosen(stage_index)}
                score_multiplier = self._current_score_multiplier(stage_index)

            carousel_stage_index = None
            carousel_position = 0
            carousel_count = 0
            carousel_locked = False
            carousel_progress = None
            carousel_bpm = 0.0
            carousel_duration_seconds = 0.0
            carousel_neighbor_stage_ids: Tuple[Optional[str], ...] = ()
            if self._flow == FLOW_CAROUSEL:
                entries = self.carousel_entries()
                carousel_count = len(entries)
                if entries:
                    carousel_position = self.carousel_index() % len(entries)
                    carousel_stage_index = entries[carousel_position][0]
                    carousel_locked = (
                        self._carousel_category != "free_play"
                        and self.is_campaign_entry_locked(self._carousel_category, carousel_position)
                    )
                    stage = self._stages[carousel_stage_index]
                    carousel_progress = self._player_progress.get(stage.stage_id)
                    carousel_bpm, carousel_duration_seconds = read_stage_bpm_and_duration(stage)
                    entry_stage_ids = tuple(self._stages[i].stage_id for i, _s in entries)
                    carousel_neighbor_stage_ids = carousel_neighbor_window(entry_stage_ids, carousel_position)

            roguelite_info = None
            if self._flow == FLOW_ROGUELITE_MAP:
                # `_rogue_map_choices` guarda `(indice, (modifier,))` --
                # o renderer so precisa do NOME do modifier (ou "" sem
                # nenhum), nunca da tupla inteira (ela existe pra
                # `_compose_stage` conseguir passar direto pra
                # `active_modifiers`, que e sempre uma tupla).
                song_choices = tuple(
                    (stage_index, modifiers[0] if modifiers else "")
                    for stage_index, modifiers in self._rogue_map_choices
                )
                roguelite_info = {
                    "screen": "map",
                    "song_choices": song_choices,
                    "cursor": self._rogue_map_cursor,
                    "health": self._rogue_run.health if self._rogue_run is not None else 0,
                    "stage_level": self._rogue_run.stage_level if self._rogue_run is not None else 1,
                }
            elif self._flow == FLOW_ROGUELITE_REWARD:
                roguelite_info = {
                    "screen": "reward",
                    "perk_choices": self._rogue_reward_choices,
                    "cursor": self._rogue_reward_cursor,
                    "health": self._rogue_run.health if self._rogue_run is not None else 0,
                    "stage_level": self._rogue_run.stage_level if self._rogue_run is not None else 1,
                }

            self._renderer.set_overlay(
                overlay_mode,
                modifier_panel=modifier_panel,
                practice_enabled=practice_enabled,
                rank=(self._results_rank if self._flow == FLOW_RESULTS else None),
                hit_error_histogram=(self._results_histogram if self._flow == FLOW_RESULTS else None),
                hub_cursor=self._hub_cursor,
                hub_categories=(self.hub_categories() if self._flow == FLOW_HUB else ()),
                carousel_category=self._carousel_category,
                carousel_stage_index=carousel_stage_index,
                carousel_position=carousel_position,
                carousel_count=carousel_count,
                carousel_locked=carousel_locked,
                carousel_progress=carousel_progress,
                carousel_bpm=carousel_bpm,
                carousel_duration_seconds=carousel_duration_seconds,
                carousel_neighbor_stage_ids=carousel_neighbor_stage_ids,
                preflight_stage_index=(
                    self._preflight_stage_index if self._flow == FLOW_PREFLIGHT else None
                ),
                score_multiplier=score_multiplier,
                b_side_info=b_side_info,
                vault_stats=(self.vault_stats() if self._flow == FLOW_VAULT else None),
                calibration_progress=(
                    self.calibration_progress() if self._flow == FLOW_CALIBRATION else None
                ),
                download_stage=(self._download_stage if self._flow == FLOW_DOWNLOAD_HUB else None),
                roguelite_info=roguelite_info,
            )
        if hasattr(self._renderer, "set_notice"):
            self._renderer.set_notice(self._notice_key if self._notice_timer > 0.0 else None)

    def _sync_camera_shake(self) -> None:
        """Traduz `GameState.shake_intensity` (decaido pelo
        `CameraShakeSystem` a cada `world.step`, comum aos 3 modos) num
        offset ALEATORIO real via `IRenderer.set_camera_offset` -- metodo
        JA EXISTENTE na engine (ROADMAP M1/M2), so nunca tinha um
        chamador no jogo ate agora. Mesma familia de sincronizacao
        apresentacao<-estado de `_sync_overlay` (nunca dentro de um
        `ISystem`); `random.uniform` aqui e puramente cosmetico -- nao
        decide nenhum veredito de jogabilidade, entao nao esta sob a
        disciplina Zero-GC do gameplay."""
        if not hasattr(self._renderer, "set_camera_offset") or self._composed is None:
            return
        intensity = self._composed.game_state.shake_intensity
        if intensity <= 0.0:
            self._renderer.set_camera_offset(0.0, 0.0)
            return
        self._renderer.set_camera_offset(
            random.uniform(-intensity, intensity), random.uniform(-intensity, intensity)
        )

    def _sync_sparks(self) -> None:
        """Juice Visual -- Sparks: publica os buffers do `SparkSystem`
        da fase (`ComposedGame.spark_system`, so no Defensor) no
        renderer todo frame -- mesma familia de sincronizacao de
        `_sync_camera_shake`. No-op fora do Defensor, sem `SparkSystem`
        (Arcade 4K) ou com um renderer sem suporte."""
        if not hasattr(self._renderer, "set_sparks") or self._composed is None:
            return
        spark_system = self._composed.spark_system
        if spark_system is None:
            self._renderer.set_sparks(None, None, None, None, None, 0)
            return
        xs, ys, angles, lengths, alphas, count = spark_system.render_arrays()
        self._renderer.set_sparks(xs, ys, angles, lengths, alphas, count)

    def _sync_section_misses(self) -> None:
        """Diagnostico por Secao: atribui cada miss NOVO a secao que estava
        tocando.

        Reusa a deteccao "miss_count subiu neste frame" que o Audio Ducking
        ja provou funcionar para os 2 modos e para TODAS as fontes de erro
        (timing, dano no nucleo, nota perdida, Bomba, Hold quebrado), sem
        precisar de evento/callback dedicado -- e sem tocar em nenhum
        `ISystem`, o que manteria a disciplina Zero-GC sob risco por uma
        feature de meta-jogo.

        No-op numa faixa plana (sem secoes): nao ha a que atribuir.
        """
        if self._composed is None or not self._section_windows:
            return
        state = self._composed.game_state
        new_misses = state.miss_count - self._last_miss_count_for_sections
        if new_misses > 0:
            accumulate_section_misses(
                self._section_miss_counts,
                self._section_windows,
                self._audio_engine.get_clock().now_seconds(),
                new_misses,
            )
        self._last_miss_count_for_sections = state.miss_count

    @property
    def worst_section_report(self):
        """`(nome, misses)` da secao onde o jogador mais errou, ou `None`.

        Fecha o ciclo com o Treino por Secao: sabendo o trecho, o jogador
        pratica so ele (`--section climax`) em vez de repetir a musica
        inteira pra chegar onde falhou."""
        return worst_section(self._section_miss_counts)

    def _sync_vocal_muffle(self) -> None:
        """Crossfading Vocal: a voz abafa enquanto o combo estiver zerado.

        Reusa `combo_count` em vez de inventar um temporizador de erro
        proprio -- o combo JA e' exatamente "errei desde a ultima nota
        certa", e derivar o abafamento dele significa que a voz volta no
        primeiro acerto, sem nenhum estado extra pra dessincronizar. Mesma
        familia de sincronizacao apresentacao<-estado de
        `_sync_track_volume`, e no mesmo ponto do frame.

        No-op completo numa fase sem stem vocal carregado.
        """
        if self._composed is None or not hasattr(self._audio_engine, "muffle_vocals"):
            return
        if not getattr(self._audio_engine, "has_vocal_layer", False):
            return
        self._audio_engine.muffle_vocals(self._composed.game_state.combo_count == 0)

    def _sync_track_volume(self, delta_time: float) -> None:
        """Audio Ducking: UM unico lugar decide o volume real da faixa
        a cada frame, combinando o swell do Flow State (`_flow_base_volume`/
        `1.0` dentro do Flow -- `_was_in_flow` ja mantido por
        `_advance_flow_state`) com o abaixamento temporario apos um
        MISS/dano. `GameState.miss_count` e o MESMO contador incrementado
        por QUALQUER erro nos 2 modos (timing do Defensor, dano no
        nucleo, nota perdida do Arcade, Bomba, Hold quebrado) -- compara-lo
        quadro a quadro detecta "um erro nasceu agora" sem precisar de um
        evento/callback dedicado. `duck_timer_seconds` decai por
        `delta_time` de FRAME (game feel); o volume sobe de
        `duck_volume_fraction` (MINIMO, no instante do erro) de volta ao
        normal ao longo de `duck_duration_seconds`."""
        if not hasattr(self._audio_engine, "set_track_volume") or self._composed is None:
            return
        state = self._composed.game_state
        config = self._stage_config

        if state.miss_count > self._last_miss_count_seen:
            self._duck_timer_seconds = config.duck_duration_seconds
        self._last_miss_count_seen = state.miss_count
        if self._duck_timer_seconds > 0.0:
            self._duck_timer_seconds = max(0.0, self._duck_timer_seconds - delta_time)

        base_volume = 1.0 if self._was_in_flow else self._flow_base_volume()
        duck_multiplier = compute_duck_multiplier(
            self._duck_timer_seconds, config.duck_duration_seconds, config.duck_volume_fraction
        )
        self._audio_engine.set_track_volume(base_volume * duck_multiplier)

    def _sync_announcer(self) -> None:
        """Meta-Jogo -- Announcer: `SFX_ANNOUNCER_COMBO` toca ao CRUZAR
        um multiplo de `ANNOUNCER_COMBO_THRESHOLD` (tier-crossing,
        `combo_count // limiar` antes/depois -- MESMO criterio da UI
        Bump, nunca `% == 0`). So `self._flow == FLOW_PLAYING` importa;
        fora dai `state.combo_count` fica parado (nenhum disparo
        espurio) -- ainda assim guardado explicitamente para nunca ler
        `GameState` de uma fase ja trocada."""
        if self._composed is None or self._flow != FLOW_PLAYING:
            return
        tier = self._composed.game_state.combo_count // ANNOUNCER_COMBO_THRESHOLD
        if tier > self._last_announcer_combo_tier:
            self._audio_engine.play_one_shot(SFX_ANNOUNCER_COMBO, 0.8)
        self._last_announcer_combo_tier = tier

    def _sync_beat_phase(self) -> None:
        """Heartbeat (Juice Visual): publica `beat_phase` (`[0, 1)`, a
        fracao ja percorrida do compasso ATUAL) no renderer todo frame
        -- mesma familia de sincronizacao de `_sync_camera_shake`.
        `GameState.bpm` e fixo (lido uma unica vez na composicao), entao
        so o `now_seconds()` do relogio de audio muda a fase quadro a
        quadro. Zero-GC trivial: aritmetica escalar, nenhum array."""
        if not hasattr(self._renderer, "set_beat_phase"):
            return
        bpm = self._composed.game_state.bpm if self._composed is not None else 120.0
        beat_duration = 60.0 / max(bpm, 1.0)
        now_seconds = self._audio_clock.now_seconds()
        phase = (now_seconds % beat_duration) / beat_duration
        self._renderer.set_beat_phase(phase)

    def _sync_blindness(self) -> None:
        """Vignette Flash: traduz `GameState.is_blinded` (decaido pelo
        `CameraShakeSystem` a cada `world.step`) num liga/desliga real
        via `IRenderer.set_blindness_active` -- mesma familia de
        sincronizacao apresentacao<-estado de `_sync_camera_shake`."""
        if not hasattr(self._renderer, "set_blindness_active") or self._composed is None:
            return
        self._renderer.set_blindness_active(self._composed.game_state.is_blinded)

    def _sync_low_health_danger(self) -> None:
        """Danger Visual (Meta-Jogo): liga a aberracao cromatica do
        renderer exatamente quando `GameState.health == 1` -- o ultimo
        ponto de vida, o instante em que QUALQUER erro seguinte e Game
        Over. Fora de `FLOW_PLAYING` (menu, pausa, fase ainda nao
        carregada) sempre desliga -- mesma familia de sincronizacao de
        `_sync_blindness`/`_sync_hitlag`."""
        if not hasattr(self._renderer, "set_low_health_danger"):
            return
        active = (
            self._flow == FLOW_PLAYING
            and self._composed is not None
            and self._composed.game_state.health == 1
        )
        self._renderer.set_low_health_danger(active)

    def _sync_bot_mode_indicator(self) -> None:
        """Developer Tools -- Auto-Play: liga o indicador piscante
        "[ AUTO-PLAY ]" do renderer exatamente durante `FLOW_PLAYING`
        com `GameState.bot_mode` ligado -- mesma familia de
        sincronizacao de `_sync_low_health_danger`/`_sync_blindness`
        (fora de PLAYING, ou entre uma fase e outra, sempre desliga)."""
        if not hasattr(self._renderer, "set_bot_mode_active"):
            return
        active = (
            self._flow == FLOW_PLAYING
            and self._composed is not None
            and self._composed.game_state.bot_mode
        )
        self._renderer.set_bot_mode_active(active)

    def _sync_dev_mode_indicator(self) -> None:
        """Developer Tools -- gate mestre: sincroniza o badge "[ DEV ]"
        (SEMPRE visivel, qualquer `_flow` -- ao contrario do indicador
        do Auto-Play, que so aparece durante PLAYING), as bolinhas de
        progresso do codigo secreto e o painel lateral de cheats
        disponiveis (desenhado pelo renderer so' quando `_dev_mode`
        estiver ligado; o destaque verde do Auto-Play naquele painel
        reusa `_bot_mode_active`, ja sincronizado por
        `_sync_bot_mode_indicator` -- nenhum dado duplicado aqui)."""
        if not hasattr(self._renderer, "set_dev_mode_state"):
            return
        self._renderer.set_dev_mode_state(
            self._dev_mode, self._dev_mode_code_progress, self._debug_unlock_all,
        )

    def _sync_phalanx_mode(self) -> None:
        """Modo Falange (Undyne, Defensor): publica `GameState.phalanx_mode`
        + a mira atual (lida do `rotation_rad` do crosshair -- o
        `PlayerInputSystem` ja o alinha com `aim_angle_rad` neste mesmo
        frame, mesma entidade ja resolvida por `_sync_ghost_trail`) +
        metade do arco do escudo (`HertzConfig.phalanx_shield_arc_degrees`)
        pro renderer desenhar o arco em `begin_frame`. Fora de
        `FLOW_PLAYING`/Defensor, ou entre uma fase e outra, sempre
        desliga -- mesmo criterio de `_sync_bot_mode_indicator`."""
        if not hasattr(self._renderer, "set_phalanx_state"):
            return
        if self._composed is None or self._flow != FLOW_PLAYING or self._stage_config.game_mode != "defender":
            self._renderer.set_phalanx_state(False, 0.0, 0.0)
            return
        state = self._composed.game_state
        if not state.phalanx_mode:
            self._renderer.set_phalanx_state(False, 0.0, 0.0)
            return
        transform_pool = self._composed.memory_manager.get_pool("transform")
        row = transform_pool.dense_row_of(self._composed.crosshair_entity_index)
        aim_angle = float(transform_pool.active_view()["rotation_rad"][row])
        half_arc = math.radians(self._stage_config.phalanx_shield_arc_degrees) / 2.0
        self._renderer.set_phalanx_state(True, aim_angle, half_arc)

    def _sync_aim_cone(self) -> None:
        """Mostrar o cone e o emperramento (Defensor): publica a mira, a
        metade do cone (`aim_tolerance_degrees` da fase -- o julgamento
        aceita `|angulo| <= tolerancia`, entao e' a metade) e quanto falta
        do emperramento (`player_state.gun_jam_sec` / `misfire_jam_seconds`).
        Desliga fora de `FLOW_PLAYING`/Defensor e no Modo Falange (que ja
        desenha o proprio arco). So' le floats -- nada alocado por frame."""
        if not hasattr(self._renderer, "set_aim_cone"):
            return
        config = self._stage_config
        if (
            self._composed is None or self._flow != FLOW_PLAYING or config.game_mode != "defender"
            or self._composed.game_state.phalanx_mode
        ):
            self._renderer.set_aim_cone(False, 0.0, 0.0, 0.0, 0.0, 0.0)
            return
        composed = self._composed
        transform_pool = composed.memory_manager.get_pool("transform")
        transform_view = transform_pool.active_view()
        row = transform_pool.dense_row_of(composed.crosshair_entity_index)
        player_pool = composed.memory_manager.get_pool("player_state")
        player_row = player_pool.dense_row_of(composed.player_entity_index)
        player_view = player_pool.active_view()
        jam_total = config.misfire_jam_seconds
        jam_fraction = float(player_view["gun_jam_sec"][player_row]) / jam_total if jam_total > 0.0 else 0.0
        self._renderer.set_aim_cone(
            True,
            float(player_view["aim_angle_rad"][player_row]),
            math.radians(config.aim_tolerance_degrees),
            jam_fraction,
            float(transform_view["position_x"][row]),
            float(transform_view["position_y"][row]),
        )

    def _sync_ghost_trail(self) -> None:
        """Juice Visual -- Ghost Trails: grava a posicao ATUAL da mira no
        RingBuffer do renderer, so durante `FLOW_PLAYING` no Defensor
        (Arcade 4K nao tem mira livre -- colunas fixas, o rastro nao
        faria sentido ali; escopo consciente, mesmo criterio das Sparks
        serem so-Defensor)."""
        if not hasattr(self._renderer, "record_ghost_trail_position") or self._composed is None:
            return
        if self._flow != FLOW_PLAYING or self._stage_config.game_mode != "defender":
            return
        transform_pool = self._composed.memory_manager.get_pool("transform")
        row = transform_pool.dense_row_of(self._composed.crosshair_entity_index)
        transform_view = transform_pool.active_view()
        self._renderer.record_ghost_trail_position(
            float(transform_view["position_x"][row]), float(transform_view["position_y"][row])
        )

    def _sync_corruption_glitch(self) -> None:
        """Modificador "corrupcao" (Breakcore/Glitchhop): liga o efeito
        visual de estatica do renderer enquanto a fase estiver
        `FLOW_PLAYING` com o modifier ativo -- constante durante a
        musica inteira (nao um pulso pontual), a interface "tremendo"
        junto com o caos sonoro da fase."""
        if not hasattr(self._renderer, "set_glitch_intensity") or self._composed is None:
            return
        active = self._flow == FLOW_PLAYING and "corrupcao" in self._stage_config.active_modifiers
        self._renderer.set_glitch_intensity(1.0 if active else 0.0)

    def _sync_reactive_background(self) -> None:
        """Fundo Reativo (Juice Visual): conta quantos eventos ritmicos
        (`ComposedGame.hit_times`, o array COMPLETO da fase, ja na
        memoria desde a composicao) caem nos proximos
        `REACTIVE_BACKGROUND_LOOKAHEAD_SECONDS` -- o jogo "sabe" que o
        som vai estourar antes mesmo de tocar. `np.searchsorted` sobre o
        array ORDENADO (o beatmap ja vem em ordem crescente de tempo) e
        O(log n), nunca uma varredura completa por frame."""
        if not hasattr(self._renderer, "set_background_intensity") or self._composed is None:
            return
        if self._flow != FLOW_PLAYING or self._composed.hit_times is None:
            intensity = 0.0
        else:
            now = self._audio_clock.now_seconds()
            hit_times = self._composed.hit_times
            first = np.searchsorted(hit_times, now, side="left")
            last = np.searchsorted(hit_times, now + REACTIVE_BACKGROUND_LOOKAHEAD_SECONDS, side="right")
            count = int(last - first)
            intensity = min(1.0, count / REACTIVE_BACKGROUND_MAX_COUNT)
        self._renderer.set_background_intensity(intensity)

    def _sync_hit_error_meter(self) -> None:
        """Acessibilidade -- Hit-Error Meter: publica a MESMA referencia
        do RingBuffer de `GameState.hit_delta_buffer` (nunca uma copia)
        pro renderer -- so durante `FLOW_PLAYING`, senao desliga o
        desenho (`buffer=None`)."""
        if not hasattr(self._renderer, "set_hit_error_data"):
            return
        if self._flow != FLOW_PLAYING or self._composed is None:
            self._renderer.set_hit_error_data(None, 0, 0)
            return
        state = self._composed.game_state
        self._renderer.set_hit_error_data(
            state.hit_delta_buffer, state.hit_delta_write_index, state.hit_delta_filled_count
        )

    def _sync_hitlag(self) -> None:
        """Juice de Parry (Hitlag Visual Simulado): traduz
        `GameState.visual_freeze_frames` (decaido pelo `CameraShakeSystem`
        a cada `world.step`, comum aos 3 modos) num liga/desliga real via
        `IRenderer.set_freeze_active` -- mesma familia de sincronizacao
        de `_sync_camera_shake`/`_sync_blindness`. A TRANSICAO de
        congelado->normal e detectada AQUI (`_was_frozen`, mesmo padrao
        ja usado por `_was_in_flow` no Flow State) para armar o flash de
        cor invertida por EXATAMENTE 1 frame -- o instante em que "a
        tela volta". `GameState.invert_colors` e consumido (resetado a
        `False`) no exato momento em que o flash e armado, nunca por
        nenhum `ISystem`."""
        if self._composed is None:
            return
        state = self._composed.game_state
        freeze_active = state.visual_freeze_frames > 0
        if hasattr(self._renderer, "set_freeze_active"):
            self._renderer.set_freeze_active(freeze_active)

        just_unfroze = self._was_frozen and not freeze_active
        flash = just_unfroze and state.invert_colors
        if hasattr(self._renderer, "set_color_invert"):
            self._renderer.set_color_invert(flash)
        if flash:
            state.invert_colors = False
        self._was_frozen = freeze_active

    def _render_frame(self) -> None:
        """Override do `GameLoop` da engine: MESMA coleta SoA de
        `transform`+`sprite`, mas aplicando o Stutter Scroll (ruido
        visual em Y, Arcade 4K) so NESTE array temporario, no momento
        do `draw_batch` -- `transform.position_y` (a fisica real que o
        `PhysicsSystem`/`LaneJudgmentSystem` usam) nunca e escrito
        aqui, entao nao ha deriva acumulada frame a frame (o mesmo
        cuidado pedido para o efeito)."""
        transform_pool = self._world.get_pool("transform")
        sprite_pool = self._world.get_pool("sprite")
        entity_indices = intersect_entity_indices(transform_pool, sprite_pool)
        count = int(entity_indices.shape[0])

        self._renderer.begin_frame()
        if count == 0:
            self._renderer.draw_batch(_EMPTY_XY, _EMPTY_F32, _EMPTY_XY, _EMPTY_U32, _EMPTY_RGBA, _EMPTY_I16, 0)
        else:
            t_rows = transform_pool.dense_rows_of(entity_indices)
            s_rows = sprite_pool.dense_rows_of(entity_indices)
            t_view = transform_pool.active_view()
            s_view = sprite_pool.active_view()

            positions_xy = np.stack([t_view["position_x"][t_rows], t_view["position_y"][t_rows]], axis=1)
            stutter_offset = 0.0
            if self._composed is not None:
                stutter_offset = self._composed.game_state.lane_stutter_offset_y
            if stutter_offset != 0.0:
                self._apply_lane_stutter(positions_xy, entity_indices, stutter_offset)
            rotations_rad = t_view["rotation_rad"][t_rows]
            scales_xy = np.stack([t_view["scale_x"][t_rows], t_view["scale_y"][t_rows]], axis=1)
            texture_ids = s_view["texture_id"][s_rows]
            tint_rgba = np.stack(
                [s_view["tint_r"][s_rows], s_view["tint_g"][s_rows], s_view["tint_b"][s_rows], s_view["tint_a"][s_rows]],
                axis=1,
            )
            layer_z = s_view["layer_z"][s_rows]
            self._renderer.draw_batch(positions_xy, rotations_rad, scales_xy, texture_ids, tint_rgba, layer_z, count)
        self._renderer.end_frame()

    def _apply_lane_stutter(self, positions_xy, entity_indices, stutter_offset: float) -> None:
        """Soma `stutter_offset` na coluna Y so das entidades que SAO
        notas do Arcade 4K (`rhythm_threat`, `mode_tag==MODE_TAG_LANES`)
        dentro do batch de renderizacao -- HUD/receptores/nucleo ficam
        de fora. `positions_xy` e o array TEMPORARIO montado por
        `_render_frame` para este frame (nunca a pool)."""
        threat_pool = self._world.get_pool("rhythm_threat")
        active_count = threat_pool.count
        if active_count == 0:
            return
        threat_view = threat_pool.active_view()
        is_lanes = threat_view["mode_tag"] == MODE_TAG_LANES
        if not np.any(is_lanes):
            return
        lanes_entity_indices = threat_pool.active_entity_indices()[is_lanes]
        mask = np.isin(entity_indices, lanes_entity_indices)
        positions_xy[mask, 1] += stutter_offset

    def run(self) -> None:
        """Mesmo timing do `GameLoop.run` da engine (perf_counter + cap
        de fps), com `advance_frame` no lugar do `world.step`
        incondicional. A renderizacao acontece em TODO estado -- a arena
        fica visivel ao fundo dos overlays."""
        self._running = True
        min_frame_seconds = 1.0 / self._target_fps if self._target_fps > 0 else 0.0
        last_time = time.perf_counter()

        while self._running and not self._input_provider.wants_quit():
            self._input_provider.poll()

            now = time.perf_counter()
            delta_time = now - last_time
            last_time = now

            self.advance_frame(delta_time)
            self._sync_overlay()
            self._sync_camera_shake()
            self._sync_blindness()
            self._sync_low_health_danger()
            self._sync_bot_mode_indicator()
            self._sync_dev_mode_indicator()
            self._sync_phalanx_mode()
            self._sync_aim_cone()
            self._sync_ghost_trail()
            self._sync_corruption_glitch()
            self._sync_reactive_background()
            self._sync_hit_error_meter()
            self._sync_hitlag()
            self._sync_lane_playfield()
            self._sync_defender_playfield()
            self._sync_sparks()
            self._sync_beat_phase()
            self._sync_track_volume(delta_time)
            self._sync_vocal_muffle()
            self._sync_section_misses()
            self._sync_announcer()
            self._render_frame()

            elapsed = time.perf_counter() - now
            if min_frame_seconds > elapsed:
                time.sleep(min_frame_seconds - elapsed)
