"""A partida sugere a latencia: no fim da fase, se o jogador errou SEMPRE
para o mesmo lado, propor o ajuste com uma tecla.

A Calibracao (tela dedicada) pede batidas num metronomo; a partida ja tem
dezenas de acertos com o delta assinado no RingBuffer do Hit-Error Meter.
Se a mediana desses deltas esta longe de zero e eles estao juntos (pouca
dispersao), o erro e' do relogio, nao da mao -- e a correcao e' somar a
mediana a latencia (a MESMA conta da Calibracao: positivo = tarde = mais
latencia).

Nunca ajusta sozinho: musica nova faz qualquer um adiantar, entao e' so'
uma proposta, confirmada pelo jogador na tela de resultados. Puro, sem
estado; chamado UMA vez na transicao para os resultados.

Os limiares sao chutes iniciais, a calibrar jogando.
"""
from __future__ import annotations

from typing import Optional

import numpy as np

MIN_HITS = 30
"""Menos acertos que isso e' amostra pequena demais para mexer no relogio."""

MIN_MEDIAN_SECONDS = 0.012
"""Mediana menor que isso (12 ms) nao vale o incomodo da pergunta."""

MAX_SPREAD_SECONDS = 0.030
"""Dispersao (desvio absoluto mediano em torno da mediana) acima disso:
o jogador esta espalhado, nao deslocado -- ajustar o relogio nao ajuda."""

MAX_STEP_SECONDS = 0.080
"""Uma sugestao nunca move a latencia mais que 80 ms de uma vez."""


def suggest_latency(
    hit_deltas: np.ndarray,
    filled_count: int,
    current_latency: float,
    max_latency: float,
) -> Optional[float]:
    """A latencia NOVA proposta (segundos, arredondada ao ms), ou `None`
    quando nao ha o que propor. `hit_deltas[:filled_count]` sao os deltas
    assinados dos acertos (negativo = cedo, positivo = tarde)."""
    if filled_count < MIN_HITS:
        return None
    deltas = np.asarray(hit_deltas[:filled_count], dtype=np.float64)
    median = float(np.median(deltas))
    if abs(median) < MIN_MEDIAN_SECONDS:
        return None
    spread = float(np.median(np.abs(deltas - median)))
    if spread > MAX_SPREAD_SECONDS:
        return None
    step = max(-MAX_STEP_SECONDS, min(MAX_STEP_SECONDS, median))
    proposed = round(min(max(current_latency + step, 0.0), max_latency), 3)
    if abs(proposed - current_latency) < 0.001:
        return None  # ja esta no limite (0 ou o maximo): nada a propor
    return proposed
