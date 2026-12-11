// agente-vbox/agente.js
// Sprint 3 - Agente do Laboratório Virtual no host físico (Windows + VirtualBox 7.2).
// Mesmo padrão do console-agent (ADR-001/ADR-005): HTTP + JSON, token, lista permitida,
// VBoxManage chamado com argumentos separados (execFile, nunca shell).
//
// Escuta SOMENTE em 127.0.0.1:9101. O Debian chega aqui pela NAT do VirtualBox
// (10.0.2.2:9101 dentro da VM é o loopback do Windows), então a porta não fica
// exposta na rede física. Toda requisição precisa do cabeçalho X-Agent-Token.
//
// Rotas (todas POST com corpo JSON <= 10 kB):
//   /inventario  host (RAM/CPU medidos) + VMs do laboratório (prefixo LAB-, marcadas n2lab/projeto=N2LAB)
//   /catalogo    imagens base permitidas (catalogo.json)
//   /clonar      {base, nome, operacao_id, proprietario}         clone linkado; idempotente por operacao_id
//   /configurar  {uuid, vcpu, ram_mib, hostname, senha, perfil}  CPU, RAM, MAC novo, hostname/senha via DMI
//   /iniciar     {uuid}                                          headless
//   /estado      {uuid}
//   /desligar    {uuid, forcar}                                  ACPI e confirma o estado; forcar = poweroff
//   /excluir     {uuid, nome, proprietario}                      confere prefixo, marca, dono e UUID
//
// Uso:  node agente.js          (token em token.key, criado na primeira execução)

"use strict";
const http = require("http");
const os = require("os");
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const { execFile } = require("child_process");

const HOST = "127.0.0.1";
const PORTA = 9101;
const DIR = __dirname;
const VBOX = process.env.VBOXMANAGE || "C:\\Program Files\\Oracle\\VirtualBox\\VBoxManage.exe";
const ARQ_TOKEN = path.join(DIR, "token.key");
const ARQ_CATALOGO = path.join(DIR, "catalogo.json");
const ARQ_LOG = path.join(DIR, "agente.log");
// Diário de clonagens em andamento: gravado ANTES do clonevm. Se o agente cair durante a clonagem,
// o VBoxManage pode terminar sozinho e deixar um clone sem as marcas n2lab/*; no próximo início
// (ou inventário) o agente reconhece esse clone pelo nome + diário e aplica as marcas da operação,
// para o console adotá-lo pela operacao_id (T-VDI-03, seção 8.3.1 passo 9).
const ARQ_PENDENTES = path.join(DIR, "operacoes-pendentes.json");
const PENDENTE_EXPIRA_MS = 15 * 60 * 1000;
const PROJETO = "N2LAB";
const RE_NOME = /^LAB-[a-z0-9]{1,12}-[0-9]{1,3}$/;
const RE_HOST = /^lab-[a-z0-9]{1,12}-[0-9]{1,3}$/;
const RE_UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const RE_OPID = RE_UUID;
const RE_DONO = /^[a-z0-9]{1,12}$/;
const RE_SENHA = /^[A-Za-z0-9]{8,24}$/;
const VMS_PROTEGIDAS = new Set(["virtual-debian", "virtual-ubuntu"]);
const LIMITES = { vcpu: [1, 2], ram_mib: [192, 1024] };

// ------------------------------------------------------------------ token
if (!fs.existsSync(ARQ_TOKEN)) {
  fs.writeFileSync(ARQ_TOKEN, crypto.randomBytes(24).toString("hex") + "\n", { mode: 0o600 });
}
const TOKEN = fs.readFileSync(ARQ_TOKEN, "utf8").trim();

function log(msg) {
  const linha = `${new Date().toISOString()} ${msg}\n`;
  process.stdout.write(linha);
  try { fs.appendFileSync(ARQ_LOG, linha); } catch (_) { /* log é melhor esforço */ }
}

function catalogo() {
  try { return JSON.parse(fs.readFileSync(ARQ_CATALOGO, "utf8")); }
  catch (_) { return { imagens: [] }; }
}

