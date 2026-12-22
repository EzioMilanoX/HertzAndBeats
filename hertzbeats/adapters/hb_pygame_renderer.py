"""PygameRenderer estendido com registro de texturas pre-renderizadas e visual radial."""
from __future__ import annotations

import math
from typing import Dict, Optional, Tuple

import numpy as np
import pygame

from ouroboros.adapters.pygame_backend.pygame_renderer import PygameRenderer

from hertzbeats.components.texture_ids import (
    TEX_CONVERGENCE_RING,
    TEX_DIGIT_BASE,
    TEX_DIGIT_PALETTE_BASE,
    TEX_PLAYER_CORE_BLUE,
    TEX_PLAYER_CORE_PINK,
    TEX_THREAT_FOCUS_HEXAGON,
    TEX_THREAT_POLARITY_BLUE,
    TEX_THREAT_POLARITY_PINK,
    TEX_THREAT_SLASH,
)

_INNER_MARK_COLOR = (250, 250, 255)
"""Cor FIXA do simbolo interno azul/rosa (quase-branco) -- contraste
alto contra QUALQUER tom de fundo, o mesmo criterio de icone que
funciona sem depender do matiz (acessibilidade a daltonismo)."""

_FLOW_TIER_PALETTE = (
    (90, 70, 160), (64, 200, 255), (255, 180, 64), (255, 90, 190), (140, 255, 120),
)
"""Paleta ciclica da linha de julgamento no Flow State -- cada tier de
50 combos extras avanca uma cor (`tier % len(paleta)`)."""

_GAME_MODE_ROW = "game_mode"
_HEAVY_MECHANIC_ROW = "heavy_mechanic"
_START_ROW = "start"
"""Mesmos literais de `hertzbeats.bootstrap.hertz_game_loop.GAME_MODE_ROW`/
`HEAVY_MECHANIC_ROW`/`START_ROW` -- duplicados de proposito (este
adapter nao importa o game loop, seria o sentido INVERSO de dependencia
adapter->orquestracao) pra reconhecer as 3 linhas especiais do menu de
opcoes (as 2 primeiras sao multipla escolha -- Defensor/Arcade 4K e
Nenhuma/Polaridade/Holds -- a ultima e o botao de Acao "Iniciar Fase")
e desenha-las SEM quadrado de marcar."""

_DRAW_CULL_MARGIN_PX = 10_000.0
"""Margem de culling em `draw_batch`: um sprite cujo centro esteja mais
longe que isto da Surface nao e' desenhado.

Serve a dois propositos de uma vez. O barato: sprite fora da tela nao
precisa de chamada de desenho. O importante: uma coordenada ABSURDA
(linha de pool ainda nao inicializada, tempo restante degenerado) fazia
o pygame LEVANTAR -- "center argument must be a pair of numbers", quando
o valor estoura o int de 32 bits do SDL -- e a excecao subia pelo loop
de render e derrubava o JOGO INTEIRO por causa de um unico sprite.
Reproduzido no Arcade 4K com relogio de audio degenerado: y chegou a
1.2e10. A margem e deliberadamente enorme (10 mil px) pra nunca poder
descartar um sprite legitimamente grande que ainda toque a tela -- o
lixo que isto barra esta 6 ordens de grandeza acima.

Bonus de graca: `not (a <= x <= b)` e' True para NaN, entao a mesma
comparacao tambem barra coordenada NaN, que levantaria ValueError no
`int()`.
"""

_GLITCH_BAR_COLOR = (5, 5, 8)
_GLITCH_MAX_BARS = 4
"""Modificador "Corrupcao" (Breakcore/Glitchhop): barras de estatica
horizontais cruzando a tela enquanto o modifier esta ativo -- posicao/
altura PSEUDO-aleatorias mas deterministicas (hash aritmetico simples
sobre `pygame.time.get_ticks()`, nunca `random` de verdade), puramente
COSMETICO -- mesma categoria de `_judgment_line_color`'s pulso (fora da
disciplina Zero-GC/determinismo do gameplay, que continua 100%
`IAudioClock`)."""

_RESULTS_HISTOGRAM_BAR_WIDTH = 14
_RESULTS_HISTOGRAM_BAR_GAP = 4
_RESULTS_HISTOGRAM_MAX_HEIGHT = 50
_RESULTS_HISTOGRAM_COLOR = (140, 130, 200)
_RESULTS_HISTOGRAM_CENTER_COLOR = (255, 214, 64)
"""Acessibilidade -- Histograma de Resultados: barras verticais sobre
`HertzGameLoop._results_histogram` (`compute_hit_error_histogram`,
`game_state.py`) -- a barra do MEIO (faixa mais proxima do tempo exato)
vem destacada em dourado, o resto em lilás neutro."""

_HIT_ERROR_METER_WIDTH = 220
_HIT_ERROR_METER_RANGE_SECONDS = 0.15
_HIT_ERROR_METER_RECENT_TICKS = 20
_HIT_ERROR_METER_COLOR = (200, 195, 240)
"""Acessibilidade -- Hit-Error Meter: barra fixa perto do rodape
mostrando os ULTIMOS `_HIT_ERROR_METER_RECENT_TICKS` acertos como riscos
(esquerda=cedo, direita=tarde, centro=no tempo exato) -- ensina o
jogador a corrigir o proprio ritmo visualmente (classico do Osu!/
StepMania). `_HIT_ERROR_METER_RANGE_SECONDS` e a escala da barra inteira
(mesma ordem de grandeza da janela de MISS)."""

_REACTIVE_BG_BAR_COUNT = 12
_REACTIVE_BG_MAX_HEIGHT = 60
_REACTIVE_BG_COLOR = (60, 45, 110)
"""Fundo Reativo (Juice Visual): fileira de barras tipo equalizador na
borda de baixo da tela, altura proporcional a `_background_intensity`
(publicada pelo `HertzGameLoop` -- quantos eventos ritmicos vem por ai,
olhando `ComposedGame.hit_times` a frente). Cada barra usa uma fase
DIFERENTE de seno (sobre o relogio de parede) pra nao subir/descer tudo
em bloco -- puramente cosmetico, decorativo, nunca parte do
julgamento."""

_GHOST_TRAIL_LENGTH = 10
_GHOST_TRAIL_COLOR = (140, 220, 255)
_GHOST_TRAIL_MAX_RADIUS = 9
"""Ghost Trails (Defensor -- mira): quantas posicoes passadas da mira
ficam no rastro (`RingBuffer` circular, tamanho FIXO -- nunca cresce) e
a cor/raio maximo do rastro mais recente, esmaecendo ate quase
invisivel na posicao mais antiga."""

_PHALANX_SHIELD_SEGMENTS = 16
_AIM_CONE_SEGMENTS = 16
_AIM_CONE_FILL_COLOR = (20, 16, 44)
_AIM_CONE_EDGE_COLOR = (52, 44, 96)
"""Mostrar o cone de mira: setor saindo do nucleo ate o anel de nascimento,
largura = a tolerancia de mira da fase (`aim_tolerance_degrees`, 45 a 20
graus pra cada lado). A Surface principal nao tem alfa: o "translucido" e'
uma cor so' um pouco acima do fundo, desenhada ANTES dos aneis e das
ameacas (mesmo truque do Ghost Trail/Sparks)."""
_JAM_ARC_RADIUS_PX = 20
_JAM_ARC_WIDTH_PX = 3
_JAM_ARC_SEGMENTS = 20
_JAM_ARC_COLOR = (255, 80, 96)
"""Mostrar o emperramento: arco ao redor da mira que se fecha enquanto a
arma esta emperrada (misfire do Defensor) -- cheio no misfire, some
quando o gatilho volta."""
_PHALANX_SHIELD_WIDTH_PX = 6
_PHALANX_SHIELD_DEFAULT_COLOR = (200, 200, 255)
"""Modo Falange (Undyne, Defensor): quantos segmentos aproximam o arco
do escudo (`_draw_phalanx_shield`) e a espessura da linha -- cor
DEFAULT (sem Paleta Dinamica ativa, `self._palette_tint is None`)."""

_HEARTBEAT_DECAY_RATE = 6.0
"""Heartbeat: quao rapido o pulso decai apos o inicio do compasso (maior
= "thump" mais curto e seco). Ver `_heartbeat_pulse`."""

_HEARTBEAT_RING_ZOOM = 0.05
"""Heartbeat: variacao MAXIMA (fracao) do raio do Anel de Julgamento no
pico do pulso -- +5%, sutil o bastante para nao atrapalhar a leitura da
mira."""

_HEARTBEAT_LANE_WARP = 0.05
"""Heartbeat: mesma variacao MAXIMA, aplicada a meia-largura das pistas
do Arcade 4K (Grid Warp)."""

_METRONOME_BAR_WIDTH = 10
_METRONOME_COLOR = (140, 120, 220)
"""Metronomo Periferico: 2 barras finas nas bordas esquerda/direita da
tela, cujo alfa pulsa com `beat_phase` -- um metronomo visual que nao
compete com a leitura da arena (fica na periferia da visao)."""

_SPARK_COLOR = (255, 214, 64)
"""Dourado -- mesmo tom de PERFECT (`_PERFECT_COLOR` em `texture_bank.py`),
reforcando a mesma associacao "isso foi impecavel"."""

_ARENA_BG_COLOR = (8, 6, 20)
"""MESMO tom de fundo de `begin_frame` (fora do Flow State) -- as
Sparks nao tem uma Surface `SRCALPHA` propria (series 128 linhas por
frame nao valeria o custo de outra Surface so pra alfa real), entao o
"sumir" e aproximado interpolando a cor RUMO ao fundo da arena em vez de
um alfa de verdade -- visualmente identico (funde com o fundo) sem
precisar de blit extra por faisca."""

_TUNNEL_COLOR = (2, 1, 6, 255)
"""Cor opaca do overlay do Colapso de Visao -- mesmo tom base da arena
(`begin_frame`, modo Defensor fora do Flow State) para nao criar um
contraste artificial nas bordas do campo de luz."""

_MEDAL_GLYPH_SIZE = 10
_MEDAL_GLYPH_GAP = 4
_MEDAL_GLYPH_COLOR = (255, 214, 64)
_MEDAL_MAX_GLYPHS = 6
"""Meta-Jogo -- Medalhas: quadrados pequenos desenhados em TEMPO REAL
(mesmo criterio de `_CHECKBOX_SIZE`/`_draw_modifier_row`, nunca uma
textura pre-renderizada) ao lado do rotulo de cada fase no menu, um por
modifier distinto ja vencido nela (`player_progress.json`)."""

_CHECKBOX_SIZE = 18
_CHECKBOX_GAP = 12
_CHECKBOX_COLOR = (250, 250, 255)
_CURSOR_HIGHLIGHT_COLOR = (255, 214, 64)
_CURSOR_HIGHLIGHT_PADDING = 10
"""Painel de checkboxes do seletor de minigame (Mecanicas Modulares):
o quadrado de marcar e o retangulo de destaque da linha em foco sao
desenhados em TEMPO REAL (`pygame.draw.rect`), nunca pre-renderizados
-- mesmo criterio de `_draw_inner_square`/`_draw_inner_triangle` (um
retangulo simples nao precisa de `font.render`, so o ROTULO de texto de
cada linha e uma Surface pronta)."""

_CAROUSEL_DOT_RADIUS = 4
_CAROUSEL_DOT_GAP = 14
_CAROUSEL_DOT_COLOR = (110, 100, 150)
_CAROUSEL_DOT_FOCUSED_COLOR = (255, 214, 64)
"""Indicador de posicao do Carrossel ("2 de 5"): fileira de pontos
procedurais (mesmo criterio dos glifos de medalha -- um numero pequeno
e variavel de itens nao pede uma textura pre-renderizada por contagem),
o ponto da entrada em foco pintado em destaque."""

_CALIBRATION_ONTIME_THRESHOLD_SECONDS = 0.02
"""Calibracao: desvio do ultimo toque abaixo disto conta como "NO TEMPO".
Foi apagada por engano junto com a entrada das constantes do gate de dev
(commit b422ba3) e a tela levantava NameError no primeiro toque."""

_DEV_MODE_SEQUENCE_LENGTH = 8
_DEV_MODE_DOT_RADIUS = 4
_DEV_MODE_DOT_GAP = 14
_DEV_MODE_DOT_MARGIN = 16
_DEV_MODE_PINK_COLOR = (255, 105, 180)
_DEV_MODE_DOT_EMPTY_COLOR = (60, 55, 90)
_DEV_MODE_PANEL_MARGIN = 16
_DEV_MODE_PANEL_LINE_GAP = 4
"""Developer Tools -- gate mestre dos cheats: `_DEV_MODE_SEQUENCE_LENGTH`
duplica de proposito `len(HertzGameLoop._DEV_MODE_SEQUENCE)` (mesmo
criterio de `_GAME_MODE_ROW` -- adapter nao importa o bootstrap).
Bolinhas de progresso (canto inferior esquerdo, MESMO criterio
procedural de `_CAROUSEL_DOT_RADIUS`, so' que alinhadas a ESQUERDA em
vez de centradas) e badge "[ DEV ]" (canto superior direito) usam o
mesmo rosa (`_DEV_MODE_PINK_COLOR`, duplicado de `texture_bank._PINK_COLOR`)."""
"""Tela de Calibracao: um toque com desvio absoluto ate isso do tempo do
metronomo mostra o feedback "NO TEMPO" em vez de "CEDO"/"TARDE" -- so 3
texturas discretas de feedback, nunca o valor continuo do desvio."""

_SCORE_MULTIPLIER_STEP = 0.05
_SCORE_MULTIPLIER_MIN = 0.10
_SCORE_MULTIPLIER_STEPS = 40
"""Previa do Multiplicador de Pontuacao no Pre-Voo: MESMO criterio da
calibracao de latencia ao vivo (`latency_{step}`, passos de 10 ms) --
uma textura por passo discreto de 0.05 entre 0.10 e 2.10 (`MIN_SCORE_
MULTIPLIER` ate acima de qualquer combinacao real de bonus), nunca
`font.render` no loop. `_draw_overlay` so ARREDONDA o float continuo
(`compute_score_multiplier`) pro passo mais proximo."""

_CAROUSEL_THUMBNAIL_FOCUSED_SIZE = (220, 220)
_CAROUSEL_THUMBNAIL_NEIGHBOR_SIZE = (130, 130)
_CAROUSEL_THUMBNAIL_SPACING_PX = 170
_CAROUSEL_THUMBNAIL_NEIGHBOR_DARKEN = 90
"""Carrossel Horizontal: a miniatura em FOCO usa
`_CAROUSEL_THUMBNAIL_FOCUSED_SIZE` (grande/brilhante); as vizinhas usam
`_CAROUSEL_THUMBNAIL_NEIGHBOR_SIZE` (menor) MULTIPLICADAS por
`_CAROUSEL_THUMBNAIL_NEIGHBOR_DARKEN` (0-255, `BLEND_RGB_MULT` -- mesma
tecnica ja usada por `_draw_low_health_danger`) uma unica vez no cache
(`cache_carousel_visuals`), nunca recalculado por frame. Espacadas
horizontalmente por `_CAROUSEL_THUMBNAIL_SPACING_PX` a partir do centro."""

