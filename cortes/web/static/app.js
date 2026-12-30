"use strict";
// Cortes Virais — página local. JavaScript puro, sem build e sem nada de fora.

const $ = (sel, raiz = document) => raiz.querySelector(sel);
const $$ = (sel, raiz = document) => Array.from(raiz.querySelectorAll(sel));

const ETAPAS = [
  ["baixando", "Baixando", 0.0, 0.1],
  ["transcrevendo", "Transcrevendo", 0.1, 0.5],
  ["escolhendo", "Escolhendo momentos", 0.5, 0.7],
  ["cortando", "Montando os cortes", 0.7, 1.0],
];
const RODANDO = ["baixando", "transcrevendo", "escolhendo", "cortando"];
const LAYOUTS = [
  ["auto", "Automático"],
  ["camera", "Câmera em cima"],
  ["cheia", "Tela cheia"],
  ["centro", "Centro"],
];
const LIMITES = { gancho: 7, titulo: 45, post: 300 };

const estado = {
  trabalhos: [],
  aberto: null,        // id do trabalho na revisão
  detalhe: null,       // detalhe do trabalho aberto
  assinatura: "",      // para só redesenhar a revisão quando algo mudou
  estimativa: null,    // resultado de /api/estimar para o link atual
  configOk: true,
};

// ------------------------------------------------------------ utilidades

async function api(metodo, url, corpo) {
  const opcoes = { method: metodo, headers: {} };
  if (corpo !== undefined) {
    opcoes.headers["Content-Type"] = "application/json";
    opcoes.body = JSON.stringify(corpo);
  }
  let resp;
  try {
    resp = await fetch(url, opcoes);
  } catch (e) {
    throw new Error("A página perdeu a conexão com o Cortes Virais. Ele ainda está aberto no Terminal?");
  }
  let dado = null;
  try { dado = await resp.json(); } catch (e) { /* resposta sem JSON */ }
  if (!resp.ok) throw new Error((dado && dado.erro) || "Algo deu errado (código " + resp.status + ").");
  return dado;
}

function relogio(s) {
  s = Math.max(0, Math.round(Number(s) || 0));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), seg = s % 60;
  const dd = (n) => String(n).padStart(2, "0");
  return h ? h + ":" + dd(m) + ":" + dd(seg) : m + ":" + dd(seg);
}

function duracaoLegivel(s) {
  s = Math.round(Number(s) || 0);
  const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
  if (h && m) return h + " h " + m + " min";
  if (h) return h + " h";
  if (m) return m + " min";
  return s + " s";
}

function dinheiro(v) {
  const n = Number(v) || 0;
  if (n > 0 && n < 0.01) return "menos de US$ 0,01";
  return "US$ " + n.toFixed(2).replace(".", ",");
}

function palavras(t) { return (t || "").trim().split(/\s+/).filter(Boolean).length; }

let toastTimer = null;
function avisar(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("visivel");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("visivel"), 3200);
}

async function copiar(texto) {
  try {
    await navigator.clipboard.writeText(texto);
    return true;
  } catch (e) {
    const area = document.createElement("textarea");
    area.value = texto;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (e2) { ok = false; }
    area.remove();
    return ok;
  }
}

function el(tag, attrs = {}, ...filhos) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined && v !== false) e.setAttribute(k, v === true ? "" : v);
  }
  for (const f of filhos) if (f !== null && f !== undefined) e.append(f);
  return e;
}

// ------------------------------------------------------------ configuração

async function verConfig() {
  try {
    const c = await api("GET", "/api/config");
    estado.configOk = c.ok;
    $("#aviso-config").hidden = c.ok;
    if (!c.ok) {
      $("#aviso-config-msg").textContent = c.erro;
      $("#aviso-config-caminho").textContent = c.caminho;
    } else if (c.pasta_saida) {
      const p = $("#pasta");
      p.hidden = false;
      p.textContent = "Os cortes ficam em " + c.pasta_saida;
    }
  } catch (e) {
    avisar(e.message);
  }
  atualizarBotaoComecar();
}

// ------------------------------------------------------------ novo trabalho

function quantos() { return Number($("#quantos").value || $("#quantos").textContent) || 3; }