// ------------------------------------------------------------------ VBoxManage
function vbox(args, timeoutMs = 60000) {
  return new Promise((resolve) => {
    execFile(VBOX, args, { timeout: timeoutMs, windowsHide: true, maxBuffer: 4 * 1024 * 1024 },
      (err, stdout, stderr) => {
        resolve({ ok: !err, codigo: err ? (err.code ?? -1) : 0, saida: String(stdout), erro: String(stderr || (err && err.message) || "").trim() });
      });
  });
}

function parseMachineReadable(txt) {
  const r = {};
  for (const linha of txt.split(/\r?\n/)) {
    const m = linha.match(/^"?([^"=]+)"?="?(.*?)"?$/);
    if (m) r[m[1]] = m[2];
  }
  return r;
}

async function infoVm(id) {
  const r = await vbox(["showvminfo", id, "--machinereadable"], 20000);
  if (!r.ok) return null;
  const i = parseMachineReadable(r.saida);
  const extra = {};
  const e = await vbox(["getextradata", id, "enumerate"], 20000);
  for (const l of e.saida.split(/\r?\n/)) {
    const m = l.match(/^Key: (n2lab\/[a-z_]+), Value: (.*)$/);
    if (m) extra[m[1].slice(6)] = m[2].trim();
  }
  const mac = (i.macaddress1 || "").toLowerCase().replace(/(..)(?!$)/g, "$1:");
  return {
    nome: i.name, uuid: i.UUID, estado: i.VMState, vcpu: Number(i.cpus), ram_mib: Number(i.memory),
    mac, rede: i.nic1 === "intnet" ? `intnet:${i.intnet1}` : i.nic1, marca: extra,
  };
}

async function listarVms() {
  const r = await vbox(["list", "vms"], 20000);
  const vms = [];
  for (const l of r.saida.split(/\r?\n/)) {
    const m = l.match(/^"(.*)" \{([0-9a-f-]{36})\}$/);
    if (m) vms.push({ nome: m[1], uuid: m[2] });
  }
  return vms;
}

async function vmsDoLab() {
  const todas = await listarVms();
  const out = [];
  for (const v of todas) {
    if (!v.nome.startsWith("LAB-")) continue;
    const i = await infoVm(v.uuid);
    if (i && i.marca.projeto === PROJETO) out.push(i);
  }
  return out;
}

async function vmDoLabPorUuid(uuid) {
  if (!RE_UUID.test(uuid || "")) throw erro(400, "UUID inválido.");
  const i = await infoVm(uuid);
  if (!i) throw erro(404, "VM não encontrada no host.");
  if (!RE_NOME.test(i.nome) || i.marca.projeto !== PROJETO || VMS_PROTEGIDAS.has(i.nome))
    throw erro(403, "A VM não pertence ao laboratório do projeto (prefixo LAB- e marca N2LAB).");
  return i;
}

function erro(status, msg) { const e = new Error(msg); e.status = status; return e; }

// ------------------------------------------------------------------ medição do host
let cpuAnterior = os.cpus();
let cpuPct = null;
setInterval(() => {
  const agora = os.cpus();
  let ocioso = 0, total = 0;
  agora.forEach((c, k) => {
    const a = cpuAnterior[k].times, b = c.times;
    const t = (b.user - a.user) + (b.nice - a.nice) + (b.sys - a.sys) + (b.idle - a.idle) + (b.irq - a.irq);
    total += t; ocioso += b.idle - a.idle;
  });
  cpuPct = total > 0 ? Math.round(100 * (1 - ocioso / total)) : null;
  cpuAnterior = agora;
}, 5000).unref();

function medirHost() {
  return {
    ram_total_mib: Math.round(os.totalmem() / 1048576),
    ram_disponivel_mib: Math.round(os.freemem() / 1048576),
    cpu_logicas: os.cpus().length,
    cpu_uso_pct: cpuPct,
    medido_em: new Date().toISOString(),
    intervalo_s: 5,
    origem: "os.totalmem/os.freemem (GlobalMemoryStatusEx) e os.cpus() no host Windows",
  };
}

