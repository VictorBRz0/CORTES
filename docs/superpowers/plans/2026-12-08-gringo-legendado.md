# Gringo legendado — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development. Steps use checkbox syntax.

**Goal:** Legenda traduzida animada e sincronizada por pedaços + escolha de momentos pensada para o público brasileiro quando o vídeo é estrangeiro.
**Architecture:** Mudança contida em `cortes/legendas.py` (tradução em pedaços alinhados) e `cortes/escolher.py` + `cortes/prompts/escolher.md` (pergunta e regras para conteúdo traduzido). Render e pipeline não mudam: pedaços viram `Bloco` com `palavras` sintéticas.
**Tech Stack:** Python, anthropic SDK (padrão já usado: `_pedir_ferramenta`, strict tools, tool_choice auto).
**Spec:** `docs/superpowers/specs/2026-12-08-gringo-legendado-design.md`

## Global Constraints
- Tradução em português falado do Brasil, curta, natural; gírias/palavrões adaptados; nomes e números preservados.
- Pedaço de legenda ≤ `palavras_por_bloco` palavras (padrão 3) e ≤ 18 letras, sem cortar palavra.
- Tempos dos pedaços dentro de [0, m.fim − m.ini], crescentes, sem sobreposição.
- Uma chamada de tradução por corte; erro → `ErroTraducao` em português, nunca com a chave.
- Origem = saída: comportamento atual inalterado (palavra a palavra, sem pergunta nova aplicada).

## Review Focus
1. IA devolve `origem` que não aparece no segmento (paráfrase, maiúsculas, pontuação) → casamento normalizado; se falhar, fallback proporcional sem erro.
2. Segmento com uma palavra só ou tradução maior que o original → pedaços ainda cabem no tempo do segmento.
3. IA devolve menos pedaços/segmentos que o pedido → nova tentativa, depois `ErroTraducao`.
4. Pergunta `funciona_traduzido` false em vídeo de mesma língua (modelo erra) → ignorada quando origem = saída.
5. Pedaço com emoji/aspas → limpos como no modo palavra a palavra.

---

### Task 1: Legenda traduzida em pedaços sincronizados
**Files:** Modify `cortes/legendas.py`; Test `tests/test_legendas.py`
**Interfaces:**
- Consumes: `_pedir_ferramenta(cliente, cfg, sistema, texto, ferramenta, ferramentas)`, `Transcricao`, `Segmento.palavras`.
- Produces: `blocos_do_corte(...)` (mesma assinatura) que, quando origem ≠ saída, devolve vários `Bloco` por segmento, cada um com `palavras: list[Palavra]` sintéticas (uma por palavra pt, tempos interpolados dentro do pedaço). `alinhar_pedacos(seg: Segmento, pedacos: list[tuple[str, str]], m_ini: float, dur: float) -> list[Bloco]` (pt, origem).
- Ferramenta `registrar_traducoes` passa a ter esquema `{"segmentos": [{"pedacos": [{"pt": str, "origem": str}]}]}` (strict), um item por segmento na ordem.
- Prompt de tradução: pt-BR falado, curto, natural; gírias e palavrões adaptados; nomes/números preservados; cada pedaço ≤ N palavras e ≤ 18 letras; `origem` = trecho exato da fala original que o pedaço traduz, na ordem.
- [ ] Testes (RED primeiro):
  - `test_pedacos_alinhados`: segmento "I can't believe he did that" com palavras temporizadas; pedaços [("Não acredito","I can't believe"),("que ele fez isso","he did that")] → 2 blocos; bloco 1 começa no ini de "I" e termina ≤ ini de "he"; bloco 2 termina no fim de "that"; `palavras` não é None e tem 2 e 4 itens.
  - `test_origem_nao_casa_usa_proporcional`: origem inventada → blocos cobrem o segmento proporcionalmente ao tamanho do texto, crescentes, sem erro.
  - `test_limite_de_palavras`: pedaço "isso foi muito louco mesmo" com por_bloco=3 → dividido em pedaços ≤ 3 palavras.
  - `test_contagem_errada_tenta_de_novo`: 1º retorno com menos segmentos, 2º certo → ok, 2 chamadas; dois errados → ErroTraducao.
  - `test_mesma_lingua_inalterado`: origem = saída → mesmo resultado de antes (sem chamada à IA).
  - `test_prompt_ptbr`: texto do sistema enviado contém "português do Brasil" e "gírias".
- [ ] Implementar; suíte inteira verde e limpa; commit `feat: legenda traduzida em pedaços sincronizados`.

### Task 2: Escolha pensada para o público brasileiro
**Files:** Modify `cortes/escolher.py`, `cortes/prompts/escolher.md`; Test `tests/test_escolher.py`
**Interfaces:**
- `PERGUNTAS` ganha `"funciona_traduzido": "Funciona traduzido para quem não conhece a pessoa?"`; em `_candidato`, essa pergunta só elimina quando origem ≠ saída (passar a flag até `_candidato`).
- Prompt: seção "Quando a fala está em outra língua" (só incluída quando origem ≠ saída, via placeholder): descartar trocadilho/piada de cultura local/referência desconhecida; priorizar reação, briga, história, opinião forte, dinheiro, choque; gancho e título apresentam a pessoa pelo papel quando ela não é conhecida no Brasil ("BILIONÁRIO REVELA…", "PODCASTER AMERICANO…"); com mesma língua, responder `funciona_traduzido = true`.
- [ ] Testes (RED primeiro):
  - `test_funciona_traduzido_false_descarta_em_gringo`: transcrição `en`, saída `pt`, candidato com funciona_traduzido false → descartado.
  - `test_funciona_traduzido_ignorado_mesma_lingua`: `pt`→`pt`, false → mantido.
  - `test_prompt_secao_gringo`: `montar_prompt(info, "en", "pt")` contém "pelo papel" (ou o texto da regra) e `montar_prompt(info, "pt", "pt")` não contém a seção.
- [ ] Implementar; suíte inteira verde; commit `feat: escolha pensada para o público brasileiro em vídeo estrangeiro`.