$$(".passo-btn[data-passo]").forEach((b) => b.addEventListener("click", () => {
  const n = Math.min(10, Math.max(1, quantos() + Number(b.dataset.passo)));
  $("#quantos").value = n;
  $("#quantos").textContent = n;
}));

let estimarTimer = null;
let estimarVez = 0;
function agendarEstimativa(atraso = 650) {
  clearTimeout(estimarTimer);
  estado.estimativa = null;
  atualizarBotaoComecar();
  const link = $("#link").value.trim();
  const caixa = $("#estimativa");
  if (!link) { caixa.hidden = true; return; }
  estimarTimer = setTimeout(() => estimar(link), atraso);
}

async function estimar(link) {
  const vez = ++estimarVez;
  const caixa = $("#estimativa");
  caixa.hidden = false;
  caixa.className = "estimativa carregando";
  caixa.textContent = "Lendo o link para ver a duração e o custo…";
  const params = new URLSearchParams({ link });
  const cookies = $("#cookies").value;
  if (cookies) params.set("cookies", cookies);
  try {
    const d = await api("GET", "/api/estimar?" + params);
    if (vez !== estimarVez) return;
    estado.estimativa = { link, ...d };
    caixa.className = "estimativa";
    caixa.replaceChildren(
      el("div", { class: "est-video", text: d.titulo || "Vídeo encontrado" }),
      el("div", { class: "est-numeros" },
        el("span", {}, "Canal ", el("b", { text: d.canal || "desconhecido" })),
        el("span", {}, "Duração ", el("b", { text: duracaoLegivel(d.duracao_s) })),
        el("span", {}, "Custo da transcrição ≈ ", el("b", { text: dinheiro(d.custo_usd) }))),
      d.primeira_vez_do_canal
        ? el("p", { class: "aviso-canal", text: "Primeira vez com " + (d.canal || "esse canal") +
            ": veja se o canal permite cortes antes de postar." })
        : null,
    );
  } catch (e) {
    if (vez !== estimarVez) return;
    caixa.className = "estimativa ruim";
    caixa.textContent = e.message;
  }
  atualizarBotaoComecar();
}

function atualizarBotaoComecar() {
  const link = $("#link").value.trim();
  const pronto = estado.configOk && estado.estimativa && estado.estimativa.link === link;
  $("#comecar").disabled = !pronto;
  $("#dica-comecar").textContent = !estado.configOk
    ? "Arrume a configuração acima para poder começar."
    : !link ? "Cole um link para ver a duração e o custo antes de começar."
    : pronto ? "Os cortes ficam prontos aqui embaixo. Pode deixar a página aberta."
    : "Esperando a leitura do link…";
}

$("#link").addEventListener("input", () => agendarEstimativa());
$("#link").addEventListener("paste", () => agendarEstimativa(50));
$("#cookies").addEventListener("change", () => agendarEstimativa(50));

$("#form-novo").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const botao = $("#comecar");
  botao.disabled = true;
  try {
    const r = await api("POST", "/api/trabalhos", {
      link: $("#link").value.trim(),
      quantos: quantos(),
      lingua_saida: $('input[name="lingua"]:checked').value,
      gancho: $("#gancho").checked,
      cookies: $("#cookies").value || null,
    });
    $("#link").value = "";
    $("#estimativa").hidden = true;
    estado.estimativa = null;
    avisar("Trabalho na fila. Acompanhe o andamento abaixo.");
    await atualizarLista();
    abrir(r.id);
  } catch (e) {
    avisar(e.message);
  }
  atualizarBotaoComecar();
});

// ------------------------------------------------------------ lista de trabalhos

function nomeDoTrabalho(t) { return t.titulo || "Vídeo ainda sem nome"; }