const metricasConfiguradas = new Set();
// Uso medido de cada VM em execução (processo da VM no host, sem precisar de Guest Additions)
async function medirVms(vms) {
  const ligadas = vms.filter((v) => v.estado === "running");
  if (!ligadas.length) return {};
  // A coleta começa no "setup" e só tem amostra depois de um período (5 s): configura uma vez por VM.
  for (const v of ligadas.filter((x) => !metricasConfiguradas.has(x.uuid))) {
    await vbox(["metrics", "setup", "--period", "5", "--samples", "1", v.nome], 15000);
    metricasConfiguradas.add(v.uuid);
  }
  const q = await vbox(["metrics", "query", "*", "CPU/Load/User,RAM/Usage/Used"], 15000);
  const r = {};
  for (const l of q.saida.split(/\r?\n/)) {
    const m = l.match(/^(\S+)\s+(CPU\/Load\/User|RAM\/Usage\/Used)\s+(.+)$/);
    if (!m) continue;
    const vm = ligadas.find((v) => v.nome === m[1] || v.uuid === m[1]);
    if (!vm) continue;
    r[vm.uuid] = r[vm.uuid] || {};
    if (m[2].startsWith("CPU")) r[vm.uuid].cpu_pct = parseFloat(m[3]);
    else r[vm.uuid].ram_usada_mib = Math.round(parseFloat(m[3]) / 1024);
  }
  return r;
}

// ------------------------------------------------------------------ diário de clonagens
function lerPendentes() {
  try { return JSON.parse(fs.readFileSync(ARQ_PENDENTES, "utf8")); } catch (_) { return {}; }
}
function gravarPendentes(p) {
  fs.writeFileSync(ARQ_PENDENTES, JSON.stringify(p, null, 2));
}
function registrarPendente(nome, marcas) {
  const p = lerPendentes(); p[nome] = { ...marcas, registrado_em: Date.now() }; gravarPendentes(p);
}
function removerPendente(nome) {
  const p = lerPendentes(); if (p[nome]) { delete p[nome]; gravarPendentes(p); }
}

async function aplicarMarcas(id, marcas) {
  for (const [k, v] of Object.entries(marcas)) await vbox(["setextradata", id, `n2lab/${k}`, v], 15000);
}

// Clones que terminaram depois de uma queda do agente: aplica as marcas guardadas no diário.
// Só toca VMs LAB-* com o nome exato do diário e sem operacao_id (nunca a base nem outras VMs).
let adotando = false;
async function adotarPendentes() {
  if (adotando) return [];
  adotando = true;
  const adotadas = [];
  try {
    const p = lerPendentes();
    const nomes = Object.keys(p);
    if (!nomes.length) return adotadas;
    const todas = await listarVms();
    for (const nome of nomes) {
      const e = p[nome];
      const vm = todas.find((v) => v.nome === nome);
      if (!vm) {
        if (Date.now() - (e.registrado_em || 0) > PENDENTE_EXPIRA_MS) { delete p[nome]; log(`PENDENTE expirado ${nome} op=${e.operacao_id} (clone não existe)`); }
        continue;
      }
      if (!RE_NOME.test(nome) || VMS_PROTEGIDAS.has(nome)) { delete p[nome]; continue; }
      const i = await infoVm(vm.uuid);
      if (i && !i.marca.operacao_id) {   // sem operacao_id: as marcas não terminaram (o agente caiu no meio)
        const { registrado_em, ...marcas } = e;
        await aplicarMarcas(vm.uuid, { ...marcas, adotada_em: new Date().toISOString() });
        log(`ADOTAR ${nome} uuid=${vm.uuid} op=${e.operacao_id} (clone terminado sem o agente)`);
        adotadas.push({ nome, uuid: vm.uuid, operacao_id: e.operacao_id });
      }
      delete p[nome];
    }
    gravarPendentes(p);
  } finally {
    adotando = false;
  }
  return adotadas;
}

