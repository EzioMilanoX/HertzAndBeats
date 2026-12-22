"""
Ouvir o chart: mistura um clique curto em cada nota sobre a musica e grava
um `.wav`. Acha a nota que "nao soa" sem precisar jogar -- o ouvido pega
na hora um clique antes do bumbo ou no meio de um silencio.

Uso (a partir da raiz do repositorio):
    python tools/ouvir_chart.py --fase original_2_contratempo
    python tools/ouvir_chart.py --fase original_3_hiperpulso --saida /tmp/hiper_cliques.wav
    python tools/ouvir_chart.py --fase original_1_mare_lenta --secao ponte --volume-musica 0.4
    python tools/ouvir_chart.py --beatmap data/beatmaps/user/x.beatmap.json --audio musicas/x.wav

Clique agudo = nota comum; clique grave e mais longo = nota pesada
(`rhythm_threat_heavy`). Sem `--saida`, grava em
`data/tracks/ouvir_<stage_id>.wav` (gitignored, como as outras faixas). `--secao` corta o arquivo so' naquele trecho (nomes em
`synth.sections` do `stages.json`), com 1 s de folga antes.

A faixa vem do mesmo gerador do jogo (`synthesize_from_spec`), entao os
cliques caem exatamente onde o jogo julga a nota -- sem a latencia de
saida da maquina, que e' justamente o que se quer ouvir.
"""
from __future__ import annotations

import argparse
import json
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hertzbeats.audio.demo_track_synth import (  # noqa: E402
    DEMO_TRACK_SAMPLE_RATE,
    section_time_windows,
    synthesize_from_spec,
    write_wav,
)
from hertzbeats.stages import load_stages  # noqa: E402

STAGES_PATH = "data/stages/stages.json"
DEFAULT_OUTPUT_DIR = Path("data") / "tracks"

CLICK_SECONDS = 0.018
HEAVY_CLICK_SECONDS = 0.035
CLICK_HZ = 2200.0
HEAVY_CLICK_HZ = 900.0


def click(sample_rate: int, heavy: bool = False) -> np.ndarray:
    """Um clique curto (seno com decaimento rapido), pico 1.0."""
    seconds = HEAVY_CLICK_SECONDS if heavy else CLICK_SECONDS
    hz = HEAVY_CLICK_HZ if heavy else CLICK_HZ
    t = np.arange(int(seconds * sample_rate)) / sample_rate
    return np.sin(2.0 * np.pi * hz * t) * np.exp(-t * (5.0 / seconds))


def mix_clicks(
    music: np.ndarray,
    notes,
    sample_rate: int = DEMO_TRACK_SAMPLE_RATE,
    music_volume: float = 0.6,
    click_volume: float = 0.8,
) -> np.ndarray:
    """`music` (mono, float em [-1, 1]) com um clique em cada `(tempo, pesada)`
    de `notes`. Nota alem do fim da musica estende o arquivo (pra ela ser
    ouvida e nao sumir calada). Devolve float em [-1, 1]."""
    notes = list(notes)
    last = max((int(t * sample_rate) for t, _ in notes), default=0)
    length = max(music.shape[0], last + int(HEAVY_CLICK_SECONDS * sample_rate) + 1)
    out = np.zeros(length, dtype=np.float64)
    out[: music.shape[0]] = music * music_volume
    light, heavy = click(sample_rate), click(sample_rate, heavy=True)
    for seconds, is_heavy in notes:
        start = int(round(seconds * sample_rate))
        if start < 0:
            continue
        shape = heavy if is_heavy else light
        out[start : start + shape.shape[0]] += shape * click_volume
    peak = float(np.max(np.abs(out))) if out.size else 0.0
    return out / peak if peak > 1.0 else out


def beatmap_notes(beatmap_path) -> list:
    """`(tempo, pesada)` de cada ameaca do beatmap, em ordem."""
    document = json.loads(Path(beatmap_path).read_text(encoding="utf-8"))
    return sorted(
        (float(t["timestamp_seconds"]), t.get("threat_type") == "rhythm_threat_heavy")
        for t in document["threats"]
    )


def read_wav_mono(path) -> tuple:
    """WAV PCM 16-bit (mono ou estereo) -> `(float mono, sample_rate)`."""
    with wave.open(str(path), "rb") as wav_file:
        if wav_file.getsampwidth() != 2:
            raise SystemExit(f"{path}: so' WAV 16-bit (converta antes)")
        channels = wav_file.getnchannels()
        rate = wav_file.getframerate()
        pcm = np.frombuffer(wav_file.readframes(wav_file.getnframes()), dtype=np.int16)
    samples = pcm.astype(np.float64) / np.iinfo(np.int16).max
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return samples, rate


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fase", help="stage_id da fase (faixa sintetizada + beatmap dela).")
    parser.add_argument("--beatmap", type=Path, help="Beatmap avulso (com --audio).")
    parser.add_argument("--audio", type=Path, help="WAV da musica (com --beatmap).")
    parser.add_argument("--saida", type=Path, help=f"Destino do .wav (default: {DEFAULT_OUTPUT_DIR}/ouvir_<nome>.wav).")
    parser.add_argument("--secao", help="So' esta secao (com --fase).")
    parser.add_argument("--volume-musica", type=float, default=0.6)
    parser.add_argument("--volume-clique", type=float, default=0.8)
    parser.add_argument("--stages", default=STAGES_PATH)
    args = parser.parse_args(argv)

    window = None
    if args.fase:
        stage = next((s for s in load_stages(args.stages) if s.stage_id == args.fase), None)
        if stage is None or not stage.synth:
            print(f"fase {args.fase!r} nao existe ou nao tem faixa sintetizada")
            return 2
        music, rate = synthesize_from_spec(stage.synth), DEMO_TRACK_SAMPLE_RATE
        notes = beatmap_notes(stage.beatmap_path)
        name = stage.stage_id
        if args.secao:
            windows = {w[0]: (w[1], w[2]) for w in section_time_windows(stage.synth)}
            if args.secao not in windows:
                print(f"secao {args.secao!r} nao existe (ha: {', '.join(windows) or 'nenhuma'})")
                return 2
            window = windows[args.secao]
            name = f"{name}_{args.secao}"
    elif args.beatmap and args.audio:
        music, rate = read_wav_mono(args.audio)
        notes = beatmap_notes(args.beatmap)
        name = args.beatmap.name.split(".")[0]
    else:
        parser.error("use --fase, ou --beatmap com --audio")

    mixed = mix_clicks(music, notes, rate, args.volume_musica, args.volume_clique)
    if window is not None:
        start = max(0, int((window[0] - 1.0) * rate))
        mixed = mixed[start : int(window[1] * rate)]
        notes = [n for n in notes if window[0] <= n[0] < window[1]]
    output = args.saida or DEFAULT_OUTPUT_DIR / f"ouvir_{name}.wav"
    write_wav(mixed, output, sample_rate=rate)
    print(f"{len(notes)} notas -> {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
