# Cortes Virais

## O que é

Uma ferramenta que roda no seu Mac. Você cola o link de uma live (ou de um vídeo longo), ela escolhe os melhores momentos e entrega cortes verticais prontos para postar: câmera do streamer em cima, jogo embaixo, título, gancho e legenda palavra por palavra. Junto de cada corte vem um texto de post pronto, com hashtags.

## Instalar (só na primeira vez)

Recomendado: **macOS 13 (Ventura) ou mais novo**. Funciona em Mac Intel e Apple Silicon.

1. Baixe o projeto no GitHub (botão verde **Code → Download ZIP**) e abra o ZIP para descompactar. Guarde a pasta onde preferir.
2. Dê **duplo clique** em `instalar.command`.
   - O Mac pode bloquear o primeiro clique com a mensagem "desenvolvedor não identificado". Sem problema: clique com o **botão direito** no arquivo, escolha **Abrir** e confirme em **Abrir**.
   - Se o Mac pedir a senha, digite e aperte Enter (ao digitar, nada aparece na tela; é normal).
   - Se o Homebrew (um instalador de programas) ainda não estiver no seu Mac, o instalador avisa e instala. Pode demorar vários minutos.
3. No fim, um arquivo de texto abre para você colar as chaves (veja a próxima seção).

Se der erro, o instalador explica na própria janela. Pode dar duplo clique de novo: ele continua de onde parou.

## As chaves

As chaves são como senhas que deixam o programa usar dois serviços. Você precisa de duas:

- **Groq** (transcreve o áudio): entre em **console.groq.com/keys**, crie uma conta, clique em criar chave (*Create API Key*) e copie.
- **Anthropic** (o Claude escolhe os momentos e escreve os posts): entre em **console.anthropic.com**, crie uma conta, adicione um pouco de crédito e vá em **Settings → API Keys** para criar e copiar uma chave.

Cole cada chave entre as aspas no arquivo que o instalador abriu, no lugar do texto `COLE_AQUI...`. Salve com **Cmd+S** e feche. Nunca mostre suas chaves para ninguém.

Para abrir o arquivo de novo: dê duplo clique em `Abrir Cortes Virais.command`; se faltar chave, ele abre o arquivo para você. O arquivo fica em `~/.cortes-virais/config.toml`.

## Usar

1. Dê duplo clique em `Abrir Cortes Virais.command`. Uma janela preta fica aberta (não feche enquanto estiver usando) e a página abre no navegador.
2. **Cole o link** da live ou do vídeo e clique para começar.
3. Espere. Uma live de 4 horas leva um bom tempo; a página mostra o andamento.
4. **Revise** os cortes: veja cada vídeo, ajuste título, gancho ou enquadramento se quiser.
5. **Copie o texto do post** e **poste** o vídeo no seu canal.

Os cortes ficam na pasta `CortesVirais`, dentro da sua pasta pessoal. Para parar o programa, feche a janela preta.

## Custos

Cada serviço cobra pelo que você usa, direto na sua conta. Não há assinatura do programa.

- Transcrição (Groq): cerca de **US$ 0,04 por hora de áudio**, ou seja, uns **US$ 0,16 por live de 4 horas**.
- Claude (escolher os momentos e escrever os posts): **alguns centavos de dólar por live**; depende do tamanho.
- Não há nenhum outro serviço pago.

## Dicas

- **Lives com restrição** (só para membros, com idade, ou que pedem login): na página, escolha o navegador onde você está logado no YouTube (por exemplo, Chrome) na opção de login. Assim o programa usa o seu acesso.
- **Respeite as regras de corte do canal original.** Alguns streamers permitem cortes, outros pedem autorização ou exigem crédito. Confira antes de postar e sempre dê o crédito.
- **Um canal por língua.** Se você posta em português e em inglês, mantenha um canal para cada língua. O programa pode legendar um vídeo em inglês em português, mas misturar línguas no mesmo canal atrapalha.

## Problemas comuns

- **"Desenvolvedor não identificado" / o arquivo não abre:** botão direito no arquivo → **Abrir** → **Abrir**.
- **Falta a chave / chave inválida:** abra `~/.cortes-virais/config.toml` (ou rode `Abrir Cortes Virais.command`, que abre o arquivo) e confira se as duas chaves estão entre aspas, sem espaços sobrando.
- **A página não abre sozinha:** com a janela preta aberta, entre em `http://127.0.0.1:8765` no navegador.
- **Vídeo não baixa:** pode ser live restrita (veja a dica do login) ou link errado. Tente de novo mais tarde.
- **Mac com macOS mais antigo que o 13:** o instalador avisa e pergunta se quer continuar. Nessas versões o Homebrew pode ter que compilar programas (ffmpeg, opencv) no seu Mac, o que pode levar horas ou falhar. Se possível, atualize o macOS em **Ajustes do Sistema → Geral → Atualização de Software** antes de instalar. Se o seu Mac não recebe mais atualização, pode tentar continuar mesmo assim, deixando o Mac ligado na tomada; se falhar, dê duplo clique em `instalar.command` de novo (ele continua de onde parou).
- **O YouTube não baixa e a mensagem fala em "JS runtime" ou "deno":** dê duplo clique em `instalar.command` de novo; ele instala o `deno`, que o YouTube passou a exigir.
- **Moveu ou atualizou a pasta do projeto:** dê duplo clique em `instalar.command` de novo. É rápido e não apaga suas chaves.
- **Nada ajudou:** tire uma foto da janela preta e da mensagem na página e mande para quem te ajuda.
