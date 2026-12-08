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
    const ok = s.estado === "Ativo", u = mapU(s.nome), p = window.PERFIL_ATUAL;
    let b = "<small style='color:#64748b'>Somente leitura</small>";
    if (u && (p === "ADMIN" || p === "OPERADOR")) {
      b = `<button onclick="operarSvc('${u}','start')">Iniciar</button> <button onclick="operarSvc('${u}','restart')">Reiniciar</button> <button onclick="operarSvc('${u}','stop')" style="color:#b91c1c">Parar</button>`;
      if (p === "ADMIN" && u !== "apache2") b += ` <button onclick="abrirCfg('${u}')">Config</button>`;
    }
    tb.innerHTML += `<tr><td><strong>${s.nome}</strong></td><td style="color:${ok?'#16a34a':'#dc2626'}">${s.estado}</td><td>${s.porta}</td><td>${s.ultimo_teste}</td><td>${b}</td></tr>`;
  });
};
let svcCfgAtual = "";
async function operarSvc(s, a) {
  if (!confirm(`Servidor: 192.168.100.10\nServiço: ${s}\nAção: ${a.toUpperCase()}\nConsequência: Alterará a disponibilidade imediata do serviço.\nConfirmar?`)) return;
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