function desenharTrabalho(li, t) {
  li.className = "trabalho " + t.estado + (t.id === estado.aberto ? " aberto" : "");
  li.replaceChildren();
  const info = el("div", {},
    el("div", { class: "trabalho-nome" + (RODANDO.includes(t.estado) ? " ao-vivo" : ""), text: nomeDoTrabalho(t) }),
    el("div", { class: "trabalho-link", text: t.link }));
  const botoes = el("div", { class: "trabalho-botoes" });
  if (t.estado === "pronto" || (t.estado === "cortando")) {
    botoes.append(el("button", { type: "button", class: "btn btn-secundario", text: t.id === estado.aberto ? "Vendo os cortes" : "Ver cortes",
      onclick: () => abrir(t.id) }));
  }
  if (t.estado === "erro") {
    botoes.append(el("button", { type: "button", class: "btn btn-principal", text: "Tentar de novo",
      onclick: () => tentarDeNovo(t.id) }));
    botoes.append(el("button", { type: "button", class: "btn btn-secundario", text: "Ver cortes", onclick: () => abrir(t.id) }));
  }
  if (t.estado === "pronto" || t.estado === "erro") {
    botoes.append(el("button", { type: "button", class: "btn-mini", text: "Tirar da lista", onclick: () => tirar(t.id) }));
  }
  li.append(info, botoes);

  if (t.estado !== "erro") {
    const etapas = el("div", { class: "etapas", role: "progressbar", "aria-valuemin": "0", "aria-valuemax": "100",
      "aria-valuenow": String(Math.round((t.progresso || 0) * 100)), "aria-label": "Andamento" });
    const atual = ETAPAS.findIndex(([e]) => e === t.estado);
    ETAPAS.forEach(([chave, nome, ini, fim], i) => {
      const feita = t.estado === "pronto" || (atual >= 0 && i < atual);
      const frac = i === atual ? Math.min(1, Math.max(0, ((t.progresso || 0) - ini) / (fim - ini))) : 0;
      const barra = el("i");
      if (i === atual) barra.style.width = (frac * 100).toFixed(1) + "%";
      etapas.append(el("div", { class: "etapa" + (feita ? " feita" : "") + (i === atual ? " atual" : "") },
        el("div", { class: "etapa-barra" }, barra),
        el("div", { class: "etapa-nome", text: nome })));
    });
    li.append(etapas);
  }
  const msg = t.estado === "fila" ? "Na fila. Começa quando o trabalho anterior terminar." : t.mensagem;
  if (msg) li.append(el("p", { class: "trabalho-msg", text: msg }));
}

async function atualizarLista() {
  let lista;
  try {
    lista = await api("GET", "/api/trabalhos");
  } catch (e) {
    return;
  }
  estado.trabalhos = lista;
  const ol = $("#lista");
  const vistos = new Set();
  lista.forEach((t, i) => {
    vistos.add(t.id);
    let li = ol.querySelector('[data-id="' + t.id + '"]');
    const chave = JSON.stringify([t.estado, t.progresso, t.mensagem, t.titulo, t.id === estado.aberto]);
    if (!li) { li = el("li", { "data-id": t.id }); }
    if (li.dataset.chave !== chave) { desenharTrabalho(li, t); li.dataset.chave = chave; }
    if (ol.children[i] !== li) ol.insertBefore(li, ol.children[i] || null);
  });
  $$("li[data-id]", ol).forEach((li) => { if (!vistos.has(li.dataset.id)) li.remove(); });
  $("#lista-vazia").hidden = lista.length > 0;
  if (estado.aberto && !vistos.has(estado.aberto)) fecharRevisao();
}

async function tentarDeNovo(id) {
  try {
    await api("POST", "/api/trabalhos/" + id + "/tentar");
    avisar("Trabalho de volta na fila.");
    await atualizarLista();
  } catch (e) { avisar(e.message); }
}

async function tirar(id) {
  try {
    await api("DELETE", "/api/trabalhos/" + id);
    if (estado.aberto === id) fecharRevisao();
    await atualizarLista();
  } catch (e) { avisar(e.message); }
}

// ------------------------------------------------------------ revisão dos cortes

function fecharRevisao() {
  estado.aberto = null;
  estado.detalhe = null;
  estado.assinatura = "";
  $$("#revisao .corte").forEach(desmontar);
  $("#revisao").hidden = true;
  $("#revisao").replaceChildren();
}

// O que cada cartão precisa desligar quando sai da página (o observador da imagem da câmera).
const desmontes = new WeakMap();
function desmontar(no) {
  const f = desmontes.get(no);
  if (f) { desmontes.delete(no); f(); }
}

// Põe `filhos` em `pai`, nessa ordem, sem tirar do lugar os nós que já estão certos:
// assim um campo em edição não perde o foco nem o vídeo para de tocar.
function colocar(pai, filhos) {
  const ficam = new Set(filhos);
  Array.from(pai.children).forEach((c) => { if (!ficam.has(c)) c.remove(); });
  filhos.forEach((f, i) => { if (pai.children[i] !== f) pai.insertBefore(f, pai.children[i] || null); });
}