_BLUR_DOWNSCALE_DIVISOR = 16
"""Estetica Reativa -- fundo desfocado: reduz a miniatura pra 1/16 do
tamanho da janela e escala de volta com interpolacao suave
(`smoothscale`) -- um "blur" barato e determinístico sem depender de
PIL/scipy, so pygame. Feito UMA vez ao cachear a miniatura, nunca por
frame."""

_PALETTE_RING_BLEND_FACTOR = 0.5
"""Paleta Dinamica: fracao do Lerp entre a cor NEUTRA do anel-guia e
`GameState.current_palette` -- 0.5 harmoniza com a capa do video sem
perder contraste/legibilidade contra a arena."""

_DOWNLOAD_PREVIEW_THUMBNAIL_SIZE = (240, 240)
_DOWNLOAD_TITLE_FONT_SIZE = 36
_DOWNLOAD_LABEL_FONT_SIZE = 26
_DOWNLOAD_TEXT_COLOR = (235, 235, 255)
_DOWNLOAD_ERROR_COLOR = (255, 80, 96)
_DOWNLOAD_LINK_COLOR = (160, 170, 210)
_DOWNLOAD_TITLE_MAX_CHARS = 42
_DOWNLOAD_ERROR_MAX_CHARS = 80
_DOWNLOAD_LINK_MAX_CHARS = 58
"""Pipeline de Importacao Direta -- Previa: titulo/canal/mensagem de
erro/link colado sao conteudo DINAMICO (o video importado muda toda
vez), entao NAO da pra pre-renderizar em `texture_bank.py` (que so
conhece strings FIXAS de antemao) -- `set_download_preview`/
`set_download_error`/`set_download_pasted_url` renderizam sob demanda,
UMA vez quando o dado chega (nunca por frame), truncando pra nunca
estourar a largura da janela (mesmo criterio ja usado pelos nomes de
fase curados). `_DOWNLOAD_LINK_COLOR` (um tom mais apagado que o texto
principal) marca o link colado como METADADO de contexto, nunca o
conteudo primario da tela."""


