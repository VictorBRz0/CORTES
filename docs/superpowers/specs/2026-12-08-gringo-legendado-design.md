# Cortes de gringo legendados em português — design curto

Data: 2026-12-08 · Aprovado pelo dono em 2026-12-08.

## Intenção
O dono quer postar, no canal pt-BR, cortes de conteúdo estrangeiro com legenda em português — "com muita qualidade". O sistema já traduz (legenda frase a frase, gancho/título/post em pt). Esta mudança eleva a qualidade em dois pontos que aparecem na tela.

## Objetivos
1. **Legenda traduzida animada e sincronizada.** A tradução continua por frase (sentido), mas aparece em pedaços de 2–3 palavras com destaque, como a legenda palavra a palavra. Cada pedaço é alinhado ao trecho correspondente da fala original (a IA indica qual trecho original cada pedaço traduz; os tempos vêm das palavras originais). Se o alinhamento falhar, divide o tempo do segmento proporcionalmente ao tamanho do texto.
2. **Tradução em português falado do Brasil:** curta, natural, gírias e palavrões adaptados (não literais), números e nomes preservados.
3. **Escolha pensada para o brasileiro (só quando origem ≠ saída):** nova pergunta obrigatória "funciona traduzido para quem não conhece a pessoa?"; descartar trocadilho, piada de cultura americana, referência que o brasileiro não pega; priorizar reação, briga, história, opinião forte, dinheiro, choque; gancho/título apresentam a pessoa pelo papel quando ela não é famosa no Brasil ("BILIONÁRIO REVELA…").

## Fora do escopo
Busca de conteúdo gringo; legenda dupla; dublagem/voz.

## Anti-objetivos
Tradução literal/robótica; pedaço de legenda fora de sincronia com a fala; perder o sentido da frase por traduzir palavra por palavra.

## Abordagens
- A (escolhida): IA devolve, por segmento, pedaços `{pt, origem}`; tempos pelo casamento de `origem` com as palavras originais; fallback proporcional.
- B: dividir o tempo proporcionalmente sempre — mais simples, sincronia pior.
- C: traduzir palavra a palavra — sincronia ótima, tradução ruim.

## Decisões do construtor
- Mesma chamada de tradução por corte (uma chamada), saída estrita via ferramenta.
- Pedaço ≤ 3 palavras / ≤ 18 letras (LETRAS_POR_BLOCO), configurável por `palavras_por_bloco` do estilo.
- Cada pedaço vira um `Bloco` com `palavras` sintéticas (tempos interpolados dentro do pedaço) para o renderer destacar a palavra ativa sem mudanças no render.
- Pergunta nova no esquema sempre presente; o prompt manda responder `true` quando a fala já está na língua de saída.
