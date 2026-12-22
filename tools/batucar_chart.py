"""
Gravar o chart batucando: toca a musica da fase e grava os seus toques
(ESPACO), encaixa cada um na grade e acrescenta as linhas ao `.hbm`,
COMENTADAS. O ouvido entra antes do texto: voce batuca o que a musica
pede, depois descomenta (e escolhe a pista) so' o que quer manter.

Uso (a partir da raiz do repositorio):
    python tools/batucar_chart.py --fase original_2_contratempo
    python tools/batucar_chart.py --fase original_3_hiperpulso --a-partir 17 --grade 2
    python tools/batucar_chart.py --fase original_1_mare_lenta --saida /tmp/batucada.hbm

Teclas: ESPACO grava um toque; ESC (ou o fim da musica) termina e grava.
`--a-partir N` comeca a musica no compasso N. A latencia calibrada no
jogo (`data/config/user_settings.json`) e' descontada de cada toque --
quem ouve o som atrasado bate atrasado. `--grade 4` (padrao) encaixa em
semicolcheias; `--grade 2` em colcheias; `--grade 3` em tercinas.

Cada linha sai como `# 5:2.5   basic  0   # batucado: +12 ms da grade`,
num bloco com data no fim do `.hbm` (ou de `--saida`). Nada e' compilado:
depois de escolher as linhas, `python tools/compile_beatmap.py` como sempre.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path
from typing import List, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hertzbeats.offline.beatmap_dsl import BEATS_PER_BAR  # noqa: E402

STAGES_PATH = "data/stages/stages.json"


def snap_taps(
    taps: Sequence[float], bpm: float, offset: float = 0.0, latency: float = 0.0, grid: int = 4,
) -> List[Tuple[int, float, float]]:
    """Cada toque (segundos no relogio da musica) vira `(compasso, batida,
    desvio_seg)` na grade de `1/grid` de batida, ja sem a `latency`. Dois
    toques na mesma celula viram um (o primeiro); toque antes do 1:1 cai
    fora. Em ordem de tempo."""
    beat_seconds = 60.0 / float(bpm)
    result: List[Tuple[int, float, float]] = []
    seen = set()
    for tap in sorted(taps):
        musical = tap - latency - offset
        cell = round(musical / beat_seconds * grid)
        if cell < 0 or cell in seen:
            continue
        seen.add(cell)
        beats = cell / grid
        bar = int(beats // BEATS_PER_BAR) + 1
        beat = beats - (bar - 1) * BEATS_PER_BAR + 1
        result.append((bar, round(beat, 4), musical - beats * beat_seconds))
    return result


def _beat_text(beat: float) -> str:
    text = f"{beat:.4f}".rstrip("0").rstrip(".")
    return text


def format_lines(snapped: Sequence[Tuple[int, float, float]], lane: int = 0) -> List[str]:
    """As linhas COMENTADAS da DSL, uma por toque encaixado."""
    lines = []
    for bar, beat, deviation in snapped:
        position = f"{bar}:{_beat_text(beat)}"
        lines.append(f"# {position:<8} basic  {lane}   # batucado: {deviation * 1000:+.0f} ms da grade")
    return lines


def block_text(snapped, lane: int = 0, label: str = "") -> str:
    """Bloco pronto para acrescentar ao `.hbm`."""
    header = f"\n# -- batucado em {date.today().isoformat()}{(' ' + label) if label else ''}: "
    header += f"{len(snapped)} toques (descomente o que ficar e escolha a pista)\n"
    return header + "".join(line + "\n" for line in format_lines(snapped, lane))


def record_taps(track_path: str, start_seconds: float) -> List[float]:
    """Toca `track_path` a partir de `start_seconds` e devolve os toques
    (segundos no relogio da musica). Janela pygame pequena para pegar o
    teclado; so' roda com alguem batucando."""
    import pygame

    pygame.init()
    pygame.mixer.init()
    screen = pygame.display.set_mode((480, 120))
    pygame.display.set_caption("Batucar: ESPACO grava, ESC termina")
    font = pygame.font.Font(None, 28)
    pygame.mixer.music.load(track_path)
    pygame.mixer.music.play(start=start_seconds)
    taps: List[float] = []
    clock = pygame.time.Clock()
    running = True
    while running and pygame.mixer.music.get_busy():
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                running = False
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_SPACE:
                taps.append(start_seconds + pygame.mixer.music.get_pos() / 1000.0)
        screen.fill((8, 6, 20))
        screen.blit(font.render(f"{len(taps)} toques  (ESC termina)", True, (230, 230, 240)), (16, 44))
        pygame.display.flip()
        clock.tick(240)
    pygame.mixer.music.stop()
    pygame.quit()
    return taps


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fase", required=True, help="stage_id da fase (musica sintetizada).")
    parser.add_argument("--a-partir", type=int, default=1, help="Compasso onde a musica comeca (1 = do inicio).")
    parser.add_argument("--grade", type=int, default=4, help="Subdivisoes por batida (4, 3 ou 2).")
    parser.add_argument("--pista", type=int, default=0, help="Pista das linhas geradas (troque a mao depois).")
    parser.add_argument("--saida", type=Path, help="Arquivo onde acrescentar (default: o authored_source da fase).")
    parser.add_argument("--stages", default=STAGES_PATH)
    args = parser.parse_args(argv)

    from hertzbeats.audio.demo_track_synth import ensure_track
    from hertzbeats.stages import load_stages
    from hertzbeats.user_settings import load_user_latency

    stage = next((s for s in load_stages(args.stages) if s.stage_id == args.fase), None)
    if stage is None or not stage.synth:
        print(f"fase {args.fase!r} nao existe ou nao tem faixa sintetizada")
        return 2
    target = args.saida or (Path(stage.beatmap_params["authored_source"])
                            if "authored_source" in stage.beatmap_params else None)
    if target is None:
        print("fase sem chart autoral (authored_source): use --saida")
        return 2
    bpm = float(stage.synth["bpm"])
    start = (max(1, args.a_partir) - 1) * BEATS_PER_BAR * 60.0 / bpm
    latency = load_user_latency() or 0.0
    taps = record_taps(ensure_track(stage.track_path, stage.synth), start)
    snapped = snap_taps(taps, bpm, latency=latency, grid=max(1, args.grade))
    with open(target, "a", encoding="utf-8") as handle:
        handle.write(block_text(snapped, args.pista, f"(latencia {latency * 1000:.0f} ms)"))
    print(f"{len(taps)} toques, {len(snapped)} na grade -> {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