async function abrir(id, rolar = true) {
  if (estado.aberto !== id) {
    estado.aberto = id;
    estado.assinatura = "";
    $$("#lista li").forEach((li) => { li.dataset.chave = ""; });
  }
  await atualizarDetalhe(true);
  atualizarLista();
  if (rolar) $("#revisao").scrollIntoView({ behavior: "smooth", block: "start" });
}

function assinaturaDe(d) {
  return JSON.stringify([d.id, d.estado, d.titulo, d.momentos.map((m) => [m.n, m.arquivo, m.erro, m.quadro]),
    d.quase.map((q) => [q.n, q.titulo])]);
}

async function atualizarDetalhe(forcar = false) {
  if (!estado.aberto) return;
  let d;
  try {
    d = await api("GET", "/api/trabalhos/" + estado.aberto);
  } catch (e) {
    return;
  }
  if (d.id !== estado.aberto) return;
  estado.detalhe = d;
  const ass = assinaturaDe(d);
  if (forcar || ass !== estado.assinatura) {
    estado.assinatura = ass;
    desenharRevisao(d);
  }
}

// Redesenha a revisão aproveitando os cartões que não mudaram: o que a pessoa editou
// num corte não se perde quando outro corte é regerado ou um "quase" vira corte.
function desenharRevisao(d) {
  const sec = $("#revisao");
  sec.hidden = false;
  const editavel = d.estado === "pronto" || d.estado === "erro";
  const antigos = new Map($$(".cortes > .corte", sec).map((no) => [no.dataset.n, no]));
  const topo = el("div", { class: "revisao-topo" },
    el("div", {},
      el("h2", { text: nomeDoTrabalho(d) }),
      el("p", { text: (d.canal ? "Canal " + d.canal + ". " : "") +
        (d.momentos.length === 1 ? "1 corte." : d.momentos.length + " cortes.") +
        (editavel ? "" : " Ainda montando: dá para editar quando terminar.") })),
    el("button", { type: "button", class: "btn-mini", text: "Fechar", onclick: fecharRevisao }));
  const cortes = $(".cortes", sec) || el("div", { class: "cortes" });
  const cartoes = d.momentos.map((m) => {
    const chave = JSON.stringify([d.id, editavel, m]);
    let no = antigos.get(String(m.n));
    if (no && no.dataset.chave === chave) {
      antigos.delete(String(m.n));
    } else {
      no = montarCorte(d, m, editavel);
      no.dataset.n = String(m.n);
      no.dataset.chave = chave;
    }
    return no;
  });
  antigos.forEach(desmontar);
  colocar(cortes, cartoes);
  const partes = [topo];
  if (d.momentos.length) {
    partes.push(cortes);
  } else {
    partes.push(el("p", { class: "vazio", text: d.estado === "pronto"
      ? "Nenhum corte saiu desse vídeo. Se tiver algum momento na lista abaixo, você pode gerar mesmo assim."
      : "Os cortes aparecem aqui assim que forem montados." }));
  }
  if (d.quase.length) {
    const chave = JSON.stringify([d.id, editavel, d.quase]);
    let quase = $(":scope > .quase", sec);
    if (!quase || quase.dataset.chave !== chave) {
      quase = montarQuase(d, editavel);
      quase.dataset.chave = chave;
    }
    partes.push(quase);
  }
  colocar(sec, partes);
}

