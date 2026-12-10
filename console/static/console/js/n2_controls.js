const CORES_ESTADO = {"Ativo": "#16a34a", "Inativo": "#dc2626", "Falha": "#b91c1c", "Iniciando": "#d97706", "Parando": "#d97706", "Desconhecido": "#64748b"};
const ROTULO_ACAO = {start: "INICIAR", stop: "PARAR", restart: "REINICIAR"};
const CONSEQUENCIA = {
  start: "O serviço passa a aceitar conexões; nada muda se já estiver ativo.",
  stop: "O serviço fica FORA DO AR até alguém iniciá-lo de novo; conexões abertas caem.",
  restart: "O serviço fica indisponível por alguns segundos e volta sozinho; conexões abertas caem.",
};
function mapU(n) {
  n = n.toLowerCase();
  if (n.includes("apache")) return "apache2";
  if (n.includes("ftp")) return "vsftpd";
  if (n.includes("post")) return "postfix";
  if (n.includes("dove")) return "dovecot";
  if (n.includes("ssh")) return "ssh";
  return "";
}
function getCsrf() {
  return document.querySelector("form[action*='logout'] [name=csrfmiddlewaretoken]").value;
}
window.atualizarServicos = function(svcs) {
  const tb = document.getElementById("tabela-servicos");
  tb.innerHTML = "";
  svcs.forEach(s => {
    const u = mapU(s.nome), p = window.PERFIL_ATUAL;
    const cor = CORES_ESTADO[s.estado] || "#64748b";
    let b = "<small style='color:#64748b'>Somente leitura</small>";
    if (u && (p === "ADMIN" || p === "OPERADOR")) {
      b = `<button onclick="operarSvc('${u}','start')">Iniciar</button> <button onclick="operarSvc('${u}','restart')">Reiniciar</button>`;
      // O Apache hospeda o próprio console: parar pelo painel derrubaria o painel (bloqueado também no backend).
      b += u === "apache2"
        ? ` <small style="color:#64748b" title="O Apache hospeda o console; pare-o pelo console da VM.">Parar indisponível</small>`
        : ` <button onclick="operarSvc('${u}','stop')" style="color:#b91c1c">Parar</button>`;
      if (p === "ADMIN" && u !== "apache2") b += ` <button onclick="abrirCfg('${u}')">Config</button>`;
    }
    tb.innerHTML += `<tr><td><strong>${s.nome}</strong></td><td style="color:${cor}"><span aria-hidden="true">●</span> ${s.estado}</td><td>${s.porta}</td><td>${s.ultimo_teste}</td><td>${b}</td></tr>`;
  });
};
let svcCfgAtual = "";
async function operarSvc(s, a) {
  if (!confirm(`Servidor: 192.168.100.10\nServiço: ${s}\nAção: ${ROTULO_ACAO[a] || a.toUpperCase()}\nConsequência: ${CONSEQUENCIA[a] || "Altera o estado do serviço."}\nConfirmar?`)) return;
  const f = new FormData(); f.append("servico", s); f.append("acao", a);
  const r = await fetch("/api/servico/controlar/", {method: "POST", headers: {"X-CSRFToken": getCsrf()}, body: f});
  const d = await r.json();
  alert(d.sucesso ? `Tarefa ${d.tarefa_id.slice(0,8)}: ${d.estado}` : (d.erro || "Erro"));
  carregarDados();
}
async function abrirCfg(s) {
  svcCfgAtual = s;
  const r = await fetch(`/api/servico/configurar/?servico=${s}`);
  const d = await r.json();
  document.getElementById("cfgTitulo").innerText = "Configurar " + s;
  document.getElementById("cfgDesc").innerText = `${d.chave} (Atual: ${d.valor})`;
  document.getElementById("cfgValor").value = isNaN(d.valor) ? "" : d.valor;
  document.getElementById("btnRestCfg").style.display = d.tem_backup ? "inline-block" : "none";
  document.getElementById("modalCfg").style.display = "flex";
}
async function salvarCfg(m) {
  const f = new FormData(); f.append("servico", svcCfgAtual); f.append("modo", m); f.append("valor", document.getElementById("cfgValor").value);
  const r = await fetch("/api/servico/configurar/", {method: "POST", headers: {"X-CSRFToken": getCsrf()}, body: f});
  const d = await r.json();
  alert(d.sucesso ? d.mensagem : (d.erro || "Erro"));
  if (d.sucesso) { document.getElementById("modalCfg").style.display = "none"; carregarDados(); }
}
