# Cortes Virais — design

Data: 2026-11-28

## Intenção

Ferramenta pessoal para alimentar o canal de cortes do dono. Ele cola um link
(live, podcast, vídeo longo, de qualquer plataforma que o yt-dlp aceite), e o
sistema entrega numa pasta cortes verticais prontos para postar, escolhidos pelo
potencial de viralizar, com legenda forte e um gancho em texto na tela nos primeiros segundos.
Sem voz de IA: o áudio é sempre o original da live.
O dono revisa e posta manualmente.

## Objetivos

- Colar um link numa página local e receber de 3 a N cortes prontos.
- Análise automática: transcrição + sinais (volume, velocidade do chat) + IA que
  dá nota de viralização a cada momento e explica o porquê.
- Gancho em texto na tela (primeiros ~3 s), escrito pela IA a partir do que é
  dito no trecho, sobre o áudio original — o corte já começa no momento.
- Texto do post caprichado, pronto para copiar: frase de gancho, contexto
  curto, pergunta que puxa comentário, 4–6 hashtags, crédito do canal original.
- Legenda palavra por palavra, com destaque na palavra falada, grande e legível.
- Corte 1080×1920, com layout automático (câmera em cima + conteúdo embaixo,
  rosto seguido em tela cheia, ou vídeo central com fundo desfocado).
- Para cada corte: título, legenda do post, hashtags e link com timestamp.

## Fora do escopo

- Postar automaticamente em redes sociais.
- Contas, vários usuários, servidor na nuvem, cobrança.
- Qualquer voz sintética / narração por IA (decidido pelo dono: só o áudio
  original).
- Edição manual na timeline (tipo CapCut). A página permite só ajustes simples.

## Anti-objetivos (falharia mesmo funcionando)

- Gancho ou título que inventa fato não dito no trecho (clickbait mentiroso).
- Nota alta para tudo — a escolha vira inútil. A IA deve ser dura.
- Gancho em texto que tapa a legenda ou o rosto no momento forte.
- Exigir que o dono mexa em terminal no uso do dia a dia.

## Restrições

- Roda num Mac Intel antigo (sem chip Apple). Transcrição por API: Groq
  (whisper-large-v3-turbo, com tempo por palavra; ~US$0,20 por live de 4 h).
  OpenAI Whisper como alternativa configurável. O Mac só baixa e renderiza
  (ffmpeg, com aceleração VideoToolbox quando disponível).
- Língua de origem: qualquer (detectada). Língua de saída: escolhida por
  trabalho (padrão pt-BR). Estratégia do dono: canal em pt-BR agora (conteúdo
  BR + conteúdo gringo traduzido); canal separado em inglês depois. Nunca
  misturar línguas no mesmo canal.
- Quando origem ≠ saída: Claude traduz por frase; a legenda vira frase-a-frase
  sincronizada aos segmentos (não palavra por palavra). Gancho, título e post
  saem direto na língua de saída.
- Custo por uso baixo: transcrição local (Whisper / faster-whisper), IA via API
  da Anthropic (centavos por live). Nenhum serviço de voz.
- Chaves de API ficam num arquivo local de configuração, nunca no código.
- Canais têm regras de corte; a página lembra isso na primeira vez de cada canal.

## Abordagens consideradas

- **A) Programa local com página web (escolhida).** Python + FastAPI servindo uma
  página em localhost; pipeline local; IA por API. Independe de conversa
  com o Claude, custo mínimo.
- B) Usar a skill "cortes-de-live" dentro do Claude a cada vez, adicionando
  gancho e post. Sem chaves, mas depende de uma conversa por live e é lento de operar.
- C) Servidor na nuvem 24h. Mensalidade de GPU, exagero para um canal.

O dono escolheu A.

## O que foi decidido

- Sem narração por voz. Áudio = só o original.
- Na tela: gancho em texto no topo nos primeiros segundos + legenda palavra
  por palavra durante todo o corte (opção 3 do dono).
- Texto do post (descrição do TikTok/Instagram) é entrega de primeira classe.
- Base: reaproveitar a lógica da skill cortes-de-live (download só do áudio,
  transcrição local, sinais de volume e chat, janelas, regras de escolha,
  detecção de câmera, legenda palavra por palavra, layout vertical), adaptando
  para pipeline autônomo.

## Como funciona (proposta)

1. **Entrada** — página local: campo de link, nº de cortes (padrão 3),
   liga/desliga gancho em texto. Mostra fila e andamento.
2. **Ouvir** — yt-dlp baixa só áudio + metadados + chat (se houver replay);
   a API do Groq transcreve (áudio em pedaços de até ~20 min) com tempos por palavra; calcula picos de volume e
   de chat.
3. **Escolher** — transcrição em janelas de ~12 min enviada ao Claude (modelo
   mais recente) com as regras de `como-escolher.md` (4 perguntas, nota 0–100,
   20–45 s). Saída JSON validada: início, fim, nota, motivo, título, legenda,
   hashtags, texto do gancho na tela, texto do post. Ajuste fino de início/fim pelas bordas de frase.
4. **Gancho e post** — gancho na tela: até ~7 palavras, maiúsculas, até 1
   emoji, só fatos do trecho, sem entregar o final; aparece no topo de 0 a ~3 s
   com animação de entrada, depois o título fixo assume. Texto do post: até
   ~300 caracteres + hashtags + "🎥 @canal original".
5. **Cortar** — baixa só os trechos escolhidos em vídeo, monta 1080×1920 com
   ffmpeg, legenda ASS palavra por palavra com destaque de cor, título no topo.
6. **Entregar** — pasta por vídeo com `NN-titulo.mp4`, `NN-titulo.txt` (texto
   do post pronto), botão "copiar" na página, imagem de
   conferência; a página lista os cortes com player, nota e motivo, e mostra os
   "quase entraram" para gerar com um clique.

## Ajustes na página (pós-geração)

Por corte: editar texto do gancho e do post; trocar título; mover início/fim
alguns segundos; regerar só aquele corte. Estilo global da legenda (cor, tamanho,
palavras por vez, maiúsculas).

## Decisões do construtor (Claude, revisáveis pelo dono)

- **Gancho:** em texto, sobre os primeiros ~3 s do próprio corte (não
  acrescenta tempo).
- **Destino:** Shorts, TikTok e Reels ao mesmo tempo → duração máx. 60 s; título e legenda dentro da área segura comum (fora dos 12% de baixo e
  da faixa lateral direita dos botões).
- **Layout errado:** a página mostra a imagem de conferência de cada corte, com
  botão de layout (câmera+conteúdo / tela cheia seguindo rosto / centro
  desfocado) e uma caixa de câmera arrastável sobre um quadro do vídeo. Sem
  checagem automática por visão de IA (custo); pode entrar depois.

## Deixado para quem constrói

- Estrutura de pastas e módulos, framework do front (simples, sem build é ok).
- Instalador de um clique (script) e verificação de ffmpeg.
- Formato exato do prompt e esquema JSON para a IA.
- Tratamento de erro de download (login/cookies do navegador).

## Aprovação

Aprovado pelo dono em 2026-11-28.