function montarQuase(d, editavel) {
  const lista = el("ol", { class: "quase-lista" });
  d.quase.forEach((q, k) => {
    const status = el("span", { class: "regerar-status", "aria-live": "polite" });
    const botao = el("button", { type: "button", class: "btn btn-secundario", text: "Gerar este corte", disabled: !editavel });
    const li = el("li", { class: "quase-item" },
      el("span", { class: "nota", text: Math.round(q.nota || 0) }),
      el("div", {},
        el("h4", { text: q.titulo || "Sem título" }),
        el("p", { text: relogio(q.ini) + " até " + relogio(q.fim) + ". " + (q.motivo || "") })),
      botao, status);
    botao.addEventListener("click", async () => {
      botao.disabled = true;
      li.classList.add("ocupado");
      status.className = "regerar-status";
      status.textContent = "Gerando o corte… isso pode levar alguns minutos.";
      try {
        // `ini` deixa o servidor conferir que o item k ainda é este momento (409 se a lista mudou).
        const r = await api("POST", "/api/trabalhos/" + d.id + "/quase/" + k + (q.ini == null ? "" : "?" + new URLSearchParams({ ini: String(q.ini) })));
        avisar("Corte gerado e adicionado à lista.");
        estado.detalhe = r.trabalho;
        estado.assinatura = assinaturaDe(r.trabalho);
        desenharRevisao(r.trabalho);
      } catch (e) {
        li.classList.remove("ocupado");
        status.className = "regerar-status ruim";
        status.textContent = e.message;
        botao.disabled = false;
      }
    });
    lista.append(li);
  });
  return el("section", { class: "quase" },
    el("h2", { text: "Quase entraram" }),
    el("p", { text: "Momentos que ficaram de fora por pouco. Gere qualquer um deles como mais um corte." }),
    lista);
}