// ------------------------------------------------------------------ operações
async function opInventario() {
  const adotadas = await adotarPendentes();
  const vms = await vmsDoLab();
  const medidas = await medirVms(vms);
  vms.forEach((v) => { v.medido = medidas[v.uuid] || null; });
  const todas = await listarVms();
  const ligadas = (await vbox(["list", "runningvms"], 15000)).saida;
  const outras = todas.filter((v) => !v.nome.startsWith("LAB-") && !v.nome.startsWith("BASE-"))
    .map((v) => ({ nome: v.nome, ligada: ligadas.includes(v.uuid) }));
  return { sucesso: true, host: medirHost(), instancias: vms, outras_vms: outras, adotadas };
}

async function opClonar(d) {
  const cat = catalogo();
  const img = (cat.imagens || []).find((i) => i.id === d.base);
  if (!img) throw erro(400, "Imagem base fora do catálogo.");
  if (!RE_NOME.test(d.nome || "")) throw erro(400, "Nome deve seguir LAB-<usuario>-<n>.");
  if (!RE_OPID.test(d.operacao_id || "")) throw erro(400, "operacao_id inválido.");
  if (!RE_DONO.test(d.proprietario || "")) throw erro(400, "Proprietário inválido.");

  await adotarPendentes();   // um clone desta operação pode ter terminado com o agente fora do ar
  // Idempotência: mesma operação devolve a VM já criada; nome ocupado por outra operação é conflito.
  const existentes = await listarVms();
  const mesmoNome = existentes.find((v) => v.nome === d.nome);
  if (mesmoNome) {
    const i = await infoVm(mesmoNome.uuid);
    if (i && i.marca.operacao_id === d.operacao_id) return { sucesso: true, repetida: true, mensagem: "Clone já existia para esta operação.", vm: i };
    throw erro(409, `Já existe uma VM chamada ${d.nome} de outra operação.`);
  }
  const base = await infoVm(img.vm);
  if (!base) throw erro(500, `VM base ${img.vm} não encontrada no host.`);
  if (base.estado !== "poweroff" && base.estado !== "saved" && base.estado !== "aborted")
    throw erro(409, "A VM base precisa estar desligada.");

  const marcas = { projeto: PROJETO, proprietario: d.proprietario, operacao_id: d.operacao_id, imagem: img.id, criada_em: new Date().toISOString() };
  registrarPendente(d.nome, marcas);
  const c = await vbox(["clonevm", img.vm, "--snapshot", img.snapshot, "--options", "link",
    "--name", d.nome, "--groups", "/N2-Laboratorio", "--register"], 120000);
  if (!c.ok) {
    if (!(await listarVms()).some((v) => v.nome === d.nome)) removerPendente(d.nome);
    throw erro(500, "clonevm falhou: " + c.erro.slice(0, 300));
  }
  await aplicarMarcas(d.nome, marcas);
  removerPendente(d.nome);
  const i = await infoVm(d.nome);
  log(`CLONAR ${d.nome} uuid=${i && i.uuid} dono=${d.proprietario} op=${d.operacao_id}`);
  return { sucesso: true, mensagem: `Clone linkado ${d.nome} criado a partir de ${img.id}.`, vm: i };
}

