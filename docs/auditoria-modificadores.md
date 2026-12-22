# Auditoria dos modificadores e modos

Levantamento de 2026-12-16 para a ideia "Auditar os modificadores e modos" do plano (`docs/brainstorm/`). Lido do código e do `data/stages/stages.json`. A coluna **Jogado?** e a coluna **Decisão** são suas: preencha jogando.

Regra da ideia: **esconder, não apagar.** Código e testes continuam. Os modificadores já são dados (`active_modifiers` de cada fase no `stages.json`), então mudar o caminho de quem começa é mexer nesse arquivo, sem arquivo novo.

## Modificadores (19 em `active_modifiers` + 4 chaves de `overrides`)

Onde se liga um modificador:
- **campanha**: `active_modifiers` de uma fase curada (ou `b_side_active_modifiers` do Lado B);
- **Pré-Voo**: caixinha no menu das músicas do jogador (`DEFENDER_MODIFIER_ROWS`, `LANES_MODIFIER_ROWS`, ou a linha de múltipla escolha `HEAVY_MECHANIC_ROW`);
- **Rogue-lite**: sorteado no mapa (`rogue_lite._MIND_GAMES_MODIFIER_POOL`).

Testes = quantos arquivos `tests/test_*.py` citam o nome.

| Modificador | O que faz | Campanha | Pré-Voo | Rogue-lite | Testes | Jogado? | Sugestão (Gemini + Claude) | Decisão |
|---|---|---|---|---|---|---|---|---|
| `telegraph_rings` | anéis de convergência (aviso de chegada) | Despertar, Ikaruga, Clausura, Pesadelo, Contratempo, Hiperpulso; Lado B Ruptura | sim | — | 19 | | caminho | |
| `polarity` | cor da nota tem de casar com o tiro | Ikaruga, Clausura, Pesadelo | múltipla escolha | — | 12 | | caminho | |
| `holds` | notas longas (segurar) | Notas Longas, Arcade: Notas Longas | múltipla escolha | — | 6 | | caminho | |
| `orbital_shields` | escudos que giram em volta da nota (exige polaridade) | Clausura, Pesadelo | sim | — | 4 | | caminho | |
| `twin_threats` | notas gêmeas de cores opostas (exige polaridade) | Pesadelo | sim | — | 4 | | caminho | |
| `boomerang` | a nota passa e volta; atira na volta | só Lado B Ruptura | sim | — | 4 | | caminho (hoje só no Lado B) | |
| `focus_beam` | raio de foco: segurar a mira, sem clicar | — | sim | — | 1 | | uma fase com foco **ou** corte | |
| `radial_slash` | a lâmina: passar o mouse rápido, sem clicar | — | sim | — | 1 | | uma fase com foco **ou** corte | |
| `overload` | Overload do núcleo (exige polaridade) | Pesadelo | sim | — | 3 | | extras | |
| `orbital_eclipses` | eclipses orbitais tapando a arena | Pesadelo | sim | — | 3 | | extras | |
| `vision_tunnel` | colapso de visão (campo de luz encolhe) | Pesadelo | não (precisa de evento de fase curada) | — | 3 | | extras | |
| `corrupcao` | estática visual na tela | só Lado B Ruptura | sim (Defensor e Arcade) | — | 2 | | extras | |
| `roleta_russa` | 1 de vida, qualquer erro é Game Over | — | sim (Defensor e Arcade) | — | 1 | | extras (o "Menu que cresce" pede que apareça só depois de vencer o Defensor) | |
| `phalanx` | Modo Falange: escudo automático em vez de tiro (C alterna) | — | sim | — | 1 | | extras | |
| `bombs` | notas tóxicas (não atirar) | — | não (o mapeador não gera bomba) | — | 1 | | extras; hoje **inalcançável** (nenhuma fase liga) | |
| `heal` | notas de cura | — | não (idem) | — | 2 | | extras; hoje **inalcançável** | |
| `wormholes` | buracos de minhoca (teleporta a nota) | — | não | sim | 2 | | extras (só Rogue-lite) | |
| `mirages` | ameaças fantasmas | — | não | sim | 2 | | extras (só Rogue-lite) | |
| `rubber_band` | efeito elástico | — | não | sim | 2 | | extras (só Rogue-lite) | |
| `karaoke_sync` (override) | letra/karaokê sincronizado | Arcade 4K, Banco de Provas, Contratempo | — | — | 1 | | — | |
| `stutter_scroll_enabled` (override) | rolagem gaguejando (Arcade) | — | — | — | 1 | | extras; hoje **inalcançável** | |
| `hidden_notes_enabled` (override) | notas somem antes de chegar (Arcade) | — | — | — | 1 | | extras; hoje **inalcançável** | |
| `misfire_breaks_combo` (override) | errar o tiro quebra o combo | desligado no tutorial e no Banco de Provas | — | — | 0 (pelo nome) | | — | |

Achados:
- **5 inalcançáveis pelo jogador**: `bombs`, `heal`, `stutter_scroll_enabled`, `hidden_notes_enabled` (nenhuma fase liga e não estão no Pré-Voo) e `vision_tunnel` fora do Pesadelo. Têm código e teste, mas ninguém de fora vê.
- **`boomerang` e `corrupcao`** só existem na campanha pelo Lado B do Despertar.
- **`focus_beam`, `radial_slash`, `phalanx` e `roleta_russa`** não estão em fase nenhuma: só no Pré-Voo das músicas do jogador.
- O Pesadelo empilha 7 modificadores de uma vez (anéis, polaridade, escudos, gêmeas, eclipses, overload, colapso de visão).

## Modos

| Modo | Onde entra | Testes (arquivos) | Jogado? | Sugestão | Decisão |
|---|---|---|---|---|---|
| Defensor (radial) | campanha `defender_core` (tutorial + 6 fases) | a maior parte da suíte | | caminho | |
| Arcade 4K (colunas) | campanha `arcade_matrix` (2 fases); Pré-Voo | `test_lane_*`, `test_scratch_*` | | caminho | |
| Ironman | HUB (agora só depois de vencer o Defensor) | `test_ironman.py` | | extras | |
| Rogue-lite | HUB (agora só depois de vencer o Defensor) | `test_rogue_lite*.py` | | extras | |
| Treino (Modo Treino, Treino por Seção) | tecla T no Pré-Voo; `--section` | `test_practice_mode.py` | | painel da fase (ideia "Menu que cresce") | |

## Falta decidir (você)

1. Jogar cada modificador marcado "caminho" pelo menos uma vez e preencher **Jogado?**.
2. Fechar a coluna **Decisão**: quais entram no caminho de quem começa (e em qual fase de campanha) e quais vão para uma aba de extras.
3. Os 5 inalcançáveis: ganham fase, vão para os extras ou ficam como estão.