function montarCorte(d, m, editavel) {
  const no = $("#tpl-corte").content.firstElementChild.cloneNode(true);
  const original = { gancho: m.gancho || "", titulo: m.titulo || "", post: m.post || "" };
  const edicao = { ini: 0, fim: 0, layout: m.layout || "auto", camera: m.camera || null, cameraMudou: false };

  // tela
  const video = $("video", no);
  if (m.video) {
    video.src = m.video;
    if (m.conferir) video.poster = m.conferir;
  } else {
    video.hidden = true;
    const vazio = $(".tela-vazia", no);
    vazio.hidden = false;
    vazio.textContent = m.erro ? "Esse corte não foi montado." : "Montando…";
  }

  $(".corte-titulo", no).textContent = "Corte " + m.n;
  const nota = $(".nota", no);
  nota.replaceChildren(String(Math.round(m.nota || 0)), el("small", { text: "/100" }));
  nota.title = "Nota do momento (0 a 100)";
  if ((m.nota || 0) < 75) nota.classList.add("media");
  const dur = (m.fim || 0) - (m.ini || 0);
  $(".corte-tempo", no).textContent = "Do vídeo original: " + relogio(m.ini) + " até " + relogio(m.fim) +
    " (" + Math.round(dur) + " s)";
  $(".motivo", no).textContent = m.motivo || "";
  if (m.erro) { const e = $(".corte-erro", no); e.hidden = false; e.textContent = m.erro; }

  // textos
  const botaoRegerar = $('[data-acao="regerar"]', no);
  const status = $(".regerar-status", no);

  function mudancas() {
    const mud = {};
    for (const campo of ["gancho", "titulo", "post"]) {
      const v = $('[data-campo="' + campo + '"]', no).value;
      const norm = campo === "gancho" ? v.trim().toUpperCase() : v.trim();
      const orig = campo === "gancho" ? original[campo].trim().toUpperCase() : original[campo].trim();
      if (norm !== orig) mud[campo] = v.trim();
    }
    if (edicao.ini) mud.ini_delta = edicao.ini;
    if (edicao.fim) mud.fim_delta = edicao.fim;
    if (edicao.layout !== (m.layout || "auto")) mud.layout = edicao.layout;
    if (edicao.cameraMudou) mud.camera = edicao.camera;
    return mud;
  }

  function atualizar() {
    for (const campo of ["gancho", "titulo", "post"]) {
      const entrada = $('[data-campo="' + campo + '"]', no);
      const cont = $('[data-de="' + campo + '"]', no);
      const n = campo === "gancho" ? palavras(entrada.value) : entrada.value.trim().length;
      cont.textContent = n + " de " + LIMITES[campo] + (campo === "gancho" ? " palavras" : " letras");
      cont.classList.toggle("passou", n > LIMITES[campo]);
      const orig = original[campo];
      entrada.closest(".campo").classList.toggle("mudou",
        (campo === "gancho" ? entrada.value.trim().toUpperCase() !== orig.trim().toUpperCase() : entrada.value.trim() !== orig.trim()));
    }
    const novaDur = dur - edicao.ini + edicao.fim;
    for (const lado of ["ini", "fim"]) {
      const v = edicao[lado];
      $('[data-mostra="' + lado + '"]', no).textContent = v ? (v > 0 ? "+" : "−") + Math.abs(v) + " s" : "";
    }
    const mud = mudancas();
    const nMud = Object.keys(mud).length;
    botaoRegerar.disabled = !editavel || (!nMud && !m.erro);
    if (!no.classList.contains("ocupado")) {
      status.className = "regerar-status";
      if (!editavel) status.textContent = "Espere o trabalho terminar para regerar.";
      else if (novaDur < 15 || novaDur > 60) {
        status.className = "regerar-status ruim";
        status.textContent = "Com esse tempo o corte fica com " + Math.round(novaDur) + " s; precisa ficar entre 15 e 60 s.";
      } else status.textContent = nMud ? (nMud === 1 ? "1 mudança para aplicar." : nMud + " mudanças para aplicar.") +
        (edicao.ini || edicao.fim ? " Novo tempo: " + Math.round(novaDur) + " s." : "") : "";
    }
  }

  for (const campo of ["gancho", "titulo", "post"]) {
    const entrada = $('[data-campo="' + campo + '"]', no);
    entrada.value = original[campo];
    entrada.disabled = !editavel;
    entrada.addEventListener("input", atualizar);
  }

  $('[data-acao="copiar"]', no).addEventListener("click", async () => {
    const texto = m.texto_post || [m.post, (m.hashtags || []).map((h) => "#" + h).join(" ")].join("\n\n");
    avisar(await copiar(texto) ? "Post copiado. É só colar na rede social." : "Não consegui copiar. Selecione o texto e copie à mão.");
  });

  // tempo
  $$("[data-tempo]", no).forEach((b) => {
    b.disabled = !editavel;
    b.addEventListener("click", () => {
      edicao[b.dataset.tempo] += Number(b.dataset.delta);
      atualizar();
    });
  });

  // layout
  const seg = $(".segmentos-layout", no);
  const grupo = "layout-" + d.id + "-" + m.n;
  LAYOUTS.forEach(([valor, nome]) => {
    const r = el("input", { type: "radio", name: grupo, value: valor, disabled: !editavel });
    r.checked = valor === edicao.layout;
    r.addEventListener("change", () => { edicao.layout = valor; atualizar(); });
    seg.append(el("label", {}, r, el("span", { text: nome })));
  });
  function marcarLayout(valor) {
    edicao.layout = valor;
    $$("input", seg).forEach((r) => { r.checked = r.value === valor; });
  }

  // caixa da câmera
  const quadro = $(".quadro", no);
  const img = $("img", quadro);
  const caixa = $(".caixa", quadro);
  const info = $(".camera-info", no);

  function mostrarCaixa() {
    const c = edicao.camera;
    if (!c || !img.naturalWidth) {
      caixa.hidden = true;
      info.textContent = c ? "" : "Sem caixa: a câmera é achada sozinha.";
      return;
    }
    const k = img.clientWidth / img.naturalWidth;
    Object.assign(caixa.style, { left: c[0] * k + "px", top: c[1] * k + "px", width: c[2] * k + "px", height: c[3] * k + "px" });
    caixa.hidden = false;
    info.textContent = "Caixa marcada: " + c[2] + " × " + c[3] + " pixels" + (edicao.cameraMudou ? " (nova)" : "") + ".";
  }

  if (m.quadro) {
    img.src = m.quadro;
    img.addEventListener("load", mostrarCaixa);
    // Acompanha o tamanho da imagem na tela (janela, coluna, fonte); desligado quando o cartão sai.
    if (typeof ResizeObserver === "function") {
      const obs = new ResizeObserver(() => mostrarCaixa());
      obs.observe(img);
      desmontes.set(no, () => obs.disconnect());
    }
  } else {
    img.remove();
    quadro.classList.add("sem-imagem");
    quadro.textContent = "A imagem do vídeo aparece aqui depois que o corte for montado.";
  }

  let inicio = null;
  function ponto(ev) {
    const r = img.getBoundingClientRect();
    return [Math.min(Math.max(ev.clientX - r.left, 0), r.width), Math.min(Math.max(ev.clientY - r.top, 0), r.height)];
  }
  if (m.quadro && editavel) {
    quadro.addEventListener("pointerdown", (ev) => {
      if (!img.naturalWidth) return;
      ev.preventDefault();
      quadro.setPointerCapture(ev.pointerId);
      inicio = ponto(ev);
      Object.assign(caixa.style, { left: inicio[0] + "px", top: inicio[1] + "px", width: "0px", height: "0px" });
      caixa.hidden = false;
    });
    quadro.addEventListener("pointermove", (ev) => {
      if (!inicio) return;
      const p = ponto(ev);
      Object.assign(caixa.style, {
        left: Math.min(inicio[0], p[0]) + "px", top: Math.min(inicio[1], p[1]) + "px",
        width: Math.abs(p[0] - inicio[0]) + "px", height: Math.abs(p[1] - inicio[1]) + "px",
      });
    });
    const soltar = (ev) => {
      if (!inicio) return;
      const p = ponto(ev);
      const k = img.naturalWidth / img.clientWidth;  // da imagem na tela para pixels do vídeo original
      const x = Math.min(inicio[0], p[0]), y = Math.min(inicio[1], p[1]);
      const w = Math.abs(p[0] - inicio[0]), h = Math.abs(p[1] - inicio[1]);
      inicio = null;
      if (w < 8 || h < 8) { mostrarCaixa(); return; }
      edicao.camera = [Math.round(x * k), Math.round(y * k), Math.round(w * k), Math.round(h * k)];
      edicao.cameraMudou = true;
      if (edicao.layout === "cheia" || edicao.layout === "centro") {
        marcarLayout("camera");
        avisar("Montagem trocada para câmera em cima, para usar a caixa.");
      }
      mostrarCaixa();
      atualizar();
    };
    quadro.addEventListener("pointerup", soltar);
    quadro.addEventListener("pointercancel", () => { inicio = null; mostrarCaixa(); });
  }
  const limpar = $('[data-acao="limpar-camera"]', no);
  limpar.disabled = !editavel;
  limpar.addEventListener("click", () => {
    edicao.camera = null;
    edicao.cameraMudou = (m.camera || null) !== null;
    mostrarCaixa();
    atualizar();
  });

  // arquivo
  if (m.nome) {
    $(".arquivo-linha", no).append("Arquivo: " + m.nome + " ",
      m.conferir ? el("a", { href: m.conferir, target: "_blank", rel: "noopener", text: "(ver a folha de conferência)" }) : "");
  }

  // regerar
  botaoRegerar.addEventListener("click", async () => {
    const mud = mudancas();
    botaoRegerar.disabled = true;
    no.classList.add("ocupado");
    status.className = "regerar-status";
    status.textContent = "Gerando a nova versão… pode levar um ou dois minutos.";
    try {
      const r = await api("POST", "/api/trabalhos/" + d.id + "/cortes/" + m.n, { mudancas: mud });
      const nome = (r.arquivo || "").split("/").pop();
      avisar("Nova versão pronta: " + nome);
      estado.detalhe = r.trabalho;
      estado.assinatura = assinaturaDe(r.trabalho);
      desenharRevisao(r.trabalho);
    } catch (e) {
      no.classList.remove("ocupado");
      status.className = "regerar-status ruim";
      status.textContent = e.message;
      botaoRegerar.disabled = false;
    }
  });

  atualizar();
  return no;
}