async function opConfigurar(d) {
  const vm = await vmDoLabPorUuid(d.uuid);
  const vcpu = Number(d.vcpu), ram = Number(d.ram_mib);
  if (!Number.isInteger(vcpu) || vcpu < LIMITES.vcpu[0] || vcpu > LIMITES.vcpu[1]) throw erro(400, "vcpu fora da faixa (1-2).");
  if (!Number.isInteger(ram) || ram < LIMITES.ram_mib[0] || ram > LIMITES.ram_mib[1]) throw erro(400, "ram_mib fora da faixa (192-1024).");
  if (!RE_HOST.test(d.hostname || "")) throw erro(400, "hostname inválido.");
  if (!RE_SENHA.test(d.senha || "")) throw erro(400, "senha inválida.");
  if (vm.estado !== "poweroff") throw erro(409, "Só é possível configurar com a VM desligada.");
  const m = await vbox(["modifyvm", vm.uuid, "--cpus", String(vcpu), "--memory", String(ram),
    "--macaddress1", "auto", "--nic1", "intnet", "--intnet1", "lab", "--audio-enabled", "off",
    "--usb-ohci", "off", "--clipboard-mode", "disabled", "--drag-and-drop", "disabled"], 30000);
  if (!m.ok) throw erro(500, "modifyvm falhou: " + m.erro.slice(0, 300));
  // A base lê estes campos DMI no boot (serviço n2lab-identidade): hostname e senha do usuário aluno.
  // Os campos *Serial só são legíveis pelo root dentro da VM.
  const dmi = "VBoxInternal/Devices/pcbios/0/Config/";
  await vbox(["setextradata", vm.uuid, dmi + "DmiSystemSerial", d.hostname], 15000);
  await vbox(["setextradata", vm.uuid, dmi + "DmiBoardSerial", d.senha], 15000);
  await vbox(["setextradata", vm.uuid, "n2lab/perfil", String(d.perfil || "")], 15000);
  const i = await infoVm(vm.uuid);
  log(`CONFIGURAR ${i.nome} vcpu=${i.vcpu} ram=${i.ram_mib} mac=${i.mac}`);
  return { sucesso: i.vcpu === vcpu && i.ram_mib === ram, mensagem: `Perfil aplicado: ${vcpu} vCPU, ${ram} MiB, MAC ${i.mac}.`, vm: i };
}

async function esperarEstado(uuid, alvos, segundos) {
  for (let k = 0; k < segundos; k++) {
    const i = await infoVm(uuid);
    if (i && alvos.includes(i.estado)) return i;
    await new Promise((r) => setTimeout(r, 1000));
  }
  return infoVm(uuid);
}

async function opIniciar(d) {
  const vm = await vmDoLabPorUuid(d.uuid);
  if (vm.estado === "running") return { sucesso: true, repetida: true, mensagem: "A VM já estava ligada.", vm };
  const r = await vbox(["startvm", vm.uuid, "--type", "headless"], 90000);
  if (!r.ok) throw erro(500, "startvm falhou: " + r.erro.slice(0, 300));
  const i = await esperarEstado(vm.uuid, ["running"], 20);
  log(`INICIAR ${vm.nome} estado=${i && i.estado}`);
  return { sucesso: !!i && i.estado === "running", mensagem: `VM ${vm.nome} iniciada (headless).`, vm: i };
}

async function opEstado(d) {
  const vm = await vmDoLabPorUuid(d.uuid);
  return { sucesso: true, vm };
}

async function opDesligar(d) {
  const vm = await vmDoLabPorUuid(d.uuid);
  if (vm.estado === "poweroff" || vm.estado === "aborted") return { sucesso: true, repetida: true, mensagem: "A VM já estava desligada.", vm };
  if (d.forcar === true || d.forcar === "1") {
    await vbox(["controlvm", vm.uuid, "poweroff"], 30000);
  } else {
    await vbox(["controlvm", vm.uuid, "acpipowerbutton"], 15000);
  }
  const i = await esperarEstado(vm.uuid, ["poweroff", "aborted"], d.forcar ? 15 : 45);
  const ok = !!i && (i.estado === "poweroff" || i.estado === "aborted");
  log(`DESLIGAR ${vm.nome} forcar=${!!d.forcar} estado=${i && i.estado}`);
  return { sucesso: ok, mensagem: ok ? `VM ${vm.nome} desligada.` : `A VM não desligou pelo ACPI (estado ${i && i.estado}). Use desligamento forçado.`, vm: i };
}