class HBPygameRenderer(PygameRenderer):
    """
    `PygameRenderer` da engine estendido para o Hertz & Beats com:

        - `register_texture(texture_id, surface)`: associa um inteiro de
          `sprite.texture_id` a uma Surface PRE-RENDERIZADA na tela de
          carregamento (digitos 0-9, palavras PERFECT/GOOD/MISS, pips).
          `draw_batch` blita a textura registrada; ids sem textura caem
          no desenho procedural (circulos -- nucleo, ameacas, mira).
        - `set_playfield(...)`: decoracao de arena POR MODO (aneis do
          Defensor, colunas + linha do Arcade), desenhada em
          `begin_frame` e sincronizada pelo `HertzGameLoop` a cada
          troca de fase.
        - Barras procedurais quando a escala e anisotropica (Notas
          Longas/Scratch do Arcade 4K).
        - `tint_a == 0` oculta o sprite (usado pelo HUD para zeros a
          esquerda e palavras expiradas).
        - Juice de Parry (Hitlag Visual Simulado, Defensor): `begin_frame`/
          `draw_batch` viram NO-OP enquanto `set_freeze_active(True)`
          estiver ligado -- a Surface simplesmente nao e tocada, entao o
          ultimo frame desenhado continua na tela ("congelado") sem
          nenhum custo extra de copia. `end_frame` aplica um filtro de
          cor invertida quando `set_color_invert(True)` -- publicado
          pelo `HertzGameLoop` por EXATAMENTE 1 frame, no instante em
          que o congelamento termina. `BLEND_RGB_SUB` em pygame calcula
          `destino = destino - fonte` (nao o inverso), entao um negativo
          de verdade (`resultado = 255 - original`) exige DOIS passos:
          `scratch = branco - frame_atual` (SUB), depois `frame_atual =
          scratch` (blit opaco simples) -- ver `_invert_surface`.
        - Screen Shake: `draw_batch` soma `self._cam_dx`/`self._cam_dy`
          a CADA posicao antes de desenhar -- campos JA EXISTENTES na
          `PygameRenderer` base (ROADMAP M1/M2, `set_camera_offset`,
          default no-op na ABC). Nao inventamos um mecanismo novo aqui,
          so passamos a LER o que a base ja guarda (o override completo
          de `draw_batch` deste adapter, por causa do registro de
          texturas, nao chamava `super().draw_batch()` e por isso
          ignorava o offset ate agora). Quem ESCREVE o offset a cada
          frame e o `HertzGameLoop`, lendo `GameState.shake_intensity`
          (mesmo padrao ja usado por `set_overlay`/`set_notice`/
          `set_flow_mode` -- sincronizacao de apresentacao vive no game
          loop, nunca dentro de um `ISystem`).

    Continua respeitando o contrato `IRenderer`: uma unica chamada
    `draw_batch` por frame cruzando a fronteira core->adapter. O laco
    por sprite vive AQUI no adapter, fora da jurisdicao Zero-GC do
    gameplay (mesma nota honesta do renderer base da engine).
    """

    def __init__(self) -> None:
        super().__init__()
        self._textures: Dict[int, pygame.Surface] = {}
        self._playfield_kind: Optional[str] = None
        self._playfield_params: Dict = {}
        self._overlay_surfaces: Dict[str, pygame.Surface] = {}
        self._overlay_mode: Optional[str] = None
        self._overlay_modifier_panel: Optional[dict] = None
        self._overlay_practice_enabled: Optional[bool] = None
        self._overlay_rank: Optional[str] = None
        self._overlay_hub_cursor: int = 0
        self._overlay_hub_categories: Tuple[str, ...] = ()
        self._overlay_carousel_category: Optional[str] = None
        self._overlay_carousel_stage_index: Optional[int] = None
        self._overlay_carousel_position: int = 0
        self._overlay_carousel_count: int = 0
        self._overlay_carousel_locked: bool = False
        self._overlay_carousel_progress: Optional[dict] = None
        self._overlay_carousel_bpm: float = 0.0
        self._overlay_carousel_duration_seconds: float = 0.0
        self._overlay_carousel_neighbor_stage_ids: Tuple[Optional[str], ...] = ()
        self._overlay_preflight_stage_index: Optional[int] = None
        self._overlay_score_multiplier: float = 1.0
        self._overlay_vault_stats: Optional[dict] = None
        self._overlay_calibration_progress: Optional[tuple] = None
        self._overlay_hit_error_histogram: Optional[tuple] = None
        self._overlay_b_side_info: Optional[dict] = None
        self._overlay_download_stage: Optional[str] = None
        self._overlay_roguelite_info: Optional[dict] = None
        # Pipeline de Importacao Direta: titulo/canal/miniatura da Previa
        # e a mensagem de erro sao conteudo DINAMICO (o video importado
        # muda toda vez) -- ao contrario do resto do overlay (textos
        # FIXOS pre-renderizados em `texture_bank.py`), essas 3 Surfaces
        # so podem ser preparadas quando o dado chega de verdade
        # (`set_download_preview`/`set_download_error`, UMA vez cada,
        # nunca por frame -- mesmo criterio de "fase de carregamento" do
        # resto do jogo, so que aqui o "carregamento" e' o instante em
        # que a Previa/erro chega pela fila).
        self._download_preview_title_surface: Optional[pygame.Surface] = None
        self._download_preview_uploader_surface: Optional[pygame.Surface] = None
        self._download_preview_thumbnail_surface: Optional[pygame.Surface] = None
        self._download_error_surface: Optional[pygame.Surface] = None
        self._latency_suggestion_surface: Optional[pygame.Surface] = None
        """A partida sugere a latencia: a pergunta da tela de resultados,
        renderizada 1x por `set_latency_suggestion` (nunca por frame)."""
        self._download_pasted_url_surface: Optional[pygame.Surface] = None
        self._notice_key: Optional[str] = None
        self._bot_mode_active: bool = False
        """Developer Tools -- Auto-Play: liga o indicador piscante
        "[ AUTO-PLAY ]" em `end_frame` -- campo SEPARADO de `_notice_key`
        de proposito (nunca compartilha o mesmo slot): notices como
        `latency_X`/`ironman_progress_N` ja aparecem DURANTE
        `FLOW_PLAYING`/`FLOW_PAUSED`, e um unico slot compartilhado faria
        um brigar com o outro pela mesma Surface a cada frame."""
        self._dev_mode_active: bool = False
        self._dev_mode_code_progress: int = 0
        self._dev_mode_unlock_all_active: bool = False
        """Developer Tools -- gate mestre: sincronizados TODO frame por
        `HertzGameLoop._sync_dev_mode_indicator`, independente de
        `_flow` -- o badge "[ DEV ]" fica visivel em QUALQUER tela
        (ao contrario do indicador do Auto-Play, so' visivel durante
        PLAYING)."""
        self._phalanx_active: bool = False
        self._phalanx_aim_angle_rad: float = 0.0
        self._phalanx_shield_arc_half_rad: float = 0.0
        self._aim_cone_active: bool = False
        self._aim_cone_angle_rad: float = 0.0
        self._aim_cone_half_rad: float = 0.0
        self._jam_fraction: float = 0.0
        self._jam_cursor_x: float = 0.0
        self._jam_cursor_y: float = 0.0
        """Modo Falange (Undyne, Defensor): sincronizados TODO frame por
        `HertzGameLoop._sync_phalanx_mode` -- consumidos em `begin_frame`
        (arco do escudo, mesmo playfield "radial" do anel de julgamento)
        pra desenhar sobre o anel, na cor da Paleta Dinamica atual
        (`self._palette_tint`)."""
        self._dim_surface: Optional[pygame.Surface] = None
        self._flow_mode_active: bool = False
        self._flow_tier: int = 0
        self._vignette_surface: Optional[pygame.Surface] = None
        self._blindness_active: bool = False
        self._tunnel_surface: Optional[pygame.Surface] = None
        self._freeze_active: bool = False
        self._color_invert_pending: bool = False
        self._invert_surface: Optional[pygame.Surface] = None
        self._low_health_danger_active: bool = False
        self._danger_red_surface: Optional[pygame.Surface] = None
        self._danger_blue_surface: Optional[pygame.Surface] = None
        # Ghost Trails (Defensor -- mira): RingBuffer circular de tamanho
        # FIXO (nunca cresce/aloca por frame) com as ULTIMAS posicoes da
        # mira -- `_ghost_trail_count` satura em `_GHOST_TRAIL_LENGTH`.
        self._ghost_trail_xs = [0.0] * _GHOST_TRAIL_LENGTH
        self._ghost_trail_ys = [0.0] * _GHOST_TRAIL_LENGTH
        self._ghost_trail_write_index: int = 0
        self._ghost_trail_count: int = 0
        self._glitch_intensity: float = 0.0
        self._background_intensity: float = 0.0
        self._hit_error_buffer = None
        self._hit_error_write_index: int = 0
        self._hit_error_filled_count: int = 0
        self._spark_xs = None
        self._spark_ys = None
        self._spark_angles = None
        self._spark_lengths = None
        self._spark_alphas = None
        self._spark_count: int = 0
        self._beat_phase: float = 0.0
        # Carrossel Horizontal + Estetica Reativa: miniaturas/fundo/paleta
        # CACHEADOS por stage_id -- construidos UMA vez (ao entrar no
        # Carrossel, via `cache_carousel_visuals`), nunca por frame. Fases
        # sem miniatura (todo o repositorio hoje) nunca aparecem aqui --
        # `_draw_carousel_overlay` cai pro placeholder generico.
        self._thumbnail_cache: Dict[str, Dict] = {}
        self._background_surface: Optional[pygame.Surface] = None
        self._palette_tint: Optional[Tuple[int, int, int]] = None

    def register_texture(self, texture_id: int, surface: "pygame.Surface") -> None:
        """Registra `surface` (ja convertida com alpha) para `texture_id`.
        Chamado apenas na fase de carregamento, nunca no loop."""
        self._textures[int(texture_id)] = surface

    def register_overlay_surface(self, key: str, surface: "pygame.Surface") -> None:
        """Registra uma superficie de overlay de meta-jogo (titulo do
        menu, nomes de fase, PAUSADO, GAME OVER, ...) pre-renderizada na
        composicao. Chaves consumidas por `_draw_overlay`."""
        self._overlay_surfaces[key] = surface

    def set_overlay(
        self,
        mode: Optional[str],
        modifier_panel: Optional[dict] = None,
        practice_enabled: Optional[bool] = None,
        rank: Optional[str] = None,
        hub_cursor: int = 0,
        hub_categories: Tuple[str, ...] = (),
        carousel_category: Optional[str] = None,
        carousel_stage_index: Optional[int] = None,
        carousel_position: int = 0,
        carousel_count: int = 0,
        carousel_locked: bool = False,
        carousel_progress: Optional[dict] = None,
        carousel_bpm: float = 0.0,
        carousel_duration_seconds: float = 0.0,
        carousel_neighbor_stage_ids: Tuple[Optional[str], ...] = (),
        preflight_stage_index: Optional[int] = None,
        score_multiplier: float = 1.0,
        vault_stats: Optional[dict] = None,
        calibration_progress: Optional[tuple] = None,
        hit_error_histogram: Optional[tuple] = None,
        b_side_info: Optional[dict] = None,
        download_stage: Optional[str] = None,
        roguelite_info: Optional[dict] = None,
    ) -> None:
        """Publica o estado do Novo Fluxo de Menus (Experiencia Arcade) a
        desenhar sobre o frame: `None` (jogando, sem overlay) ou uma das
        `FLOW_*` de `hertz_game_loop.py` ("title", "hub", "carousel",
        "preflight", "vault", "calibration", "paused", "game_over",
        "results", "download_hub"). `modifier_panel`/`practice_enabled`
        (Pre-Voo, so musicas do jogador -- `None` em fase curada) sao o
        MESMO painel de checkboxes de sempre. `rank` (Meta-Jogo, so em
        "results"). `hub_categories`: as categorias VISIVEIS do HUB, prontas
        (`HertzGameLoop.hub_categories()` -- o adapter nao guarda uma copia
        da lista, que ja ficou para tras uma vez); `hub_cursor` e' um indice
        nela.
        `carousel_*` (Meta-Jogo -- Carrossel): SO a entrada em FOCO
        (posicao/contagem/indice original/trancada/progresso salvo),
        nunca a lista inteira -- o Carrossel mostra uma musica de cada
        vez no centro da tela. `preflight_stage_index` + `score_multiplier`
        (Meta-Jogo -- Multiplicador de Pontuacao, previa ao vivo).
        `vault_stats`/`calibration_progress`: dados agregados das telas
        dedicadas. `hit_error_histogram` (Acessibilidade, so em
        "results"): tupla de `RESULTS_HISTOGRAM_BIN_COUNT` contagens ja
        prontas (`compute_hit_error_histogram`, calculada 1x na
        transicao). `carousel_neighbor_stage_ids` (Carrossel Horizontal):
        janela de `stage_id`s ao REDOR do foco (tamanho impar, o do meio
        e' o foco, `None` em slots sem musica) -- usada so pra escolher
        qual miniatura CACHEADA blitar em cada posicao do filme (nunca
        recalculada aqui, ver `cache_carousel_visuals`). `download_stage`
        (Pipeline de Importacao Direta, so em "download_hub"): sub-estado
        atual (`_DOWNLOAD_STAGE_*` de `hertz_game_loop.py`) -- o
        titulo/canal/miniatura da Previa e a mensagem de erro (conteudo
        DINAMICO) sao publicados por `set_download_preview`/
        `set_download_error`, chamados SO' quando o dado muda (nunca
        aqui, que roda todo frame).
        `roguelite_info` (Rogue-lite Endgame, so em "roguelite_map"/
        "roguelite_reward"): dict com `screen` ("map"/"reward"),
        `cursor`, `health`, `stage_level` e ou `song_choices`
        (`((indice_original, modifier_ou_None), ...)`, "map") ou
        `perk_choices` (tupla de `perk_id`, "reward") -- os NOMES das
        musicas reusam as texturas `stage_{indice}`/`stage_{indice}_sel`
        ja registradas (nenhum texto dinamico novo).
        Chamado pelo `HertzGameLoop` a cada frame."""
        self._overlay_mode = mode
        self._overlay_modifier_panel = modifier_panel
        self._overlay_practice_enabled = practice_enabled
        self._overlay_rank = rank
        self._overlay_hub_cursor = int(hub_cursor)
        self._overlay_hub_categories = hub_categories
        self._overlay_carousel_category = carousel_category
        self._overlay_carousel_stage_index = carousel_stage_index
        self._overlay_carousel_position = int(carousel_position)
        self._overlay_carousel_count = int(carousel_count)
        self._overlay_carousel_locked = bool(carousel_locked)
        self._overlay_carousel_progress = carousel_progress
        self._overlay_carousel_bpm = float(carousel_bpm)
        self._overlay_carousel_neighbor_stage_ids = tuple(carousel_neighbor_stage_ids)
        self._overlay_carousel_duration_seconds = float(carousel_duration_seconds)
        self._overlay_preflight_stage_index = preflight_stage_index
        self._overlay_score_multiplier = float(score_multiplier)
        self._overlay_vault_stats = vault_stats
        self._overlay_calibration_progress = calibration_progress
        self._overlay_hit_error_histogram = hit_error_histogram
        self._overlay_b_side_info = b_side_info
        self._overlay_download_stage = download_stage
        self._overlay_roguelite_info = roguelite_info

    def set_notice(self, key: Optional[str]) -> None:
        """Aviso transiente (superficie de overlay pre-registrada, ex.
        calibracao de latencia), desenhado no topo em QUALQUER estado --
        inclusive durante o gameplay. `None` oculta."""
        self._notice_key = key

    def set_bot_mode_active(self, active: bool) -> None:
        """Developer Tools -- Auto-Play: liga/desliga o indicador
        piscante "[ AUTO-PLAY ]" (`end_frame`). Chamado todo frame por
        `HertzGameLoop._sync_bot_mode_indicator` -- mesma familia de
        `set_low_health_danger`."""
        self._bot_mode_active = bool(active)

    def set_dev_mode_state(self, active: bool, code_progress: int, unlock_all_active: bool) -> None:
        """Developer Tools -- gate mestre: estado sincronizado TODO
        frame por `HertzGameLoop._sync_dev_mode_indicator`, lido pelo
        badge/bolinhas de progresso/painel lateral em `end_frame`."""
        self._dev_mode_active = bool(active)
        self._dev_mode_code_progress = int(code_progress)
        self._dev_mode_unlock_all_active = bool(unlock_all_active)

    def set_phalanx_state(self, active: bool, aim_angle_rad: float, shield_arc_half_rad: float) -> None:
        """Modo Falange (Undyne, Defensor): estado sincronizado TODO
        frame por `HertzGameLoop._sync_phalanx_mode` -- consumido em
        `begin_frame` (arco do escudo desenhado sobre o anel de
        julgamento "radial"). O crosshair convencional some sozinho via
        `tint_a=0` no ECS (`PlayerInputSystem`), nenhum estado extra
        precisa viver aqui pra isso."""
        self._phalanx_active = bool(active)
        self._phalanx_aim_angle_rad = float(aim_angle_rad)
        self._phalanx_shield_arc_half_rad = float(shield_arc_half_rad)

    def set_aim_cone(
        self, active: bool, aim_angle_rad: float, half_angle_rad: float,
        jam_fraction: float, cursor_x: float, cursor_y: float,
    ) -> None:
        """Mostrar o cone e o emperramento (Defensor): sincronizado TODO
        frame por `HertzGameLoop._sync_aim_cone`, so' floats -- desenhado
        em `begin_frame` (`_draw_aim_cone`/`_draw_jam_arc`). `jam_fraction`
        e' o que FALTA do emperramento (1 = acabou de emperrar, 0 = livre)."""
        self._aim_cone_active = bool(active)
        self._aim_cone_angle_rad = float(aim_angle_rad)
        self._aim_cone_half_rad = float(half_angle_rad)
        self._jam_fraction = float(jam_fraction)
        self._jam_cursor_x = float(cursor_x)
        self._jam_cursor_y = float(cursor_y)

    def _draw_aim_cone(self, center: Tuple[int, int], radius: float) -> None:
        """Setor da tolerancia de mira, do nucleo ate `radius`. Mesma
        convencao de angulo `x=cx+r*cos(a), y=cy+r*sin(a)` de
        `_draw_phalanx_shield` (nunca `pygame.draw.arc`)."""
        if not self._aim_cone_active or self._aim_cone_half_rad <= 0.0:
            return
        center_x, center_y = center
        start = self._aim_cone_angle_rad - self._aim_cone_half_rad
        span = 2.0 * self._aim_cone_half_rad
        points = [center]
        for i in range(_AIM_CONE_SEGMENTS + 1):
            angle = start + span * (i / _AIM_CONE_SEGMENTS)
            points.append((center_x + radius * math.cos(angle), center_y + radius * math.sin(angle)))
        pygame.draw.polygon(self._surface, _AIM_CONE_FILL_COLOR, points)
        pygame.draw.lines(self._surface, _AIM_CONE_EDGE_COLOR, True, points, 1)

    def _draw_jam_arc(self) -> None:
        """Arco de recarga ao redor da mira enquanto a arma esta emperrada:
        comeca fechado (360 graus) e se abre ate sumir."""
        fraction = self._jam_fraction
        if not self._aim_cone_active or fraction <= 0.0:
            return
        span = math.tau * min(fraction, 1.0)
        start = -math.pi / 2.0
        points = []
        for i in range(_JAM_ARC_SEGMENTS + 1):
            angle = start + span * (i / _JAM_ARC_SEGMENTS)
            points.append((
                self._jam_cursor_x + _JAM_ARC_RADIUS_PX * math.cos(angle),
                self._jam_cursor_y + _JAM_ARC_RADIUS_PX * math.sin(angle),
            ))
        pygame.draw.lines(self._surface, _JAM_ARC_COLOR, False, points, _JAM_ARC_WIDTH_PX)

    def set_flow_mode(self, active: bool) -> None:
        """Flow State (Arcade 4K): escurece o fundo da arena enquanto o
        combo se mantiver acima do limiar -- a "imersao total" que resta
        no lado puramente visual depois que o `UIRenderSystem` ja apagou
        todo o HUD. Chamado pelo `HertzGameLoop` na transicao de combo."""
        self._flow_mode_active = bool(active)

    def set_flow_tier(self, tier: int) -> None:
        """Sem HUD, o jogador perde a nocao de quanto o combo avancou
        alem do limiar do Flow -- este `tier` (`combo // limiar`, 0 fora
        do Flow) avanca a cor E o pulso da linha de julgamento a cada 50
        acertos adicionais (`begin_frame`), uma dica visual sutil que
        nao exige nenhum texto/HUD de volta. Chamado pelo
        `HertzGameLoop` todo frame (nao so na transicao -- o tier muda
        DENTRO do Flow, sem cruzar o limiar de novo)."""
        self._flow_tier = int(tier)

    def set_vignette_surface(self, surface: "pygame.Surface") -> None:
        """Registra a Surface do Vignette Flash (preta, com um buraco
        circular transparente focado na linha de julgamento) --
        pre-renderizada UMA vez em `texture_bank.build_and_register_vignette_surface`,
        nunca reconstruida por frame."""
        self._vignette_surface = surface

    def set_blindness_active(self, active: bool) -> None:
        """Liga/desliga o blit do Vignette Flash -- publicado pelo
        `HertzGameLoop` a cada frame a partir de `GameState.is_blinded`
        (mesmo padrao de `set_flow_mode`/`set_overlay`: sincronizacao de
        apresentacao vive no game loop, nunca dentro de um `ISystem`)."""
        self._blindness_active = bool(active)

    def set_freeze_active(self, active: bool) -> None:
        """Juice de Parry (Hitlag): liga/desliga a suspensao de
        `begin_frame`/`draw_batch` -- publicado pelo `HertzGameLoop` a
        cada frame a partir de `GameState.visual_freeze_frames > 0`."""
        self._freeze_active = bool(active)

    def set_color_invert(self, active: bool) -> None:
        """Juice de Parry: arma o flash de cor invertida para o PROXIMO
        `end_frame` -- o `HertzGameLoop` so publica `True` por exatamente
        1 frame (o instante em que o congelamento termina), entao nao ha
        necessidade de auto-consumo aqui: o proximo `set_color_invert(False)`
        do frame seguinte ja desarma."""
        self._color_invert_pending = bool(active)

    def record_ghost_trail_position(self, x: float, y: float) -> None:
        """Ghost Trails (Defensor -- mira): grava a posicao ATUAL da mira
        no RingBuffer circular (`_ghost_trail_write_index` avanca 1 slot
        por chamada, voltando ao inicio ao encher -- nenhuma lista
        cresce). Chamado pelo `HertzGameLoop` todo frame de `FLOW_PLAYING`
        no Defensor."""
        self._ghost_trail_xs[self._ghost_trail_write_index] = float(x)
        self._ghost_trail_ys[self._ghost_trail_write_index] = float(y)
        self._ghost_trail_write_index = (self._ghost_trail_write_index + 1) % _GHOST_TRAIL_LENGTH
        self._ghost_trail_count = min(self._ghost_trail_count + 1, _GHOST_TRAIL_LENGTH)

    def reset_ghost_trail(self) -> None:
        """Esvazia o rastro -- chamado pelo `HertzGameLoop` a cada troca
        de fase, pra um rastro da fase ANTERIOR nao "vazar" pro inicio
        da proxima (mesmo criterio de `_last_miss_count_seen` zerado em
        `_start_stage`)."""
        self._ghost_trail_count = 0
        self._ghost_trail_write_index = 0

    def _draw_ghost_trail(self) -> None:
        """Desenha os slots PREENCHIDOS do rastro, do mais ANTIGO (quase
        invisivel) ao mais RECENTE (raio/alfa maximo) -- em `begin_frame`,
        ANTES do `draw_batch` real desenhar a mira na posicao atual por
        cima, pra parecer uma esteira deixada para tras. Sem alfa real
        (a Surface principal nao tem `SRCALPHA`), o "esmaecer" e
        aproximado interpolando RUMO ao fundo da arena -- mesmo truque
        ja usado pelas Sparks."""
        count = self._ghost_trail_count
        if count == 0:
            return
        background = (2, 1, 6) if self._flow_mode_active else (8, 6, 20)
        for i in range(count):
            # i=0 e o slot mais ANTIGO ainda vivo, i=count-1 e o mais RECENTE
            slot = (self._ghost_trail_write_index - count + i) % _GHOST_TRAIL_LENGTH
            fraction = (i + 1) / count
            x = int(self._ghost_trail_xs[slot])
            y = int(self._ghost_trail_ys[slot])
            radius = max(1, int(_GHOST_TRAIL_MAX_RADIUS * fraction))
            color = tuple(
                int(bg + (fg - bg) * fraction) for bg, fg in zip(background, _GHOST_TRAIL_COLOR)
            )
            pygame.draw.circle(self._surface, color, (x, y), radius, 1)

    def _draw_phalanx_shield(self, center: Tuple[int, int], judgment_radius: float) -> None:
        """Modo Falange (Undyne): arco espesso sobre o anel de
        julgamento, de `aim_angle - arco/2` ate `aim_angle + arco/2`,
        na cor da Paleta Dinamica atual (`self._palette_tint`, mesma
        fonte de `_tinted_ring_color` -- neutro/branco-azulado sem
        nenhuma paleta ativa). Pontos calculados com a MESMA convencao
        `x=cx+r*cos(a), y=cy+r*sin(a)` usada em TODO o resto do jogo
        (posicao de ameacas/crosshair) -- deliberadamente NAO usa
        `pygame.draw.arc` (a convencao de angulo dele, com Y de tela
        pra baixo, inverte visualmente em relacao a essa formula, um
        jeito facil de desenhar o arco do lado ERRADO sem perceber).
        `pygame.draw.lines` com `width` da' a espessura sem alocar
        nenhuma Surface nova -- so uma lista Python transiente de
        pontos, mesmo criterio ja aceito por `_draw_carousel_filmstrip`/
        `_draw_dot_row`."""
        if not self._phalanx_active:
            return
        half_arc = self._phalanx_shield_arc_half_rad
        if half_arc <= 0.0:
            return
        aim_angle = self._phalanx_aim_angle_rad
        color = self._palette_tint if self._palette_tint is not None else _PHALANX_SHIELD_DEFAULT_COLOR
        center_x, center_y = center
        points = []
        for i in range(_PHALANX_SHIELD_SEGMENTS + 1):
            t = i / _PHALANX_SHIELD_SEGMENTS
            angle = aim_angle - half_arc + t * (2.0 * half_arc)
            points.append((
                center_x + judgment_radius * math.cos(angle),
                center_y + judgment_radius * math.sin(angle),
            ))
        pygame.draw.lines(self._surface, color, False, points, _PHALANX_SHIELD_WIDTH_PX)

    def set_background_intensity(self, intensity: float) -> None:
        """Fundo Reativo: `0.0..1.0` publicado pelo `HertzGameLoop`
        (quantos eventos ritmicos vem nos proximos instantes, olhando
        `ComposedGame.hit_times` a frente) -- desenhado em `begin_frame`,
        antes de qualquer decoracao de arena."""
        self._background_intensity = float(intensity)

    def _draw_reactive_background(self) -> None:
        """Fileira de barras tipo equalizador na borda de baixo,
        altura escalada por `_background_intensity` -- cada barra usa
        uma fase de seno DIFERENTE (indice * offset fixo) sobre o
        relogio de parede, pra nao subirem/descerem todas em bloco.
        Puramente cosmetico (mesma categoria de `_judgment_line_color`),
        desenhado ANTES da decoracao de arena (fundo, nunca por cima do
        gameplay)."""
        if self._background_intensity <= 0.0:
            return
        ticks = pygame.time.get_ticks() / 1000.0
        bar_width = self._width / _REACTIVE_BG_BAR_COUNT
        for i in range(_REACTIVE_BG_BAR_COUNT):
            wobble = 0.5 + 0.5 * math.sin(ticks * 6.0 + i * 0.8)
            height = int(_REACTIVE_BG_MAX_HEIGHT * self._background_intensity * wobble)
            if height <= 0:
                continue
            rect = pygame.Rect(int(i * bar_width), self._height - height, int(bar_width) + 1, height)
            pygame.draw.rect(self._surface, _REACTIVE_BG_COLOR, rect)

    def set_hit_error_data(self, buffer, write_index: int, filled_count: int) -> None:
        """Acessibilidade -- Hit-Error Meter: publica a MESMA referencia
        do RingBuffer de `GameState.hit_delta_buffer` (nunca uma copia)
        mais o cursor de escrita e quantos slots ja tem dado de verdade.
        `buffer=None` (fora de `FLOW_PLAYING`) desliga o desenho."""
        self._hit_error_buffer = buffer
        self._hit_error_write_index = int(write_index)
        self._hit_error_filled_count = int(filled_count)

    def _draw_hit_error_meter(self) -> None:
        """Barra fixa perto do rodape com os ULTIMOS acertos como riscos
        verticais -- esquerda=cedo, direita=tarde, o risco dourado no
        centro marca "no tempo exato". So os `_HIT_ERROR_METER_RECENT_TICKS`
        mais recentes aparecem, esmaecendo do mais novo (opaco) ao mais
        antigo (quase invisivel)."""
        if self._hit_error_buffer is None or self._hit_error_filled_count == 0:
            return
        center_x = self._width // 2
        y = self._height - 34
        half_width = _HIT_ERROR_METER_WIDTH // 2
        pygame.draw.line(self._surface, (90, 85, 120), (center_x - half_width, y), (center_x + half_width, y), 2)
        pygame.draw.line(self._surface, (255, 214, 64), (center_x, y - 7), (center_x, y + 7), 2)

        capacity = self._hit_error_buffer.shape[0]
        count = min(self._hit_error_filled_count, _HIT_ERROR_METER_RECENT_TICKS)
        for i in range(count):
            slot = (self._hit_error_write_index - 1 - i) % capacity
            delta = float(self._hit_error_buffer[slot])
            clamped = max(-_HIT_ERROR_METER_RANGE_SECONDS, min(_HIT_ERROR_METER_RANGE_SECONDS, delta))
            x = center_x + int((clamped / _HIT_ERROR_METER_RANGE_SECONDS) * half_width)
            fade = 1.0 - (i / count)
            color = tuple(int(c * (0.25 + 0.75 * fade)) for c in _HIT_ERROR_METER_COLOR)
            pygame.draw.line(self._surface, color, (x, y - 9), (x, y + 9), 2)

    def _draw_hit_error_histogram(self, center_x: int, y: int) -> int:
        """Acessibilidade -- Histograma de Resultados: barras verticais
        sobre `_overlay_hit_error_histogram` (contagens JA prontas,
        `compute_hit_error_histogram` -- nenhum bucketing aqui). A barra
        do MEIO (faixa mais proxima do tempo exato) fica destacada em
        dourado. `None`/tudo zerado (fase sem PERFECT/GOOD nenhum) e um
        no-op silencioso."""
        histogram = self._overlay_hit_error_histogram
        if not histogram:
            return 0
        peak = max(histogram)
        if peak <= 0:
            return 0
        bin_count = len(histogram)
        center_bin = bin_count // 2
        total_width = bin_count * _RESULTS_HISTOGRAM_BAR_WIDTH + (bin_count - 1) * _RESULTS_HISTOGRAM_BAR_GAP
        start_x = center_x - total_width // 2
        for i, count in enumerate(histogram):
            height = int(_RESULTS_HISTOGRAM_MAX_HEIGHT * (count / peak))
            if height <= 0:
                continue
            color = _RESULTS_HISTOGRAM_CENTER_COLOR if i == center_bin else _RESULTS_HISTOGRAM_COLOR
            x = start_x + i * (_RESULTS_HISTOGRAM_BAR_WIDTH + _RESULTS_HISTOGRAM_BAR_GAP)
            rect = pygame.Rect(x, y + (_RESULTS_HISTOGRAM_MAX_HEIGHT - height), _RESULTS_HISTOGRAM_BAR_WIDTH, height)
            pygame.draw.rect(self._surface, color, rect)
        return _RESULTS_HISTOGRAM_MAX_HEIGHT

    def set_glitch_intensity(self, intensity: float) -> None:
        """Modificador "Corrupcao": `0.0` (desligado, `_draw_glitch_bars`
        vira no-op) ou um valor `> 0.0` (mais barras/mais grossas quanto
        maior) enquanto o modifier estiver ativo -- publicado pelo
        `HertzGameLoop`, nunca decidido aqui."""
        self._glitch_intensity = float(intensity)

    def _draw_glitch_bars(self) -> None:
        """Barras de estatica horizontais, posicao/altura PSEUDO-
        aleatorias (hash aritmetico deterministico sobre o relogio de
        parede -- nunca `random` de verdade, e puramente cosmetico,
        fora da jurisdicao Zero-GC/determinismo do gameplay)."""
        if self._glitch_intensity <= 0.0:
            return
        tick_seed = pygame.time.get_ticks() // 60
        bar_count = min(_GLITCH_MAX_BARS, max(1, int(_GLITCH_MAX_BARS * self._glitch_intensity)))
        for i in range(bar_count):
            seed = (tick_seed * 2654435761 + i * 97) & 0xFFFFFFFF
            y = seed % self._height
            bar_height = 2 + (seed // 997) % 6
            pygame.draw.rect(self._surface, _GLITCH_BAR_COLOR, pygame.Rect(0, y, self._width, bar_height))

    def set_low_health_danger(self, active: bool) -> None:
        """Danger Visual (Meta-Jogo -- Roleta Russa/1 de vida): liga/
        desliga a aberracao cromatica desenhada TODO frame em
        `end_frame` enquanto ativo -- publicado pelo `HertzGameLoop`
        (`GameState.health == 1`), nunca decidido aqui."""
        self._low_health_danger_active = bool(active)

    def set_sparks(self, xs, ys, angles, lengths, alphas, count: int) -> None:
        """Juice Visual -- Sparks: publica os buffers do `SparkSystem`
        (Zero-GC, nenhuma copia -- so guarda as REFERENCIAS) para o
        proximo `end_frame` desenhar via `pygame.draw.line`. Chamado
        TODO frame pelo `HertzGameLoop` (`_sync_sparks`), mesma familia
        de `_sync_camera_shake`/`_sync_blindness`."""
        self._spark_xs = xs
        self._spark_ys = ys
        self._spark_angles = angles
        self._spark_lengths = lengths
        self._spark_alphas = alphas
        self._spark_count = int(count)

    def set_beat_phase(self, phase: float) -> None:
        """Heartbeat: fase `[0, 1)` do compasso ATUAL (`now_seconds %
        beat_duration / beat_duration`, calculada pelo `HertzGameLoop` a
        partir de `GameState.bpm`) -- usada para pulsar o Anel de
        Julgamento/pistas (`begin_frame`) e o Metronomo Periferico
        (`end_frame`). Publicada TODO frame, mesma familia de
        sincronizacao de `_sync_camera_shake`."""
        self._beat_phase = float(phase)

    def set_playfield(self, kind: Optional[str], **params) -> None:
        """Define a decoracao de arena do MODO ativo, desenhada a cada
        `begin_frame`. Chamado pelo `HertzGameLoop` a cada troca de fase:

            "radial" -- aneis-guia do Defensor (spawn + anel de julgamento):
                center_x, center_y, spawn_radius, judgment_radius,
                tunnel_radius (Colapso de Visao -- opcional, `None`/
                ausente = sem overlay, ver `_draw_vision_tunnel`)
            "lanes"  -- colunas + linha de julgamento do Arcade 4K:
                lane_xs (iteravel), lane_half_width, judgment_y, height
            None     -- sem decoracao.
        """
        self._playfield_kind = kind
        self._playfield_params = params

    @staticmethod
    def probe_display_size() -> Tuple[int, int]:
        """Resolucao do monitor atual, consultada ANTES de criar a
        janela (para `fit_config_to_display`). Inicializa apenas o
        subsistema de video do pygame, sem abrir janela."""
        if not pygame.display.get_init():
            pygame.display.init()
        info = pygame.display.Info()
        return int(info.current_w), int(info.current_h)

    def initialize(self, width: int, height: int, title: str) -> None:
        super().initialize(width, height, title)
        self._dim_surface = pygame.Surface((width, height), pygame.SRCALPHA)
        self._dim_surface.fill((4, 2, 12, 216))
        # Surface de RASCUNHO (nao pre-renderizada -- reescrita a cada
        # flash) para o filtro de cor invertida: `BLEND_RGB_SUB` calcula
        # `destino - fonte`, entao para obter `255 - original` e preciso
        # preencher de branco e SUBTRAIR o frame atual (a ordem inversa
        # do que se poderia supor) -- ver `end_frame`.
        self._invert_surface = pygame.Surface((width, height))
        # Colapso de Visao: ao contrario do Vignette Flash (buraco de
        # tamanho FIXO, pre-renderizado uma vez), o raio do campo de luz
        # interpola continuamente -- precisa ser redesenhado (fill +
        # circulo transparente) a CADA frame sobre esta Surface
        # persistente (nunca uma nova por frame).
        self._tunnel_surface = pygame.Surface((width, height), pygame.SRCALPHA).convert_alpha()
        # Danger Visual (Roleta Russa/1 de vida): 2 Surfaces de RASCUNHO
        # persistentes (nunca criadas por frame) para a aberracao
        # cromatica -- ver `_draw_low_health_danger`.
        self._danger_red_surface = pygame.Surface((width, height))
        self._danger_blue_surface = pygame.Surface((width, height))

    def show_loading_message(self, message: str, submessage: str = "") -> None:
        """Tela de carregamento imediata (ex.: 'analisando musica nova').
        Renderizacao direta com font.render -- permitido: roda na fase de
        carregamento, nunca no loop de gameplay.

        `pygame.event.pump()` e' obrigatorio aqui, nao cosmetico: durante a
        analise da IA (dezenas de segundos por musica) o processo nao volta
        ao loop principal, e um app que nao atende a fila de mensagens por
        alguns segundos e' marcado pelo Windows como "Nao Respondendo" --
        janela cinza, as vezes branca. O jogador ve um travamento e mata o
        processo no meio da analise, que ai nunca termina de cachear e
        repete tudo na abertura seguinte.

        `pump()` e nao `get()`: atende o SO sem CONSUMIR os eventos, que
        seguem na fila para o loop de gameplay ler depois -- `get()` aqui
        engoliria um QUIT legitimo do jogador.
        """
        if not pygame.font.get_init():
            pygame.font.init()
        pygame.event.pump()
        font = pygame.font.Font(None, 40)
        self._surface.fill((8, 6, 20))
        text = font.render(message, True, (235, 235, 255))
        self._surface.blit(
            text,
            (self._width // 2 - text.get_width() // 2, self._height // 2 - text.get_height() // 2),
        )
        if submessage:
            small = pygame.font.Font(None, 26)
            hint = small.render(submessage, True, (150, 150, 185))
            self._surface.blit(
                hint,
                (
                    self._width // 2 - hint.get_width() // 2,
                    self._height // 2 - text.get_height() // 2 + text.get_height() + 14,
                ),
            )
        pygame.display.flip()
        pygame.event.pump()

    def set_window_icon(self, icon_path: str) -> None:
        """Define o icone da janela/barra de tarefas a partir de um PNG.
        No-op silencioso se o arquivo nao existir (icone e opcional)."""
        try:
            pygame.display.set_icon(pygame.image.load(icon_path))
        except (FileNotFoundError, pygame.error):
            pass

    def begin_frame(self) -> None:
        if self._freeze_active:
            return  # Juice de Parry: repete o ultimo frame desenhado, pixel por pixel
        self._surface.fill((2, 1, 6) if self._flow_mode_active else (8, 6, 20))
        if self._background_surface is not None:
            # Fundo Imersivo (Estetica Reativa): imagem ESTATICA ja pronta
            # (desfocada/escurecida uma vez em `cache_carousel_visuals`) --
            # so um blit, nenhum calculo por frame.
            self._surface.blit(self._background_surface, (0, 0))
        self._draw_reactive_background()
        kind = self._playfield_kind
        if kind is None:
            return
        params = self._playfield_params
        pulse = self._heartbeat_pulse()
        if kind == "radial":
            center = (int(params["center_x"]), int(params["center_y"]))
            judgment_radius = float(params["judgment_radius"]) * (1.0 + _HEARTBEAT_RING_ZOOM * pulse)
            self._draw_aim_cone(center, float(params["spawn_radius"]))
            pygame.draw.circle(self._surface, self._tinted_ring_color((36, 28, 70)), center, int(params["spawn_radius"]), 1)
            pygame.draw.circle(self._surface, self._tinted_ring_color((90, 70, 160)), center, int(judgment_radius), 2)
            self._draw_ghost_trail()
            self._draw_phalanx_shield(center, judgment_radius)
            self._draw_jam_arc()
        if kind == "lanes":
            height = int(params["height"])
            judgment_y = int(params["judgment_y"])
            lane_half = int(float(params["lane_half_width"]) * (1.0 + _HEARTBEAT_LANE_WARP * pulse))
            for lane_x in params["lane_xs"]:
                column = pygame.Rect(int(lane_x) - lane_half, 0, lane_half * 2, height)
                pygame.draw.rect(self._surface, (16, 13, 36), column)
                pygame.draw.line(self._surface, (36, 28, 70), (column.left, 0), (column.left, height))
                pygame.draw.line(self._surface, (36, 28, 70), (column.right, 0), (column.right, height))
            pygame.draw.line(
                self._surface, self._judgment_line_color(),
                (0, judgment_y), (int(params.get("width", self._width)), judgment_y),
                4 if self._flow_tier > 0 else 2,
            )

    def _heartbeat_pulse(self) -> float:
        """Heartbeat (Juice Visual): 1.0 EXATAMENTE no inicio do
        compasso, decaindo exponencialmente ate quase 0 na proxima
        batida (`beat_phase` publicado por `set_beat_phase` todo frame)
        -- um "thump" ritmico, nao uma oscilacao simetrica (que deixaria
        o anel/pistas MENORES que o normal na metade do compasso, o
        oposto do efeito pedido)."""
        return math.exp(-self._beat_phase * _HEARTBEAT_DECAY_RATE)

    def _judgment_line_color(self) -> Tuple[int, int, int]:
        """Cor da linha de julgamento: neutra fora do Flow State; dentro
        dele, avanca por `_FLOW_TIER_PALETTE` a cada tier de 50 combos
        extras e PULSA em brilho (seno sobre o relogio de parede --
        puramente cosmetico, sem nenhuma decisao de jogabilidade aqui,
        entao fora da disciplina Zero-GC do gameplay)."""
        if self._flow_tier <= 0:
            return (90, 70, 160)
        base = _FLOW_TIER_PALETTE[self._flow_tier % len(_FLOW_TIER_PALETTE)]
        pulse = 0.7 + 0.3 * math.sin(pygame.time.get_ticks() / 180.0)
        return tuple(min(255, int(channel * pulse)) for channel in base)

    def end_frame(self) -> None:
        if self._color_invert_pending and self._invert_surface is not None:
            self._invert_surface.fill((255, 255, 255))
            self._invert_surface.blit(self._surface, (0, 0), special_flags=pygame.BLEND_RGB_SUB)
            self._surface.blit(self._invert_surface, (0, 0))
        self._draw_sparks()
        self._draw_peripheral_metronome()
        self._draw_vision_tunnel()
        if self._blindness_active and self._vignette_surface is not None:
            self._surface.blit(self._vignette_surface, (0, 0))
        if self._overlay_mode is not None:
            self._draw_overlay()
        if self._notice_key is not None:
            self._blit_centered(self._notice_key, self._width // 2, 64)
        self._draw_bot_mode_indicator()
        self._draw_dev_mode_badge()
        self._draw_unlock_all_persistent_badge()
        self._draw_dev_mode_progress_dots()
        self._draw_dev_mode_panel()
        self._draw_hit_error_meter()
        self._draw_glitch_bars()
        self._draw_low_health_danger()
        super().end_frame()

    def _draw_dev_mode_badge(self) -> None:
        """Developer Tools -- badge "[ DEV ]" SEMPRE visivel (qualquer
        `_flow`, inclusive PLAYING), canto superior direito -- rosa
        quando `_dev_mode_active`, cinza quando nao (2 texturas
        pre-renderizadas escolhidas por bool, mesmo criterio das
        variantes "_sel" do HUB)."""
        key = "dev_badge_on" if self._dev_mode_active else "dev_badge_off"
        surface = self._overlay_surfaces.get(key)
        if surface is None:
            return
        self._surface.blit(surface, (self._width - surface.get_width() - 16, 12))

    def _draw_unlock_all_persistent_badge(self) -> None:
        """Developer Tools -- Unlock All: "[ TUDO DESBLOQUEADO ]"
        SEMPRE visivel enquanto `_dev_mode_unlock_all_active`
        (INDEPENDENTE de `_dev_mode_active`/gate -- ao contrario do
        painel lateral, que some quando o gate desliga). Desenhado logo
        ABAIXO do badge "[ DEV ]" -- confirma de relance que o cheat
        esta ativo, sem precisar navegar ate uma fase de Campanha pra
        ver o efeito de verdade (destrancar) acontecendo."""
        if not self._dev_mode_unlock_all_active:
            return
        surface = self._overlay_surfaces.get("unlock_all_persistent_badge")
        if surface is None:
            return
        self._surface.blit(surface, (self._width - surface.get_width() - 16, 36))

    def _draw_dev_mode_progress_dots(self) -> None:
        """Developer Tools -- bolinhas no canto inferior esquerdo
        mostrando quantas teclas da sequencia secreta ja foram
        acertadas -- SO' aparecem com progresso > 0 (nada acertado
        ainda = nada na tela, evita ruido visual constante). MESMO
        criterio procedural de `_draw_dot_row` (Carrossel), so'
        alinhadas a ESQUERDA em vez de centradas."""
        if self._dev_mode_code_progress <= 0:
            return
        radius = _DEV_MODE_DOT_RADIUS
        y = self._height - 24
        for i in range(_DEV_MODE_SEQUENCE_LENGTH):
            color = _DEV_MODE_PINK_COLOR if i < self._dev_mode_code_progress else _DEV_MODE_DOT_EMPTY_COLOR
            x = _DEV_MODE_DOT_MARGIN + radius + i * _DEV_MODE_DOT_GAP
            pygame.draw.circle(self._surface, color, (x, y), radius)

    def _draw_dev_mode_panel(self) -> None:
        """Developer Tools -- painel lateral (SO' com `_dev_mode_active`)
        listando os 3 cheats disponiveis -- Auto-Play/Unlock All
        destacam em verde quando JA ATIVOS (`_bot_mode_active`/
        `_dev_mode_unlock_all_active`, ambos estado PERSISTENTE); Reset
        de Save nunca destaca (acao unica, sem "ligado/desligado")."""
        if not self._dev_mode_active:
            return
        x = _DEV_MODE_PANEL_MARGIN
        y = _DEV_MODE_PANEL_MARGIN
        y += self._blit_left("dev_panel_title", x, y) + 8
        y += self._blit_left(
            "dev_panel_bot_mode_active" if self._bot_mode_active else "dev_panel_bot_mode", x, y
        ) + _DEV_MODE_PANEL_LINE_GAP
        y += self._blit_left(
            "dev_panel_unlock_all_active" if self._dev_mode_unlock_all_active else "dev_panel_unlock_all",
            x, y,
        ) + _DEV_MODE_PANEL_LINE_GAP
        self._blit_left("dev_panel_wipe_save", x, y)

    def _blit_left(self, key: str, x: int, y: int) -> int:
        """Blita a superficie `key` alinhada a ESQUERDA em `x`, topo em
        `y`; retorna a altura consumida (0 se a chave nao foi
        registrada) -- mesmo contrato de `_blit_centered`, so' sem
        centralizar (usado SO' pelo painel lateral de Developer Tools,
        unico texto do jogo alinhado a esquerda)."""
        surface = self._overlay_surfaces.get(key)
        if surface is None:
            return 0
        self._surface.blit(surface, (x, y))
        return surface.get_height()

    def _draw_bot_mode_indicator(self) -> None:
        """Developer Tools -- Auto-Play: "[ AUTO-PLAY ]" piscando (alfa
        em seno sobre o relogio de parede, MESMO criterio de
        `_draw_title_overlay`'s "press_space") -- desenhado ABAIXO do
        `_notice_key` (y=104 vs y=64) pra nunca sobrepor um aviso
        transiente que calhe de aparecer ao mesmo tempo (ex.: ajuste de
        latencia com Auto-Play ligado)."""
        if not self._bot_mode_active:
            return
        surface = self._overlay_surfaces.get("auto_play_active")
        if surface is None:
            return
        blink = 0.5 + 0.5 * math.sin(pygame.time.get_ticks() / 260.0)
        surface.set_alpha(int(90 + blink * 165))
        self._surface.blit(surface, (self._width // 2 - surface.get_width() // 2, 104))
        surface.set_alpha(255)

    def _draw_low_health_danger(self) -> None:
        """Danger Visual (1 de vida): aberracao cromatica -- uma copia
        VERMELHA do frame ja pronto (overlay incluso) desloca 2px pra
        ESQUERDA, uma copia AZUL desloca 2px pra DIREITA, ambas somadas
        (`BLEND_RGB_ADD`) por cima do original -- "panico visual
        induzido" no ultimo ponto de vida. `BLEND_RGB_MULT` por
        (255,40,40)/(40,40,255) isola cada canal ANTES do deslocamento
        (zera os outros 2 quase por completo), entao a soma só acrescenta
        uma franja de cor nas bordas dos elementos em movimento, nunca
        escurece a tela. 2 Surfaces de rascunho persistentes (criadas 1x
        em `initialize`), nenhuma alocacao por frame."""
        if not self._low_health_danger_active:
            return
        if self._danger_red_surface is None or self._danger_blue_surface is None:
            return
        self._danger_red_surface.blit(self._surface, (0, 0))
        self._danger_red_surface.fill((255, 40, 40), special_flags=pygame.BLEND_RGB_MULT)
        self._surface.blit(self._danger_red_surface, (-2, 0), special_flags=pygame.BLEND_RGB_ADD)

        self._danger_blue_surface.blit(self._surface, (0, 0))
        self._danger_blue_surface.fill((40, 40, 255), special_flags=pygame.BLEND_RGB_MULT)
        self._surface.blit(self._danger_blue_surface, (2, 0), special_flags=pygame.BLEND_RGB_ADD)

    def _draw_sparks(self) -> None:
        """Juice Visual -- Sparks: laco escalar sobre o pool fixo (128
        por padrao) publicado por `set_sparks`, desenhando cada faisca
        VIVA (alfa > 0) como uma linha reta que parte de `(x, y)` no
        angulo armazenado, comprimento e alfa ja resolvidos pelo
        `SparkSystem` (nunca recalculados aqui). `pygame.draw.line` nao
        alfa-mescla numa Surface opaca, entao o "sumir" e aproximado
        interpolando a cor RUMO ao fundo da arena (ver `_ARENA_BG_COLOR`)
        -- visualmente equivalente a um fade, sem precisar de outra
        Surface `SRCALPHA` so para 128 linhas curtas."""
        count = self._spark_count
        if count == 0:
            return
        xs, ys, angles, lengths, alphas = (
            self._spark_xs, self._spark_ys, self._spark_angles, self._spark_lengths, self._spark_alphas
        )
        bg_r, bg_g, bg_b = _ARENA_BG_COLOR
        spark_r, spark_g, spark_b = _SPARK_COLOR
        cam_dx, cam_dy = self._cam_dx, self._cam_dy
        for i in range(count):
            alpha = float(alphas[i])
            if alpha <= 1.0:
                continue
            length = float(lengths[i])
            if length <= 0.5:
                continue
            fraction = alpha / 255.0
            color = (
                int(bg_r + (spark_r - bg_r) * fraction),
                int(bg_g + (spark_g - bg_g) * fraction),
                int(bg_b + (spark_b - bg_b) * fraction),
            )
            x = float(xs[i]) + cam_dx
            y = float(ys[i]) + cam_dy
            angle = float(angles[i])
            end_x = x + math.cos(angle) * length
            end_y = y + math.sin(angle) * length
            pygame.draw.line(self._surface, color, (x, y), (end_x, end_y), 2)

    def _draw_peripheral_metronome(self) -> None:
        """Metronomo Periferico (Heartbeat): 2 barras finas nas bordas
        esquerda/direita da tela, cujo brilho pulsa com `beat_phase` --
        um metronomo visual na PERIFERIA da visao, que nunca compete com
        a leitura da arena central. MESMO truque de "fade" por
        interpolacao de cor RUMO ao fundo (ver `_draw_sparks`) em vez de
        alfa de verdade -- sem Surface extra. No-op antes do primeiro
        playfield (menu inicial sem fase carregada ainda)."""
        if self._playfield_kind is None:
            return
        pulse = self._heartbeat_pulse()
        bg_r, bg_g, bg_b = _ARENA_BG_COLOR
        m_r, m_g, m_b = _METRONOME_COLOR
        color = (
            int(bg_r + (m_r - bg_r) * pulse),
            int(bg_g + (m_g - bg_g) * pulse),
            int(bg_b + (m_b - bg_b) * pulse),
        )
        bar_width = _METRONOME_BAR_WIDTH
        pygame.draw.rect(self._surface, color, pygame.Rect(0, 0, bar_width, self._height))
        pygame.draw.rect(
            self._surface, color, pygame.Rect(self._width - bar_width, 0, bar_width, self._height)
        )

    def _draw_vision_tunnel(self) -> None:
        """Colapso de Visao (Defensor -- "vision_tunnel", Tolerancia
        Organica): cobre a arena com um overlay opaco quase-preto, com
        um furo circular TOTALMENTE TRANSPARENTE (raio = `tunnel_radius`
        publicado via `set_playfield`, reinterpolado todo frame pelo
        `VisionTunnelSystem`) centrado no nucleo -- esconde o spawn de
        ameacas fora do campo de luz sem tocar NENHUMA fisica/velocidade
        (essas continuam lendo `GameState.current_judgment_radius`, fixo
        desde a composicao). Redesenhado a cada frame sobre a Surface
        persistente `_tunnel_surface` (nunca uma nova por frame) porque,
        ao contrario do Vignette Flash de tamanho fixo, o raio aqui
        interpola continuamente -- nao da pra pre-renderizar uma vez so.
        No-op fora do playfield radial, sem `tunnel_radius` publicado, ou
        quando o campo ja cobre a janela inteira (nada a esconder)."""
        if self._playfield_kind != "radial":
            return
        radius = self._playfield_params.get("tunnel_radius")
        if radius is None or radius >= max(self._width, self._height):
            return
        params = self._playfield_params
        surface = self._tunnel_surface
        surface.fill(_TUNNEL_COLOR)
        pygame.draw.circle(
            surface, (0, 0, 0, 0), (int(params["center_x"]), int(params["center_y"])), int(radius)
        )
        self._surface.blit(surface, (0, 0))

    def _blit_centered(self, key: str, center_x: int, y: int) -> int:
        """Blita a superficie `key` centrada horizontalmente em
        `center_x`, topo em `y`; retorna a altura consumida (0 se a
        chave nao foi registrada)."""
        surface = self._overlay_surfaces.get(key)
        if surface is None:
            return 0
        self._surface.blit(surface, (center_x - surface.get_width() // 2, y))
        return surface.get_height()

    def _digit_surface(self, digit: int) -> Optional["pygame.Surface"]:
        return self._textures.get(TEX_DIGIT_BASE + digit)

    def _measure_number(self, value: int) -> Tuple[int, int]:
        """Largura/altura que `_blit_number(value, ...)` vai consumir,
        SEM desenhar -- pro chamador centralizar um grupo (numero + rotulo
        + separador) antes de blitar qualquer coisa."""
        width = 0
        height = 0
        for char in str(max(0, int(value))):
            surface = self._digit_surface(int(char))
            if surface is not None:
                width += surface.get_width()
                height = max(height, surface.get_height())
        return width, height

    def _blit_number(self, value: int, x: int, y: int) -> int:
        """Blita `value` (inteiro >= 0) digito a digito com os MESMOS
        sprites 0-9 do HUD de jogo (`TEX_DIGIT_BASE`, ja registrados por
        `build_and_register_hud_textures`) -- nenhuma textura nova por
        numero exibido nos menus, so aritmetica sobre os 10 digitos que
        ja existem (mesma preferencia de "aritmetica sobre arrays" do
        pacote de Juice/Meta-Jogo anterior). Desenha a partir de `x`
        (esquerda) e retorna a largura total consumida."""
        cursor_x = x
        for char in str(max(0, int(value))):
            surface = self._digit_surface(int(char))
            if surface is not None:
                self._surface.blit(surface, (cursor_x, y))
                cursor_x += surface.get_width()
        return cursor_x - x

    def _blit_seconds_padded(self, seconds: int, x: int, y: int) -> int:
        """MESMO `_blit_number`, mas com um "0" a esquerda se `seconds`
        tiver 1 digito -- um relogio mm:ss sempre mostra 2 digitos de
        segundos (`3:05`, nunca `3:5`)."""
        seconds = max(0, int(seconds))
        cursor_x = x
        if seconds < 10:
            zero = self._digit_surface(0)
            if zero is not None:
                self._surface.blit(zero, (cursor_x, y))
                cursor_x += zero.get_width()
        cursor_x += self._blit_number(seconds, cursor_x, y)
        return cursor_x - x

    def _blit_fraction_centered(self, numerator: int, denominator: int, center_x: int, y: int) -> int:
        """`numerador / denominador` centralizado em `center_x` (Meta-
        Jogo -- Arquivos/Calibracao: fases vencidas de quantas existem,
        toques dados de quantos faltam) -- o separador "/" e a UNICA
        Surface pre-renderizada aqui, os numeros vem do atlas de digitos
        do HUD (`_blit_number`)."""
        num_w, num_h = self._measure_number(numerator)
        den_w, den_h = self._measure_number(denominator)
        slash = self._overlay_surfaces.get("slash")
        slash_w = slash.get_width() if slash is not None else 0
        slash_h = slash.get_height() if slash is not None else 0
        total_width = num_w + slash_w + den_w
        x = center_x - total_width // 2
        x += self._blit_number(numerator, x, y)
        if slash is not None:
            self._surface.blit(slash, (x, y))
            x += slash_w
        self._blit_number(denominator, x, y)
        return max(num_h, slash_h, den_h)

    def _blit_label_and_number_centered(self, label_key: str, value: int, center_x: int, y: int, gap: int = 8) -> int:
        """`rotulo NUMERO` centralizado (ex.: "BPM 128") -- rotulo
        pre-renderizado, numero pelo atlas de digitos do HUD."""
        label = self._overlay_surfaces.get(label_key)
        label_w = label.get_width() if label is not None else 0
        label_h = label.get_height() if label is not None else 0
        num_w, num_h = self._measure_number(value)
        total_gap = gap if label is not None else 0
        x = center_x - (label_w + total_gap + num_w) // 2
        if label is not None:
            self._surface.blit(label, (x, y))
            x += label_w + total_gap
        self._blit_number(value, x, y)
        return max(label_h, num_h)

    def _blit_duration_centered(self, label_key: str, total_seconds: float, center_x: int, y: int, gap: int = 8) -> int:
        """`rotulo mm:ss` centralizado (ex.: "DURACAO 2:45") -- MESMO
        criterio de `_blit_label_and_number_centered`, com os segundos
        sempre em 2 digitos (`_blit_seconds_padded`)."""
        minutes = int(total_seconds // 60)
        seconds = int(total_seconds % 60)
        label = self._overlay_surfaces.get(label_key)
        colon = self._overlay_surfaces.get("colon")
        label_w = label.get_width() if label is not None else 0
        label_h = label.get_height() if label is not None else 0
        min_w, min_h = self._measure_number(minutes)
        colon_w = colon.get_width() if colon is not None else 0
        sec_w, sec_h = self._measure_number(seconds if seconds >= 10 else seconds + 10)
        total_gap = gap if label is not None else 0
        x = center_x - (label_w + total_gap + min_w + colon_w + sec_w) // 2
        if label is not None:
            self._surface.blit(label, (x, y))
            x += label_w + total_gap
        x += self._blit_number(minutes, x, y)
        if colon is not None:
            self._surface.blit(colon, (x, y))
            x += colon_w
        self._blit_seconds_padded(seconds, x, y)
        return max(label_h, min_h, sec_h)

    def _draw_dot_row(self, count: int, focused_index: int, center_x: int, y: int) -> int:
        """Meta-Jogo -- Carrossel: fileira de pontos procedurais
        indicando "posicao N de `count`" -- desenhados em TEMPO REAL
        (mesmo criterio dos glifos de medalha), nunca uma textura por
        contagem possivel."""
        if count <= 1:
            return 0
        total_width = (count - 1) * _CAROUSEL_DOT_GAP
        start_x = center_x - total_width // 2
        radius = _CAROUSEL_DOT_RADIUS
        for i in range(count):
            color = _CAROUSEL_DOT_FOCUSED_COLOR if i == focused_index else _CAROUSEL_DOT_COLOR
            pygame.draw.circle(self._surface, color, (start_x + i * _CAROUSEL_DOT_GAP, y + radius), radius)
        return radius * 2

    def _draw_stage_row(self, key: str, medal_count: int, center_x: int, y: int) -> int:
        """Meta-Jogo -- Medalhas: blita o rotulo de UMA fase (mesmo
        `_blit_centered` de sempre) e, se `medal_count > 0`, desenha uma
        fileira de pequenos quadrados dourados a DIREITA dele -- um por
        modifier distinto ja vencido nessa fase/musica
        (`player_progress.json`), capada em `_MEDAL_MAX_GLYPHS` (mais
        que isso na tela vira ruido, nao informacao). Procedural
        (`pygame.draw.rect`), mesmo criterio de `_draw_modifier_row` --
        um quadrado simples nao precisa de textura pre-renderizada."""
        surface = self._overlay_surfaces.get(key)
        if surface is None:
            return 0
        label_width = surface.get_width()
        height = surface.get_height()
        self._surface.blit(surface, (center_x - label_width // 2, y))

        glyph_count = min(medal_count, _MEDAL_MAX_GLYPHS)
        if glyph_count > 0:
            glyph_x = center_x + label_width // 2 + _MEDAL_GLYPH_GAP
            glyph_y = y + height // 2 - _MEDAL_GLYPH_SIZE // 2
            for i in range(glyph_count):
                rect = pygame.Rect(
                    glyph_x + i * (_MEDAL_GLYPH_SIZE + _MEDAL_GLYPH_GAP),
                    glyph_y, _MEDAL_GLYPH_SIZE, _MEDAL_GLYPH_SIZE,
                )
                pygame.draw.rect(self._surface, _MEDAL_GLYPH_COLOR, rect)
        return height

    def _draw_medal_glyphs_centered(self, medal_count: int, center_x: int, y: int) -> int:
        """MESMOS glifos de `_draw_stage_row`, mas centralizados sozinhos
        (sem rotulo ao lado) -- usado pelo Carrossel, que ja mostra o
        nome da fase em foco numa linha propria acima."""
        glyph_count = min(medal_count, _MEDAL_MAX_GLYPHS)
        if glyph_count <= 0:
            return 0
        total_width = glyph_count * _MEDAL_GLYPH_SIZE + (glyph_count - 1) * _MEDAL_GLYPH_GAP
        glyph_x = center_x - total_width // 2
        for i in range(glyph_count):
            rect = pygame.Rect(
                glyph_x + i * (_MEDAL_GLYPH_SIZE + _MEDAL_GLYPH_GAP), y, _MEDAL_GLYPH_SIZE, _MEDAL_GLYPH_SIZE,
            )
            pygame.draw.rect(self._surface, _MEDAL_GLYPH_COLOR, rect)
        return _MEDAL_GLYPH_SIZE

    def _draw_modifier_row(self, label_key: str, checked, is_cursor: bool, center_x: int, y: int) -> int:
        """Desenha UMA linha do painel de checkboxes do seletor de
        minigame (Mecanicas Modulares): um pequeno quadrado desenhado em
        TEMPO REAL (preenchido se `checked`, so contorno se nao -- mesmo
        padrao de `_draw_inner_square`, nenhum `font.render`) a esquerda
        do rotulo pre-renderizado `label_key`. `checked=None` (linha
        especial `_GAME_MODE_ROW`) omite o quadrado -- o rotulo ja vem
        com as setas "< DEFENSOR >"/"< ARCADE 4K >" prontas. A linha em
        FOCO (`is_cursor`) ganha um retangulo de destaque ao redor.
        Retorna a altura consumida (0 se o rotulo nao foi registrado),
        mesmo contrato de `_blit_centered`, pra encadear no `y` do
        chamador."""
        surface = self._overlay_surfaces.get(label_key)
        if surface is None:
            return 0
        label_width = surface.get_width()
        height = surface.get_height()
        has_checkbox = checked is not None
        box_span = (_CHECKBOX_SIZE + _CHECKBOX_GAP) if has_checkbox else 0
        total_width = label_width + box_span
        left = center_x - total_width // 2

        if has_checkbox:
            box_rect = pygame.Rect(left, y + height // 2 - _CHECKBOX_SIZE // 2, _CHECKBOX_SIZE, _CHECKBOX_SIZE)
            pygame.draw.rect(self._surface, _CHECKBOX_COLOR, box_rect, 0 if checked else 2)
            label_x = left + box_span
        else:
            label_x = left
        self._surface.blit(surface, (label_x, y))

        if is_cursor:
            highlight_rect = pygame.Rect(
                left - _CURSOR_HIGHLIGHT_PADDING, y - _CURSOR_HIGHLIGHT_PADDING // 2,
                total_width + _CURSOR_HIGHLIGHT_PADDING * 2, height + _CURSOR_HIGHLIGHT_PADDING,
            )
            pygame.draw.rect(self._surface, _CURSOR_HIGHLIGHT_COLOR, highlight_rect, 2)
        return height

    def _draw_overlay(self) -> None:
        """Desenha o overlay do estado publicado por `set_overlay` usando
        apenas superficies pre-renderizadas (nenhum font.render aqui)."""
        self._surface.blit(self._dim_surface, (0, 0))
        center_x = self._width // 2

        if self._overlay_mode == "title":
            self._draw_title_overlay(center_x)
        elif self._overlay_mode == "hub":
            self._draw_hub_overlay(center_x)
        elif self._overlay_mode == "carousel":
            self._draw_carousel_overlay(center_x)
        elif self._overlay_mode == "download_hub":
            self._draw_download_hub_overlay(center_x)
        elif self._overlay_mode == "preflight":
            self._draw_preflight_overlay(center_x)
        elif self._overlay_mode == "vault":
            self._draw_vault_overlay(center_x)
        elif self._overlay_mode == "calibration":
            self._draw_calibration_overlay(center_x)
        elif self._overlay_mode == "paused":
            self._blit_centered("paused", center_x, int(self._height * 0.40))
            self._blit_centered("hint_paused", center_x, self._height - 110)
        elif self._overlay_mode == "game_over":
            self._blit_centered("game_over", center_x, int(self._height * 0.40))
            self._blit_centered("hint_end", center_x, self._height - 110)
        elif self._overlay_mode == "results":
            y = int(self._height * 0.40)
            y += self._blit_centered("results", center_x, y) + 10
            # Meta-Jogo -- Rank: so preenchido pelo HertzGameLoop na
            # transicao pra resultados (calculado 1x, nunca por frame).
            if self._overlay_rank is not None:
                y += self._blit_centered(f"rank_{self._overlay_rank}", center_x, y) + 10
            y += self._draw_hit_error_histogram(center_x, y + 8)
            suggestion = self._latency_suggestion_surface
            if suggestion is not None:
                self._surface.blit(suggestion, (center_x - suggestion.get_width() // 2, y + 24))
            self._blit_centered("hint_results", center_x, self._height - 110)
        elif self._overlay_mode == "roguelite_map":
            self._draw_roguelite_map_overlay(center_x)
        elif self._overlay_mode == "roguelite_reward":
            self._draw_roguelite_reward_overlay(center_x)

    def _draw_roguelite_status(self, center_x: int, y: int) -> int:
        """Rogue-lite Endgame: vida + nivel da corrida, MESMA linha,
        topo das 2 telas (Mapa/Recompensa) -- reusa `_blit_label_and_
        number_centered` (atlas de digitos do HUD, nenhum `font.render`
        no loop)."""
        info = self._overlay_roguelite_info or {}
        height = self._blit_label_and_number_centered(
            "label_rogue_health", int(info.get("health", 0)), center_x, y,
        )
        height = max(height, self._blit_label_and_number_centered(
            "label_rogue_level", int(info.get("stage_level", 1)), center_x + 160, y,
        ))
        return height

    def _draw_roguelite_map_overlay(self, center_x: int) -> None:
        """Mapa Rogue-lite: as 2 opcoes de musica sorteadas (nome via
        `stage_{indice}`/`stage_{indice}_sel`, ja registradas pra TODA
        fase -- ver `texture_bank.py`), cada uma com o rotulo do
        modifier de Mind Games forcado logo abaixo."""
        info = self._overlay_roguelite_info or {}
        y = int(self._height * 0.10)
        y += self._blit_centered("roguelite_map_title", center_x, y) + 20
        y += self._draw_roguelite_status(center_x, y) + 30

        song_choices = info.get("song_choices", ())
        cursor = int(info.get("cursor", 0))
        if not song_choices:
            self._blit_centered("carousel_empty", center_x, y + 20)
            self._blit_centered("hint_roguelite_map", center_x, self._height - 54)
            return
        for i, (stage_index, modifier_name) in enumerate(song_choices):
            key = f"stage_{stage_index}_sel" if i == cursor else f"stage_{stage_index}"
            y += self._blit_centered(key, center_x, y) + 6
            if modifier_name:
                y += self._blit_centered(f"roguelite_modifier_{modifier_name}", center_x, y) + 20
            else:
                y += 20
        self._blit_centered("hint_roguelite_map", center_x, self._height - 54)

    def _draw_roguelite_reward_overlay(self, center_x: int) -> None:
        """Recompensa Rogue-lite: os 2 Perks sorteados (rotulo estatico
        `roguelite_perk_{perk_id}`), o em FOCO com o mesmo destaque
        "> X <" dourado do resto do menu."""
        info = self._overlay_roguelite_info or {}
        y = int(self._height * 0.12)
        y += self._blit_centered("roguelite_reward_title", center_x, y) + 20
        y += self._draw_roguelite_status(center_x, y) + 30

        perk_choices = info.get("perk_choices", ())
        cursor = int(info.get("cursor", 0))
        for i, perk_id in enumerate(perk_choices):
            key = f"roguelite_perk_{perk_id}_sel" if i == cursor else f"roguelite_perk_{perk_id}"
            y += self._blit_centered(key, center_x, y) + 16
        self._blit_centered("hint_roguelite_reward", center_x, self._height - 54)

    # -- Carrossel Horizontal + Estetica Reativa (YouTube) -----------------

    def cache_carousel_visuals(self, stages, darken_fraction: float = 0.85) -> None:
        """Pre-cacheia, POR `stage_id`, tudo que a Estetica Reativa
        precisa: a miniatura em foco (grande/brilhante) e vizinha
        (pequena/escurecida via `BLEND_RGB_MULT`, mascara pre-aplicada
        UMA vez aqui -- nunca por frame), a cor media
        (`pygame.transform.average_color`, Paleta Dinamica) e o fundo
        desfocado/escurecido (`_make_blurred_background`,
        `darken_fraction` = `HertzConfig.carousel_background_darken_fraction`).
        Chamado UMA vez ao ENTRAR no `FLOW_CAROUSEL`
        (`HertzGameLoop._enter_carousel`), nunca por frame -- fases sem
        `StageDef.thumbnail_path` (todo o repositorio curado hoje) ou ja
        cacheadas custam zero aqui."""
        for stage in stages:
            if stage.thumbnail_path is None or stage.stage_id in self._thumbnail_cache:
                continue
            try:
                raw = pygame.image.load(stage.thumbnail_path).convert()
            except (pygame.error, FileNotFoundError, OSError):
                continue

            average_color = tuple(int(c) for c in pygame.transform.average_color(raw)[:3])
            focused = pygame.transform.smoothscale(raw, _CAROUSEL_THUMBNAIL_FOCUSED_SIZE)
            neighbor = pygame.transform.smoothscale(raw, _CAROUSEL_THUMBNAIL_NEIGHBOR_SIZE)
            darken = pygame.Surface(_CAROUSEL_THUMBNAIL_NEIGHBOR_SIZE)
            darken.fill((_CAROUSEL_THUMBNAIL_NEIGHBOR_DARKEN,) * 3)
            neighbor.blit(darken, (0, 0), special_flags=pygame.BLEND_RGB_MULT)

            self._thumbnail_cache[stage.stage_id] = {
                "focused": focused,
                "neighbor": neighbor,
                "average_color": average_color,
                "background": self._make_blurred_background(raw, darken_fraction),
            }

    def _make_blurred_background(self, source: "pygame.Surface", darken_fraction: float) -> "pygame.Surface":
        """Fundo Imersivo: copia escalada pro tamanho REAL da janela
        (nunca 1080p fixo -- a janela deste jogo e QUADRADA e pode ser
        redimensionada por `fit_config_to_display`), "borrada" reduzindo
        pra 1/`_BLUR_DOWNSCALE_DIVISOR` do tamanho e escalando de volta
        com interpolacao suave (blur barato, sem depender de PIL/scipy),
        escurecida multiplicando por um cinza (`BLEND_RGB_MULT`, mesma
        tecnica de `_draw_low_health_danger`) por `darken_fraction`
        (0.85 = so 15% do brilho original sobrevive)."""
        small_w = max(1, self._width // _BLUR_DOWNSCALE_DIVISOR)
        small_h = max(1, self._height // _BLUR_DOWNSCALE_DIVISOR)
        small = pygame.transform.smoothscale(source, (small_w, small_h))
        blurred = pygame.transform.smoothscale(small, (self._width, self._height)).convert()
        darken_channel = max(0, min(255, int(255 * (1.0 - darken_fraction))))
        darken = pygame.Surface((self._width, self._height))
        darken.fill((darken_channel,) * 3)
        blurred.blit(darken, (0, 0), special_flags=pygame.BLEND_RGB_MULT)
        return blurred

    def thumbnail_average_color(self, stage_id: Optional[str]) -> Tuple[int, int, int]:
        """Paleta Dinamica: cor media CACHEADA da miniatura de
        `stage_id`, ou branco neutro -- `(255,255,255)` multiplicado por
        qualquer cor a deixa intocada, o "sem paleta ativa" -- pra fases
        sem miniatura (a maioria hoje). Lido por
        `HertzGameLoop._compose_stage` pra popular `GameState.
        current_palette`."""
        entry = self._thumbnail_cache.get(stage_id)
        return entry["average_color"] if entry is not None else (255, 255, 255)

    def thumbnail_background(self, stage_id: Optional[str]) -> Optional["pygame.Surface"]:
        """Fundo desfocado/escurecido CACHEADO de `stage_id`, ou `None`
        se a fase nao tiver miniatura (fundo solido padrao)."""
        entry = self._thumbnail_cache.get(stage_id)
        return entry["background"] if entry is not None else None

    def set_background_image(self, surface: Optional["pygame.Surface"]) -> None:
        """Fundo Imersivo: define a imagem ESTATICA (ja pronta, ver
        `_make_blurred_background`) blitada por TRAS da arena em
        `begin_frame` -- `None` volta ao fundo solido padrao."""
        self._background_surface = surface

    def apply_palette_tint(self, rgb: Tuple[int, int, int]) -> None:
        """Paleta Dinamica: (a) guarda `rgb` pra tingir os aneis-guia
        procedurais (`begin_frame`/`_tinted_ring_color`); (b) recolore
        UMA COPIA do atlas de digitos branco (`TEX_DIGIT_BASE`)
        multiplicando por `rgb`, registrada sob `TEX_DIGIT_PALETTE_BASE`
        -- feito UMA vez por CARREGAMENTO de fase (fase de carregamento,
        onde alocar e permitido), nunca por frame. `draw_batch` so
        aplica ALFA a sprites com textura (nunca RGB) -- recolorir a
        textura em si, uma vez, e o unico jeito correto de "tingir" um
        sprite ja pre-renderizado sem mutar a Surface COMPARTILHADA de
        `TEX_DIGIT_BASE` (que fases SEM Paleta Dinamica continuam usando
        intocada)."""
        self._palette_tint = tuple(int(c) for c in rgb)
        for digit in range(10):
            base_surface = self._textures.get(TEX_DIGIT_BASE + digit)
            if base_surface is None:
                continue
            tinted = base_surface.copy()
            tinted.fill((*self._palette_tint, 255), special_flags=pygame.BLEND_RGBA_MULT)
            self.register_texture(TEX_DIGIT_PALETTE_BASE + digit, tinted)

    def clear_palette_tint(self) -> None:
        """Paleta Dinamica: reseta pra nenhum tint ativo -- chamado
        quando a fase NOVA nao tem miniatura, pra nao vazar a Paleta
        Dinamica da fase ANTERIOR nos aneis-guia."""
        self._palette_tint = None

    def _tinted_ring_color(self, base_color: Tuple[int, int, int]) -> Tuple[int, int, int]:
        """Paleta Dinamica: Lerp entre a cor NEUTRA do anel-guia e
        `self._palette_tint` (`_PALETTE_RING_BLEND_FACTOR`) -- sem tint
        ativo (`None`, o normal pra fases sem miniatura), devolve
        `base_color` intocada."""
        if self._palette_tint is None:
            return base_color
        factor = _PALETTE_RING_BLEND_FACTOR
        return tuple(
            int(base_channel * (1.0 - factor) + tint_channel * factor)
            for base_channel, tint_channel in zip(base_color, self._palette_tint)
        )

    # -- Pipeline de Importacao Direta (FLOW_DOWNLOAD_HUB) ------------------

    def set_download_preview(self, title: str, uploader: str, thumbnail_path: Optional[str]) -> None:
        """Previa confirmada: renderiza titulo/canal (conteudo DINAMICO,
        so conhecido quando o video chega -- por isso NAO da pra
        pre-renderizar em `texture_bank.py`, que so conhece strings
        FIXAS de antemao) e carrega a miniatura, UMA vez, quando a
        Previa chega -- nunca por frame. Chamado por
        `HertzGameLoop._poll_download_worker`."""
        if not pygame.font.get_init():
            pygame.font.init()
        title_font = pygame.font.Font(None, _DOWNLOAD_TITLE_FONT_SIZE)
        label_font = pygame.font.Font(None, _DOWNLOAD_LABEL_FONT_SIZE)

        display_title = title if title else "(sem titulo)"
        if len(display_title) > _DOWNLOAD_TITLE_MAX_CHARS:
            display_title = display_title[: _DOWNLOAD_TITLE_MAX_CHARS - 3].rstrip() + "..."
        self._download_preview_title_surface = title_font.render(
            display_title, True, _DOWNLOAD_TEXT_COLOR
        ).convert_alpha()
        self._download_preview_uploader_surface = label_font.render(
            uploader or "(canal desconhecido)", True, _DOWNLOAD_TEXT_COLOR
        ).convert_alpha()

        self._download_preview_thumbnail_surface = None
        if thumbnail_path is not None:
            try:
                raw = pygame.image.load(thumbnail_path).convert()
                self._download_preview_thumbnail_surface = pygame.transform.smoothscale(
                    raw, _DOWNLOAD_PREVIEW_THUMBNAIL_SIZE
                )
            except (pygame.error, FileNotFoundError, OSError):
                pass

    def set_download_pasted_url(self, url: str) -> None:
        """Ctrl+V validado (WAITING -> FETCHING_PREVIEW): confirmacao
        visual do link colado, renderizada UMA vez no instante do paste
        (nunca por frame) -- o jogador ve exatamente qual URL entrou em
        vez de precisar confiar de memoria no que tinha no clipboard,
        continuando visivel por toda a Previa/Download/Sucesso/Erro (ate
        a proxima tentativa ou `clear_download_preview`). Chamado por
        `HertzGameLoop._try_paste_youtube_url`."""
        if not pygame.font.get_init():
            pygame.font.init()
        label_font = pygame.font.Font(None, _DOWNLOAD_LABEL_FONT_SIZE)
        display_url = url
        if len(display_url) > _DOWNLOAD_LINK_MAX_CHARS:
            display_url = display_url[: _DOWNLOAD_LINK_MAX_CHARS - 3].rstrip() + "..."
        self._download_pasted_url_surface = label_font.render(
            f"Link: {display_url}", True, _DOWNLOAD_LINK_COLOR
        ).convert_alpha()

    def set_download_error(self, message: str) -> None:
        """Mensagem de erro (URL invalida, FFmpeg ausente, video
        indisponivel, ...) -- conteudo DINAMICO, renderizada sob demanda
        UMA vez quando o erro chega, nunca por frame."""
        if not pygame.font.get_init():
            pygame.font.init()
        label_font = pygame.font.Font(None, _DOWNLOAD_LABEL_FONT_SIZE)
        display_message = message
        if len(display_message) > _DOWNLOAD_ERROR_MAX_CHARS:
            display_message = display_message[: _DOWNLOAD_ERROR_MAX_CHARS - 3].rstrip() + "..."
        self._download_error_surface = label_font.render(
            display_message, True, _DOWNLOAD_ERROR_COLOR
        ).convert_alpha()

    def set_latency_suggestion(self, delta_ms: Optional[int]) -> None:
        """A partida sugere a latencia: `delta_ms` e' o ajuste proposto
        (positivo = mais latencia), `None` apaga a pergunta. Texto
        DINAMICO, renderizado UMA vez aqui, na transicao pros resultados."""
        if delta_ms is None:
            self._latency_suggestion_surface = None
            return
        if not pygame.font.get_init():
            pygame.font.init()
        font = pygame.font.Font(None, _DOWNLOAD_LABEL_FONT_SIZE)
        text = f"Voce errou sempre {'atrasado' if delta_ms > 0 else 'adiantado'}: L ajusta a latencia em {delta_ms:+d} ms"
        self._latency_suggestion_surface = font.render(text, True, _CAROUSEL_DOT_FOCUSED_COLOR).convert_alpha()

    def clear_download_preview(self) -> None:
        """Reseta a Previa/erro/link renderizados -- chamado ao
        entrar/sair de `FLOW_DOWNLOAD_HUB` ou cancelar, pra nunca mostrar
        dado DESATUALIZADO (o video/erro/link da tentativa ANTERIOR)
        numa nova tentativa."""
        self._download_preview_title_surface = None
        self._download_preview_uploader_surface = None
        self._download_preview_thumbnail_surface = None
        self._download_error_surface = None
        self._download_pasted_url_surface = None

    def _draw_download_hub_overlay(self, center_x: int) -> None:
        """Desenha o sub-estado ATUAL de `FLOW_DOWNLOAD_HUB`
        (`self._overlay_download_stage`) -- os 4 alertas fixos
        ("Aguardando Link...", "Buscando Previa...", "Baixando Audio e
        Gerando Beatmap...", "Sucesso!") vem do Atlas de Fonte JA
        REGISTRADO em `texture_bank.py` (nenhum `font.render` aqui); so'
        o titulo/canal da Previa, a mensagem de erro e o link colado
        (conteudo DINAMICO) usam as Surfaces preparadas por
        `set_download_preview`/`set_download_error`/
        `set_download_pasted_url`. Cada ramo cuida do proprio rodape
        (hint contextual), nunca um fallback generico.

        O link colado (`_download_pasted_url_surface`) fica visivel logo
        abaixo do titulo em QUALQUER sub-estado depois do paste
        (Buscando Previa/Previa Pronta/Baixando/Sucesso/Erro) -- so' nao
        aparece em WAITING (antes de colar nada, a Surface ainda e'
        `None`) -- navegacao mais clara: o jogador sempre ve qual URL
        esta em andamento, inclusive numa falha."""
        y = int(self._height * 0.14)
        y += self._blit_centered("download_hub_title", center_x, y) + 40
        stage = self._overlay_download_stage

        if stage != "waiting" and self._download_pasted_url_surface is not None:
            link = self._download_pasted_url_surface
            self._surface.blit(link, (center_x - link.get_width() // 2, y))
            y += link.get_height() + 20

        if stage == "preview_ready":
            if self._download_preview_thumbnail_surface is not None:
                thumb = self._download_preview_thumbnail_surface
                self._surface.blit(thumb, (center_x - thumb.get_width() // 2, y))
                y += thumb.get_height() + 16
            if self._download_preview_title_surface is not None:
                title = self._download_preview_title_surface
                self._surface.blit(title, (center_x - title.get_width() // 2, y))
                y += title.get_height() + 6
            if self._download_preview_uploader_surface is not None:
                uploader = self._download_preview_uploader_surface
                self._surface.blit(uploader, (center_x - uploader.get_width() // 2, y))
                y += uploader.get_height() + 10
            self._blit_centered("hint_download_hub_confirm", center_x, self._height - 110)
        elif stage == "error":
            self._blit_centered("download_hub_error_title", center_x, y)
            y += 40
            if self._download_error_surface is not None:
                error = self._download_error_surface
                self._surface.blit(error, (center_x - error.get_width() // 2, y))
            self._blit_centered("hint_download_hub_back", center_x, self._height - 110)
        elif stage == "success":
            self._blit_centered("download_hub_success", center_x, y)
            self._blit_centered("hint_download_hub_back", center_x, self._height - 110)
        elif stage == "fetching_preview":
            self._blit_centered("download_hub_fetching_preview", center_x, y)
        elif stage == "downloading":
            self._blit_centered("download_hub_downloading", center_x, y)
        else:  # "waiting" (ou qualquer valor inesperado -- nunca deixa a tela em branco)
            self._blit_centered("download_hub_waiting", center_x, y)
            self._blit_centered("hint_download_hub_waiting", center_x, self._height - 110)

    # -- O Novo Fluxo de Menus (Experiencia Arcade) -----------------------

    def _draw_title_overlay(self, center_x: int) -> None:
        """Tela de Titulo: logo pulsando no `beat_phase` (MESMO
        `_heartbeat_pulse` do Anel de Julgamento/Grid Warp -- um "thump"
        seco no inicio de cada compasso, nunca uma oscilacao simetrica) e
        "PRESSIONE ESPACO" piscando (alfa em seno sobre o relogio de
        parede, mesmo criterio de `_judgment_line_color`)."""
        y = int(self._height * 0.32)
        title = self._overlay_surfaces.get("title")
        if title is not None:
            scale = 1.0 + _HEARTBEAT_RING_ZOOM * self._heartbeat_pulse()
            size = (max(1, int(title.get_width() * scale)), max(1, int(title.get_height() * scale)))
            scaled = pygame.transform.smoothscale(title, size)
            self._surface.blit(scaled, (center_x - size[0] // 2, y - (size[1] - title.get_height()) // 2))
            y += title.get_height() + 14
        y += self._blit_centered("subtitle", center_x, y) + 60

        press_space = self._overlay_surfaces.get("press_space")
        if press_space is not None:
            blink = 0.5 + 0.5 * math.sin(pygame.time.get_ticks() / 260.0)
            press_space.set_alpha(int(90 + blink * 165))
            self._surface.blit(press_space, (center_x - press_space.get_width() // 2, y))
            press_space.set_alpha(255)

    def _draw_hub_overlay(self, center_x: int) -> None:
        """HUB Principal: as categorias visiveis (`hub_categories`),
        a em foco (`hub_cursor`) destacada pela MESMA variante "_sel"
        (setas + dourado) das linhas de fase do antigo menu unico --
        cada categoria nova (ex.: "roguelite") e' so mais uma linha
        igual as outras, sem moldura/decoracao extra."""
        y = int(self._height * 0.22)
        y += self._blit_centered("title", center_x, y) + 70
        for i, category in enumerate(self._overlay_hub_categories):
            key = f"hub_category_{category}_sel" if i == self._overlay_hub_cursor else f"hub_category_{category}"
            y += self._blit_centered(key, center_x, y) + 26
        self._blit_centered("hint_hub", center_x, self._height - 54)

    def _draw_carousel_overlay(self, center_x: int) -> None:
        """Carrossel: SO a entrada em foco toma o centro da tela (nunca a
        lista inteira) -- nome, a frase de lore/imersao da fase
        (`StageDef.description`), BPM/duracao, Rank Maximo e Medalhas
        dessa musica especifica, mais a fileira de pontos "N de M". Uma
        fase de Campanha ainda trancada troca o resumo de progresso por
        um aviso (nao ha rank/medalha relevante numa fase nunca jogada).
        `cycle_view_next`/`cycle_view_prev` (TAB/Q/E) trocam a campanha
        em foco sem sair daqui -- ver `HertzGameLoop._cycle_carousel_view`."""
        category = self._overlay_carousel_category or "free_play"
        y = int(self._height * 0.10)
        y += self._blit_centered(f"carousel_category_{category}", center_x, y) + 30

        filmstrip_height = self._draw_carousel_filmstrip(center_x, y)
        if filmstrip_height > 0:
            y += filmstrip_height + 16

        stage_index = self._overlay_carousel_stage_index
        if stage_index is None:
            self._blit_centered("carousel_empty", center_x, y + 20)
            self._blit_centered("hint_carousel_switch_view", center_x, self._height - 78)
            self._blit_centered("hint_carousel", center_x, self._height - 54)
            return

        y += self._blit_centered(f"stage_{stage_index}_sel", center_x, y) + 34
        y += self._blit_centered(f"stage_{stage_index}_description", center_x, y) + 16
        if self._overlay_carousel_locked:
            self._blit_centered("carousel_locked_badge", center_x, y)
            y += 40
        else:
            progress = self._overlay_carousel_progress or {}
            best_rank = progress.get("best_rank") or "-"
            medal_count = len(progress.get("modifiers", ()))
            y += self._blit_centered(f"rank_{best_rank}", center_x, y) + 8
            if medal_count > 0:
                y += self._draw_medal_glyphs_centered(medal_count, center_x, y) + 10
            y += self._blit_label_and_number_centered("label_bpm", int(round(self._overlay_carousel_bpm)), center_x, y) + 6
            y += self._blit_duration_centered("label_duration", self._overlay_carousel_duration_seconds, center_x, y) + 20

        self._draw_dot_row(self._overlay_carousel_count, self._overlay_carousel_position, center_x, y)
        self._blit_centered("hint_carousel_switch_view", center_x, self._height - 78)
        self._blit_centered("hint_carousel", center_x, self._height - 54)

    def _draw_carousel_filmstrip(self, center_x: int, y: int) -> int:
        """Carrossel Horizontal: a miniatura em FOCO (offset 0, grande/
        brilhante) no centro, vizinhas (pequenas/escuras) espalhadas
        pros lados por `_CAROUSEL_THUMBNAIL_SPACING_PX` -- so blita
        Surfaces JA CACHEADAS (`cache_carousel_visuals`); um slot sem
        miniatura cacheada (fase sem `StageDef.thumbnail_path`, vizinho
        vazio ou catalogo pequeno demais pra preencher a janela) nao
        desenha nada, o layout de texto abaixo continua identico.
        Retorna a altura consumida (0 se nada foi desenhado)."""
        neighbor_ids = self._overlay_carousel_neighbor_stage_ids
        if not neighbor_ids:
            return 0
        center_offset = len(neighbor_ids) // 2
        tallest = 0
        for slot, stage_id in enumerate(neighbor_ids):
            if stage_id is None:
                continue
            entry = self._thumbnail_cache.get(stage_id)
            if entry is None:
                continue
            offset = slot - center_offset
            surface = entry["focused"] if offset == 0 else entry["neighbor"]
            x = center_x + offset * _CAROUSEL_THUMBNAIL_SPACING_PX
            self._surface.blit(surface, (x - surface.get_width() // 2, y))
            tallest = max(tallest, surface.get_height())
        return tallest

    def _draw_preflight_overlay(self, center_x: int) -> None:
        """Pre-Voo: o Multiplicador de Pontuacao ao vivo no topo (MESMA
        formula `compute_score_multiplier` da composicao real, nunca uma
        conta paralela) seguido do painel de opcoes completo (musicas do
        jogador) ou dos modifiers FIXOS em modo leitura (fases curadas da
        Campanha -- a dificuldade curada e o ponto da Campanha, entao so
        o botao START e interativo aqui)."""
        y = int(self._height * 0.14)
        step = int(round((self._overlay_score_multiplier - _SCORE_MULTIPLIER_MIN) / _SCORE_MULTIPLIER_STEP))
        step = max(0, min(_SCORE_MULTIPLIER_STEPS, step))
        y += self._blit_centered(f"score_multiplier_{step}", center_x, y) + 40

        panel = self._overlay_modifier_panel
        if panel is not None:
            for i, row_name in enumerate(panel["rows"]):
                is_cursor = panel["focused"] and i == panel["cursor"]
                if row_name == _GAME_MODE_ROW:
                    label_key = f"modifier_row_game_mode_{panel['game_mode']}"
                    y += self._draw_modifier_row(label_key, None, is_cursor, center_x, y) + 6
                elif row_name == _HEAVY_MECHANIC_ROW:
                    label_key = f"modifier_row_heavy_mechanic_{panel['heavy_mechanic']}"
                    y += self._draw_modifier_row(label_key, None, is_cursor, center_x, y) + 6
                elif row_name == _START_ROW:
                    y += self._draw_modifier_row("modifier_row_start", None, is_cursor, center_x, y) + 6
                else:
                    checked = row_name in panel["modifiers"]
                    y += self._draw_modifier_row(f"modifier_row_{row_name}", checked, is_cursor, center_x, y) + 6
            practice_key = "practice_on" if self._overlay_practice_enabled else "practice_off"
            y += self._blit_centered(practice_key, center_x, y + 6) + 10
            self._blit_centered("hint_preflight_options", center_x, self._height - 54)
        else:
            stage_index = self._overlay_preflight_stage_index
            if stage_index is not None:
                y += self._blit_centered(f"stage_{stage_index}_hint", center_x, y + 10) + 10
                b_side = self._overlay_b_side_info
                if b_side is not None:
                    if b_side["chosen"]:
                        y += self._blit_centered(f"stage_{stage_index}_b_side_name", center_x, y + 6) + 10
                    else:
                        y += self._blit_centered(f"stage_{stage_index}_b_side_hint", center_x, y + 6) + 10
            self._blit_centered("hint_preflight_curated", center_x, self._height - 54)

    def _draw_vault_overlay(self, center_x: int) -> None:
        """Arquivos (Vault): agregados globais de `player_progress.json`
        (fases vencidas de quantas existem, medalhas totais, quantas
        vezes cada Rank ja foi o MELHOR alcancado nalguma fase) mais as
        Estatisticas Globais VITALICIAS de `player_lifetime_stats.json`
        (PERFECTs/tiros/tempo jogado, nunca zeradas por fase). Todo
        numero vem do atlas de digitos do HUD (`_blit_number`), nunca de
        uma textura nova por valor possivel."""
        stats = self._overlay_vault_stats or {}
        y = int(self._height * 0.10)
        y += self._blit_centered("vault_title", center_x, y) + 40
        y += self._blit_centered("label_cleared", center_x, y) + 6
        y += self._blit_fraction_centered(
            stats.get("stages_cleared", 0), stats.get("total_stages", 0), center_x, y
        ) + 20
        y += self._blit_label_and_number_centered("label_medals", stats.get("total_medals", 0), center_x, y) + 26

        for rank, count in stats.get("rank_counts", {}).items():
            y += self._blit_label_and_number_centered(f"rank_{rank}", count, center_x, y) + 8
        y += 18
        y += self._blit_label_and_number_centered(
            "label_lifetime_perfect", stats.get("lifetime_perfect_count", 0), center_x, y
        ) + 8
        y += self._blit_label_and_number_centered(
            "label_lifetime_shots", stats.get("lifetime_shots_fired", 0), center_x, y
        ) + 8
        y += self._blit_duration_centered(
            "label_lifetime_playtime", stats.get("lifetime_playtime_seconds", 0.0), center_x, y
        ) + 20

        # Meta-Jogo -- Paletas Cosmeticas: nome da paleta ATUAL + quantas
        # ja foram desbloqueadas (Rank ja alcancado nalguma fase/musica) --
        # A/D cicla so entre as desbloqueadas, ver `HertzGameLoop._cycle_palette`.
        palette_id = stats.get("palette_id", "classic")
        y += self._blit_centered("label_palette", center_x, y) + 6
        self._blit_centered(f"palette_name_{palette_id}", center_x, y)
        self._blit_centered("hint_vault", center_x, self._height - 54)

    def _draw_calibration_overlay(self, center_x: int) -> None:
        """Calibracao: instrucao fixa + contador `toques dados/alvo` +
        feedback de cedo/tarde/no tempo do ULTIMO toque (3 texturas
        discretas -- nunca o valor continuo do desvio em segundos, que
        exigiria `font.render` no loop)."""
        y = int(self._height * 0.20)
        y += self._blit_centered("calibration_hint", center_x, y) + 40

        taps_given, taps_target, last_offset = self._overlay_calibration_progress or (0, 0, None)
        y += self._blit_centered("label_taps", center_x, y) + 6
        y += self._blit_fraction_centered(taps_given, taps_target, center_x, y) + 30

        if last_offset is not None:
            if last_offset < -_CALIBRATION_ONTIME_THRESHOLD_SECONDS:
                feedback_key = "calibration_early"
            elif last_offset > _CALIBRATION_ONTIME_THRESHOLD_SECONDS:
                feedback_key = "calibration_late"
            else:
                feedback_key = "calibration_ontime"
            self._blit_centered(feedback_key, center_x, y)
        self._blit_centered("hint_calibration", center_x, self._height - 54)

    def draw_batch(
        self,
        positions_xy: np.ndarray,
        rotations_rad: np.ndarray,
        scales_xy: np.ndarray,
        texture_ids: np.ndarray,
        tint_rgba: np.ndarray,
        layer_z: np.ndarray,
        count: int,
    ) -> None:
        if self._freeze_active:
            return  # Juice de Parry: nao desenha nada -- begin_frame ja preservou a Surface anterior
        if count == 0:
            return
        draw_order = np.argsort(layer_z[:count], kind="stable")
        cam_dx, cam_dy = self._cam_dx, self._cam_dy
        # limites de culling resolvidos UMA vez, fora do laco (zero custo por sprite)
        cull_min_x = -_DRAW_CULL_MARGIN_PX
        cull_min_y = -_DRAW_CULL_MARGIN_PX
        cull_max_x = self._surface.get_width() + _DRAW_CULL_MARGIN_PX
        cull_max_y = self._surface.get_height() + _DRAW_CULL_MARGIN_PX
        for i in draw_order:
            i = int(i)
            alpha = int(tint_rgba[i, 3])
            if alpha == 0:
                continue
            x = float(positions_xy[i, 0]) + cam_dx
            y = float(positions_xy[i, 1]) + cam_dy
            if not (cull_min_x <= x <= cull_max_x and cull_min_y <= y <= cull_max_y):
                continue  # ver `_DRAW_CULL_MARGIN_PX`: fora da tela, ou coordenada absurda/NaN
            texture = self._textures.get(int(texture_ids[i]))
            if texture is not None:
                # NUNCA set_alpha(None): em pygame isso DESLIGA o alpha
                # por pixel e o texto blitaria como um bloco solido da
                # cor da fonte. 255 = opaco preservando o canal alpha.
                texture.set_alpha(alpha)
                self._surface.blit(
                    texture,
                    (int(x - texture.get_width() / 2), int(y - texture.get_height() / 2)),
                )
            else:
                scale_x = max(float(scales_xy[i, 0]), 0.01)
                scale_y = max(float(scales_xy[i, 1]), 0.01)
                color = (int(tint_rgba[i, 0]), int(tint_rgba[i, 1]), int(tint_rgba[i, 2]))
                shape_id = int(texture_ids[i])
                if shape_id == TEX_CONVERGENCE_RING:  # contorno
                    pygame.draw.circle(
                        self._surface, color, (int(x), int(y)), max(2, int(8.0 * scale_x)), 2
                    )
                elif shape_id in (TEX_THREAT_POLARITY_BLUE, TEX_PLAYER_CORE_BLUE):
                    # Polaridade -- acessibilidade a daltonismo: TRIANGULO
                    # interno alem da cor (Azul), fixo independente do tint.
                    radius = max(2, int(8.0 * scale_x))
                    pygame.draw.circle(self._surface, color, (int(x), int(y)), radius)
                    self._draw_inner_triangle(x, y, radius)
                elif shape_id in (TEX_THREAT_POLARITY_PINK, TEX_PLAYER_CORE_PINK):
                    # mesma logica, QUADRADO interno (Rosa).
                    radius = max(2, int(8.0 * scale_x))
                    pygame.draw.circle(self._surface, color, (int(x), int(y)), radius)
                    self._draw_inner_square(x, y, radius)
                elif shape_id == TEX_THREAT_FOCUS_HEXAGON:
                    # Raio de Foco: hexagono regular -- 6 pontos por
                    # trigonometria simples (lista transiente, zero
                    # Surface nova). "Pulsar" e' so' a ESCALA variando
                    # frame a frame (`JudgmentSystem` escreve direto no
                    # transform), este metodo so' desenha o raio atual.
                    radius = max(2, int(8.0 * scale_x))
                    points = [
                        (x + radius * math.cos(k * (math.pi / 3.0)), y + radius * math.sin(k * (math.pi / 3.0)))
                        for k in range(6)
                    ]
                    pygame.draw.polygon(self._surface, color, points)
                elif shape_id == TEX_THREAT_SLASH:
                    # A Lamina: barra ROTACIONADA (4 cantos calculados a
                    # partir de `rotations_rad[i]` -- PRIMEIRO uso real
                    # deste parametro neste metodo) tangente ao anel,
                    # nunca `pygame.draw.rect` (que so desenha eixo-alinhado).
                    angle = float(rotations_rad[i])
                    half_len = 16.0 * scale_x
                    half_wid = max(2.0, 4.0 * scale_y)
                    cos_a, sin_a = math.cos(angle), math.sin(angle)
                    dx, dy = cos_a * half_len, sin_a * half_len
                    px, py = -sin_a * half_wid, cos_a * half_wid
                    points = [
                        (x + dx + px, y + dy + py),
                        (x + dx - px, y + dy - py),
                        (x - dx - px, y - dy - py),
                        (x - dx + px, y - dy + py),
                    ]
                    pygame.draw.polygon(self._surface, color, points)
                elif abs(scale_x - scale_y) > 0.01:
                    # escala anisotropica = barra (Notas Longas/Scratch, Arcade 4K)
                    width = max(1, int(16.0 * scale_x))
                    height = max(1, int(16.0 * scale_y))
                    rect = pygame.Rect(int(x - width / 2), int(y - height / 2), width, height)
                    pygame.draw.rect(self._surface, color, rect)
                else:
                    pygame.draw.circle(self._surface, color, (int(x), int(y)), max(1, int(8.0 * scale_x)))

    def _draw_inner_triangle(self, x: float, y: float, radius: int) -> None:
        """Simbolo interno FIXO da Polaridade Azul (acessibilidade a
        daltonismo -- nunca depende so da cor). Tamanho proporcional ao
        raio do circulo externo."""
        side = max(2, int(radius * 0.62))
        points = [
            (x, y - side),
            (x - side * 0.87, y + side * 0.5),
            (x + side * 0.87, y + side * 0.5),
        ]
        pygame.draw.polygon(self._surface, _INNER_MARK_COLOR, points)

    def _draw_inner_square(self, x: float, y: float, radius: int) -> None:
        """Simbolo interno FIXO da Polaridade Rosa."""
        side = max(2, int(radius * 0.9))
        rect = pygame.Rect(0, 0, side, side)
        rect.center = (int(x), int(y))
        pygame.draw.rect(self._surface, _INNER_MARK_COLOR, rect)