// ------------------------------------------------------------ estilo da legenda (global)

const CORES = [
  ["#FFD60A", "Amarelo"],
  ["#FF3D6E", "Rosa"],
  ["#3FD3A2", "Verde"],
  ["#4CC9F0", "Azul"],
  ["#FF8A00", "Laranja"],
  ["#FFFFFF", "Branco"],
];
const FRASE_PREVIA = ["ele", "não", "acreditou", "no", "que", "viu"];
const estilo = { salvo: null, atual: null };

function mesmoEstilo(a, b) { return JSON.stringify(a) === JSON.stringify(b); }

function montarCores() {
  const caixa = $("#cores");
  caixa.replaceChildren(...CORES.map(([hex, nome]) => el("label", { title: nome },
    el("input", { type: "radio", name: "cor", value: hex, "aria-label": nome,
                  onchange: () => { estilo.atual.cor_destaque = hex; desenharEstilo(); } }),
    el("span", { style: "--c:" + hex }))));
}

function desenharEstilo() {
  const e = estilo.atual;
  if (!e) return;
  const pronta = CORES.some(([hex]) => hex === e.cor_destaque);
  $$("#cores input").forEach((r) => { r.checked = r.value === e.cor_destaque; });
  $(".cor-livre").classList.toggle("escolhida", !pronta);
  $("#cor-livre").value = e.cor_destaque.toLowerCase();
  $("#tamanho").value = e.tamanho_legenda;
  $("#tamanho-valor").textContent = e.tamanho_legenda;
  $("#palavras").textContent = e.palavras_por_bloco;
  $("#maiusculas").checked = e.maiusculas;

  // prévia: o bloco com N palavras, a segunda "sendo dita"
  const bloco = FRASE_PREVIA.slice(0, e.palavras_por_bloco);
  const ativa = Math.min(1, bloco.length - 1);
  const p = $("#previa");
  p.style.setProperty("--destaque", e.cor_destaque);
  p.style.setProperty("--tam", Math.round(e.tamanho_legenda * 0.32) + "px");
  p.replaceChildren(...bloco.flatMap((w, i) => {
    const t = e.maiusculas ? w.toUpperCase() : w;
    return [i ? " " : "", i === ativa ? el("b", { text: t }) : t];
  }));
  const r = $("#estilo-resumo");
  r.style.setProperty("--destaque", e.cor_destaque);
  const pal = e.maiusculas ? ["ELE", "NÃO"] : ["ele", "não"];
  r.replaceChildren(pal[0] + " ", el("b", { text: pal[1] }));

  const mudou = !mesmoEstilo(e, estilo.salvo);
  $("#salvar-estilo").disabled = !mudou;
  const st = $("#estilo-status");
  if (mudou) {
    st.className = "regerar-status";
    st.textContent = "Mudanças ainda não salvas.";
    st.dataset.pendente = "1";
  } else if (st.dataset.pendente) {
    // voltou ao que está salvo: não há mais nada pendente
    st.textContent = "";
    delete st.dataset.pendente;
  }
}