async function opExcluir(d) {
  const vm = await vmDoLabPorUuid(d.uuid);
  if (vm.nome !== d.nome) throw erro(409, "Nome não confere com o UUID.");
  if (vm.marca.proprietario !== d.proprietario) throw erro(403, "Proprietário não confere.");
  if (vm.estado === "running" || vm.estado === "paused" || vm.estado === "stuck") {
    await vbox(["controlvm", vm.uuid, "poweroff"], 30000);
    await esperarEstado(vm.uuid, ["poweroff", "aborted"], 15);
  }
  const r = await vbox(["unregistervm", vm.uuid, "--delete"], 120000);
  if (!r.ok) throw erro(500, "unregistervm falhou: " + r.erro.slice(0, 300));
  const ainda = (await listarVms()).some((v) => v.uuid === vm.uuid);
  log(`EXCLUIR ${vm.nome} uuid=${vm.uuid} removida=${!ainda}`);
  return { sucesso: !ainda, mensagem: `VM ${vm.nome} e seu disco diferencial removidos.`, uuid: vm.uuid };
}

const ROTAS = {
  "/inventario": { fn: opInventario, escrita: false },
  "/catalogo": { fn: async () => ({ sucesso: true, ...catalogo() }), escrita: false },
  "/clonar": { fn: opClonar, escrita: true },
  "/configurar": { fn: opConfigurar, escrita: true },
  "/iniciar": { fn: opIniciar, escrita: true },
  "/estado": { fn: opEstado, escrita: false },
  "/desligar": { fn: opDesligar, escrita: true },
  "/excluir": { fn: opExcluir, escrita: true },
};

// Operações de escrita em fila (uma por vez), como o 409 do console.
let fila = Promise.resolve();
function emFila(fn) { const p = fila.then(fn, fn); fila = p.catch(() => {}); return p; }

// ------------------------------------------------------------------ HTTP
function responder(res, status, obj) {
  const corpo = JSON.stringify(obj);
  res.writeHead(status, { "Content-Type": "application/json; charset=utf-8", "Content-Length": Buffer.byteLength(corpo) });
  res.end(corpo);
}

function tokenOk(recebido) {
  const a = Buffer.from(String(recebido || "")), b = Buffer.from(TOKEN);
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}

const servidor = http.createServer((req, res) => {
  const origem = req.socket.remoteAddress;
  if (origem !== "127.0.0.1" && origem !== "::ffff:127.0.0.1") return responder(res, 403, { sucesso: false, erro: "Origem não permitida." });
  if (!tokenOk(req.headers["x-agent-token"])) { log(`NEGADO token inválido ${req.url}`); return responder(res, 401, { sucesso: false, erro: "Token inválido." }); }
  const rota = ROTAS[req.url];
  if (!rota) return responder(res, 404, { sucesso: false, erro: "Rota inexistente." });
  if (req.method !== "POST") return responder(res, 405, { sucesso: false, erro: "Use POST." });
  let tam = 0; const partes = [];
  req.on("data", (c) => { tam += c.length; if (tam > 10240) { responder(res, 413, { sucesso: false, erro: "Corpo maior que 10 kB." }); req.destroy(); } else partes.push(c); });
  req.on("end", async () => {
    if (tam > 10240) return;
    let dados = {};
    try { dados = partes.length ? JSON.parse(Buffer.concat(partes).toString("utf8")) : {}; }
    catch (_) { return responder(res, 400, { sucesso: false, erro: "JSON inválido." }); }
    if (typeof dados !== "object" || dados === null || Array.isArray(dados)) return responder(res, 400, { sucesso: false, erro: "JSON deve ser um objeto." });
    try {
      const r = rota.escrita ? await emFila(() => rota.fn(dados)) : await rota.fn(dados);
      responder(res, r.sucesso ? 200 : 500, r);
    } catch (e) {
      log(`ERRO ${req.url} ${e.message}`);
      responder(res, e.status || 500, { sucesso: false, erro: e.message });
    }
  });
});

servidor.listen(PORTA, HOST, () => {
  log(`agente-vbox ouvindo em http://${HOST}:${PORTA} (VBoxManage: ${VBOX})`);
  // Ao subir depois de uma queda, marca os clones que terminaram enquanto o agente estava fora.
  adotarPendentes().catch((e) => log(`ERRO adotarPendentes ${e.message}`));
});
