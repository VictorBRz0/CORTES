# Cortes Virais

## O que é

Uma ferramenta que roda no seu Mac. Você cola o link de um vídeo longo ou de uma live já encerrada. Ela escolhe os melhores momentos e entrega cortes verticais prontos para postar.

Cada corte tem:

- A imagem na vertical. Quando há uma câmera do streamer, ela fica em cima e o jogo embaixo. Sem câmera, a tela é centralizada ou segue o rosto.
- Um gancho (frase curta) nos 3 primeiros segundos, se você quiser. Depois entra o título.
- Legenda com a palavra falada em destaque.
- Um texto de post pronto, com hashtags e crédito ao canal.

## Instalar (só na primeira vez)

Funciona a partir do **macOS 12 (Monterey)**, em Mac Intel e Apple Silicon. O macOS 12 em Mac Intel é suportado. Não precisa de Homebrew nem da senha do Mac (só um Mac Apple Silicon sem Rosetta pode pedir a senha uma vez).

1. Baixe o projeto no GitHub (botão verde **Code → Download ZIP**) e abra o ZIP para descompactar. Guarde a pasta onde preferir.
2. Dê **duplo clique** em `instalar.command`.
   - O Mac pode bloquear o primeiro clique com a mensagem "desenvolvedor não identificado". Sem problema: clique com o **botão direito** no arquivo, escolha **Abrir** e confirme em **Abrir**. Faça o mesmo na primeira vez com `Abrir Cortes Virais.command`. Se não aparecer **Abrir**: Ajustes do Sistema → Privacidade e Segurança → **Abrir Mesmo Assim** (no macOS 12: Preferências do Sistema → Segurança e Privacidade → Geral → **Abrir Mesmo Assim**).
   - Ele baixa o que o programa precisa (Python, ffmpeg, deno e mais alguns arquivos) principalmente para dentro da pasta `~/.cortes-virais`. Na primeira vez leva alguns minutos, dependendo da internet.
3. Na primeira instalação, um arquivo de texto abre no fim para você colar as chaves (veja a próxima seção).

Se der erro, o instalador explica na própria janela. Pode dar duplo clique de novo: ele continua de onde parou.

## As chaves

As chaves são como senhas que deixam o programa usar dois serviços. Você precisa de duas:

- **Groq** (transcreve o áudio): entre em **console.groq.com/keys**, crie uma conta, clique em criar chave (*Create API Key*) e copie.
- **Anthropic** (o Claude escolhe os momentos, escreve os posts e traduz legendas): entre em **console.anthropic.com**, crie uma conta, adicione um pouco de crédito e vá em **Settings → API Keys** para criar e copiar uma chave.

Cole cada chave entre as aspas no arquivo que o instalador abriu, no lugar do texto `COLE_AQUI...`. Salve com **Cmd+S** e feche. Nunca mostre suas chaves para ninguém.

Para abrir o arquivo de novo: no Finder, aperte **Cmd+Shift+G**, digite `~/.cortes-virais` e aperte Enter. Depois, no `config.toml`, use botão direito → **Abrir com** → **Editor de Texto**. (Enquanto o arquivo ainda tiver o texto `COLE_AQUI`, o `Abrir Cortes Virais.command` abre ele sozinho.)

## Usar

1. Dê duplo clique em `Abrir Cortes Virais.command`. Uma janela do Terminal fica aberta (não feche enquanto estiver usando) e a página abre no navegador.
2. **Cole o link** (YouTube, Twitch, Kick e outros). Espere a página mostrar o nome, a duração e o custo da transcrição.
3. Escolha as opções:
   - **Quantos cortes**: de 1 a 10. O normal é 3. Podem sair menos, se o vídeo não tiver momentos bons o bastante.
   - **Língua dos cortes**: Português ou Inglês.
   - **Gancho na tela**: ligado ou desligado.
   - **Login do site**: só se o site pedir login (veja as Dicas).
4. Clique em **Começar os cortes** e espere. Uma live de 4 horas leva um bom tempo. A página mostra o andamento.
5. **Revise** cada corte. Você pode mudar o gancho, o título, o texto do post, o início e o fim (o corte fica entre 15 e 60 segundos), a **Montagem da tela** e a **Caixa da câmera**. Depois clique em **Regerar corte**. Sai uma versão nova e a antiga continua guardada.
6. Em **Quase entraram** ficam momentos que ficaram de fora. O botão **Gerar este corte** cria mais um.
7. Clique em **Copiar post** e poste o vídeo no seu canal. Se você mudou o texto, clique em **Regerar corte** antes de copiar.

Os cortes ficam na pasta `CortesVirais`, dentro da sua pasta pessoal. Há uma pasta para cada vídeo, e os arquivos estão em `cortes` dentro dela. Para parar o programa, feche a janela do Terminal.

## Vídeo gringo com legenda em português

1. Cole o link do vídeo em inglês (ou outra língua).
2. Deixe **Língua dos cortes = Português**. Já vem assim.
3. Comece normalmente.

O som continua o original. A legenda sai em português, em pedaços curtos que acompanham a fala. O gancho, o título e o texto do post também saem em português.

A opção **Inglês** faz o mesmo para o outro lado: é para um canal em inglês.