async function carregarEstilo() {
  try {
    estilo.salvo = await api("GET", "/api/estilo");
    estilo.atual = { ...estilo.salvo };
    desenharEstilo();
  } catch (e) {
    $("#estilo-status").textContent = e.message;
  }
}

montarCores();
$("#cor-livre").addEventListener("input", (ev) => {
  if (!estilo.atual) return;
  estilo.atual.cor_destaque = ev.target.value.toUpperCase();
  desenharEstilo();
});
$("#tamanho").addEventListener("input", (ev) => {
  if (!estilo.atual) return;
  estilo.atual.tamanho_legenda = Number(ev.target.value);
  desenharEstilo();
});
$$("[data-palavras]").forEach((b) => b.addEventListener("click", () => {
  if (!estilo.atual) return;
  estilo.atual.palavras_por_bloco = Math.min(6, Math.max(1, estilo.atual.palavras_por_bloco + Number(b.dataset.palavras)));
  desenharEstilo();
}));
$("#maiusculas").addEventListener("change", (ev) => {
  if (!estilo.atual) return;
  estilo.atual.maiusculas = ev.target.checked;
  desenharEstilo();
});
$("#form-estilo").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const st = $("#estilo-status");
  $("#salvar-estilo").disabled = true;
  try {
    estilo.salvo = await api("PUT", "/api/estilo", estilo.atual);
    estilo.atual = { ...estilo.salvo };
    desenharEstilo();
    delete st.dataset.pendente;
    st.className = "regerar-status bom";
    st.textContent = "Salvo. Vale para os próximos cortes e para o que você regerar.";
  } catch (e) {
    st.className = "regerar-status ruim";
    st.textContent = e.message;
    delete st.dataset.pendente;
    $("#salvar-estilo").disabled = false;
  }
});

// ------------------------------------------------------------ laço

async function ciclo() {
  try {
    await atualizarLista();
    const aberto = estado.trabalhos.find((t) => t.id === estado.aberto);
    if (aberto && (RODANDO.includes(aberto.estado) || !estado.detalhe || estado.detalhe.estado !== aberto.estado)) {
      await atualizarDetalhe();
    }
  } catch (e) {
    console.error("Falha ao atualizar a página:", e);  // a próxima volta tenta de novo
  } finally {
    setTimeout(ciclo, 1500);
  }
}

verConfig();
carregarEstilo();
ciclo().then(() => {
  const pronto = estado.trabalhos.find((t) => t.estado === "pronto");
  if (pronto && !estado.aberto) abrir(pronto.id, false);
});
