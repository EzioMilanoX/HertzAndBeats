# Rascunho da página no itch.io (NÃO publicado)

Rascunho local para a ideia "Página no itch.io com a trilha". Nada foi publicado nem configurado (sem conta, sem butler, sem chave). Os pontos entre `[colchetes]` dependem de decisões que ainda não foram tomadas: nome final, licença da trilha, GIFs e preço.

---

## Título
Hertz & Beats `[nome final: decidir na busca de marca]`

## Frase curta
Você é o núcleo. A música atira, você responde no tempo.

## Topo da página
`[3 GIFs: (1) Defensor, mira 360 graus atirando no tempo; (2) Arcade 4K nas colunas; (3) uma trilha original no refrão]`

## Descrição
Hertz & Beats é um jogo de ritmo em que as notas são ameaças. Elas nascem na borda da arena e chegam ao seu anel exatamente na batida. Mire com o mouse e atire no tempo, ou atravesse o impacto com um dash.

- **Defensor**: arena radial, mira em 360 graus, uma campanha de 6 fases com tutorial.
- **Arcade 4K**: quatro colunas (A S W D), para quem vem dos jogos de ritmo de pista.
- **Trilhas originais**: Maré Lenta, Contratempo e Hiperpulso, com os charts escritos à mão.
- **Calibragem de latência**: uma tela de metrônomo, e o fim de cada fase sugere o ajuste quando você erra sempre para o mesmo lado.

Esta é uma versão de **playtest gratuita**. Conte o que achou: onde errou, se a nota estava no lugar que a música pedia.

## Controles
| Ação | Controle |
|---|---|
| Mirar (Defensor) | mouse |
| Atirar | botão esquerdo (direito nas fases de polaridade) |
| Dash | espaço |
| Colunas (Arcade 4K) | A, S, W, D |
| Pausar | Esc |
| Latência durante a fase | `=` e `-` |

## Trilha sonora para baixar
`[arquivos: Maré Lenta, Contratempo e Hiperpulso em FLAC e MP3 com metadados, e as stems (instrumental e lead). Os .wav saem de tools/compor_faixas.py --todas --stems; a conversão para FLAC/MP3 ainda não existe]`

Licença da trilha: `[decidir, por exemplo CC BY 4.0]`. Pode usar em vídeos e lives: `[confirmar ao decidir a licença]`.

## Como abrir no Windows
O jogo não tem assinatura digital, então o Windows pode mostrar "O Windows protegeu o computador". Para abrir:
1. Extraia o .zip inteiro numa pasta (não rode de dentro do .zip).
2. Abra `HertzAndBeats.exe`.
3. Se aparecer o aviso azul, clique em **Mais informações** e depois em **Executar assim mesmo**.

O jogo grava o progresso e a calibragem na própria pasta dele.

## Requisitos
Windows 10 ou 11, 64 bits. Mouse. Fone ajuda a calibrar.

## Detalhes da página (itch.io)
- Tipo: jogo para download; preço: gratuito `[ou "pague o quanto quiser"]`
- Gênero: Ritmo. Tags: rhythm, bullet-hell, music, arcade, original-soundtrack
- Idiomas: português `[inglês quando o i18n estiver completo]`