## Estilo da legenda

Na página, abra **Estilo da legenda**. Você escolhe:

- **Cor de destaque**: a cor da palavra falada e da caixa do título.
- **Tamanho** da legenda.
- **Palavras por vez**: de 1 a 6. Palavras longas podem aparecer em menor quantidade.
- **Maiúsculas**: ligado ou desligado.

Clique em **Salvar estilo**. Ele vale para os próximos cortes.

Para mudar um corte já feito, mude também alguma coisa nele (o título, por exemplo) e clique em **Regerar corte**. Só o **Palavras por vez** precisa de mais: mude o início ou o fim do corte.

## Custos

Cada serviço cobra direto na sua conta. Não há assinatura do programa.

- **Transcrição (Groq):** no plano gratuito não há cobrança, mas há limite de uso (veja abaixo). No plano pago, cerca de **US$ 0,04 por hora de áudio**, ou seja, uns **US$ 0,16 por live de 4 horas**.
- **Claude** (Anthropic): Ainda não medimos; numa live longa pode chegar perto de um dólar. Confira o gasto na conta da Anthropic depois do primeiro vídeo. Legendas traduzidas gastam um pouco mais. O valor da página é só da transcrição; o gasto do Claude aparece na sua conta da Anthropic.

### Limite do plano gratuito do Groq

O plano gratuito aceita cerca de **2 horas de áudio por hora** e **8 horas por dia**. O Groq pode mudar esses números. Confira em **console.groq.com/docs/rate-limits**.

Uma live longa pode passar do limite. Aí aparece a mensagem:

> Limite de uso do Groq atingido. Já salvei o que foi transcrito; tente de novo em cerca de X min.

Não se preocupe. Espere o tempo indicado e clique em **Tentar de novo**. O programa continua de onde parou. Numa live de 4 horas, isso pode acontecer no plano gratuito.

## Dicas

- **Vídeos com restrição** (só para membros, com idade, ou que pedem login): na página, abra **Login do site** e escolha o navegador onde você está logado (por exemplo, Chrome). Assim o programa usa o seu acesso.
- **Respeite as regras de corte do canal original.** Alguns streamers permitem cortes, outros pedem autorização ou exigem crédito. Confira antes de postar e sempre dê o crédito.
- **Um canal por língua.** Se você posta em português e em inglês, mantenha um canal para cada língua.

## Problemas comuns

- **"Desenvolvedor não identificado" / o arquivo não abre:** botão direito no arquivo → **Abrir** → **Abrir**. Se não aparecer **Abrir**: Ajustes do Sistema → Privacidade e Segurança → **Abrir Mesmo Assim** (no macOS 12: Preferências do Sistema → Segurança e Privacidade → Geral → **Abrir Mesmo Assim**).
- **Falta a chave / chave recusada:** abra o `config.toml` (veja "As chaves"). Confira se as duas chaves estão entre aspas, sem espaços sobrando. Salve, recarregue a página e clique em **Tentar de novo** (se algum trabalho parou com erro).
- **"A Anthropic devolveu um erro" ou "recusou por limite de uso ou de crédito":** confira se ainda há crédito na sua conta da Anthropic. Se houver, espere alguns minutos e tente de novo.
- **Limite de uso do Groq atingido:** espere o tempo da mensagem e clique em **Tentar de novo** (veja "Custos").
- **A página não abre sozinha:** com a janela do Terminal aberta, entre em `http://127.0.0.1:8765` no navegador.
- **A janela mostra "Cortes Virais encerrado" logo ao abrir:** o programa talvez já esteja aberto em outra janela. Use a que já está aberta, ou feche todas e abra de novo.
- **Apareceu "Interrompido":** o programa foi fechado no meio do trabalho. Clique em **Tentar de novo**.
- **Um corte não foi montado:** clique em **Regerar corte** nele.
- **Vídeo não baixa:** a live precisa ter terminado. Pode ser um vídeo restrito (veja a dica do login) ou um link errado. Link de canal ou de playlist não funciona. Tente de novo mais tarde.
- **O ffmpeg não abre ou não é encontrado** (o ffmpeg é o programa que monta os vídeos): dê duplo clique em `instalar.command` de novo. Ele testa o ffmpeg e baixa outra vez se estiver com defeito. Depois feche a janela do Terminal e abra o programa de novo. Se continuar, tire uma foto da mensagem e mande para quem te ajuda.
- **O YouTube não baixa e a mensagem fala em "JS runtime" ou "deno":** dê duplo clique em `instalar.command` de novo; ele instala o `deno`, que o YouTube exige.
- **A instalação parou num download:** confira a internet e dê duplo clique em `instalar.command` de novo; ele continua de onde parou.
- **Mac com macOS mais antigo que o 12:** não é suportado. O instalador avisa e pergunta se quer continuar. Mesmo continuando, o deno não abre nessas versões e a instalação deve parar. Se possível, atualize o macOS em **Preferências do Sistema → Atualização de Software**.
- **Moveu ou atualizou a pasta do projeto:** dê duplo clique em `instalar.command` de novo. É rápido e não apaga suas chaves.
- **Nada ajudou:** tire uma foto da janela do Terminal e da mensagem na página e mande para quem te ajuda.
