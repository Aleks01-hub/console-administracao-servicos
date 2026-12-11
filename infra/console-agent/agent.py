# /opt/console-agent/agent.py
# Agente local do Console N2 (root, escuta só em 127.0.0.1:9001).
# Recebe JSON autenticado por X-Agent-Token e executa SOMENTE operações de
# listas permitidas, com argumentos separados (sem shell).
#   /service  -> start/stop/restart/status dos serviços permitidos
#   /config   -> ler/aplicar/restaurar UMA chave validada por serviço
#   /dns      -> adaptador BIND 9  (redes.py)
#   /dhcp     -> adaptador Kea     (redes.py)
#   /hostname -> alteração validada do hostname (hostname_agente.py)
#   /lb       -> balanceamento adaptativo HAProxy (balanceador.py)

import hmac
import json
import os
import re
import shutil
import subprocess
import sys
import time
from http.server import HTTPServer, BaseHTTPRequestHandler

sys.path.insert(0, "/opt/console-agent")
import redes  # noqa: E402
import hostname_agente  # noqa: E402  (P-06)
import balanceador  # noqa: E402  (Sprint 4)

TOKEN = open("/opt/console-agent/token.key").read().strip()
SERVICOS_PERMITIDOS = {"apache2", "vsftpd", "postfix", "dovecot", "ssh", "named", "kea-dhcp4-server", "haproxy", "lb-adaptativo"}
ACOES_PERMITIDAS = {"start", "stop", "restart", "status"}
CONFIG_MAP = {
    "vsftpd": {"arquivo": "/etc/vsftpd.conf", "chave": "max_clients", "sep": "=", "min": 1, "max": 200,
               "validar": None},
    "postfix": {"arquivo": "/etc/postfix/main.cf", "chave": "message_size_limit", "sep": " = ", "min": 1048576,
                "max": 104857600, "validar": ["postfix", "check"]},
    "dovecot": {"arquivo": "/etc/dovecot/conf.d/20-imap.conf", "chave": "mail_max_userip_connections", "sep": " = ",
                "min": 1, "max": 100, "validar": ["doveconf", "-n"]},
    "ssh": {"arquivo": "/etc/ssh/sshd_config", "chave": "MaxAuthTries", "sep": " ", "min": 1, "max": 10,
            "validar": ["sshd", "-t"], "inserir_no_topo": True},
}
BACKUP_SUFIXO = ".console-n2.bak"

# Autorização também no executor: ver autorizacao.py (matriz da seção 7 reaplicada no agente).
from autorizacao import autorizar  # noqa: E402


def run(args, timeout=20):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                           env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"})
        return p.returncode, (p.stdout + p.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    except FileNotFoundError:
        return 127, f"comando não encontrado: {args[0]}"


def estado(servico):
    return run(["systemctl", "is-active", servico])[1] or "unknown"


# ------------------------------------------------------------- /service
def tratar_service(p):
    s, a = str(p.get("servico", "")).strip(), str(p.get("acao", "")).strip()
    if s not in SERVICOS_PERMITIDOS:
        return 400, {"sucesso": False, "erro": "Serviço não permitido."}
    if a not in ACOES_PERMITIDAS:
        return 400, {"sucesso": False, "erro": "Ação não permitida."}
    if a == "status":
        return 200, {"sucesso": True, "servico": s, "estado": estado(s)}
    rc, out = run(["systemctl", a, s], timeout=30)
    if rc == 124:
        return 504, {"sucesso": False, "timeout": True, "erro": "Timeout: resultado desconhecido; reconsulte o estado."}
    time.sleep(1)
    e = estado(s)  # verificação posterior: só há sucesso se o estado confirmar
    esperado = "inactive" if a == "stop" else "active"
    if rc == 0 and e == esperado:
        return 200, {"sucesso": True, "servico": s, "estado": e}
    return 500, {"sucesso": False, "servico": s, "estado": e, "erro": f"Ação {a} não confirmada (estado: {e}). {out[:300]}"}


# -------------------------------------------------------------- /config
def _regex(chave):
    return re.compile(rf"^\s*#?\s*{re.escape(chave)}\s*(=|\s)\s*(.*)$")


def _limite(cfg, linhas):
    """No sshd_config, só vale a parte global (antes do primeiro bloco Match)."""
    if cfg.get("inserir_no_topo"):
        for i, l in enumerate(linhas):
            if re.match(r"^\s*Match\s", l, re.I):
                return i
    return len(linhas)


def ler_valor(cfg):
    ativo = None
    with open(cfg["arquivo"]) as f:
        linhas = f.readlines()
    for linha in linhas[:_limite(cfg, linhas)]:
        m = _regex(cfg["chave"]).match(linha)
        if m and not linha.lstrip().startswith("#"):
            ativo = m.group(2).strip()
            if cfg.get("inserir_no_topo"):
                break  # sshd usa o primeiro valor encontrado
    return ativo


def gravar_valor(cfg, valor):
    with open(cfg["arquivo"]) as f:
        linhas = f.readlines()
    nova = f"{cfg['chave']}{cfg['sep']}{valor}\n"
    lim = _limite(cfg, linhas)
    ativos = [i for i, l in enumerate(linhas[:lim]) if _regex(cfg["chave"]).match(l) and not l.lstrip().startswith("#")]
    comentados = [i for i, l in enumerate(linhas[:lim]) if _regex(cfg["chave"]).match(l) and l.lstrip().startswith("#")]
    if ativos:
        linhas[ativos[0]] = nova
    elif cfg.get("inserir_no_topo"):
        linhas.insert(0, nova)
    elif comentados:
        linhas[comentados[0]] = nova
    else:
        linhas.append(("\n" if linhas and not linhas[-1].endswith("\n") else "") + nova)
    tmp = cfg["arquivo"] + ".tmp-console"
    with open(tmp, "w") as f:
        f.writelines(linhas)
    st = os.stat(cfg["arquivo"])
    os.chown(tmp, st.st_uid, st.st_gid)
    os.chmod(tmp, st.st_mode & 0o7777)
    os.replace(tmp, cfg["arquivo"])


def validar_e_reiniciar(servico, cfg):
    if cfg["validar"]:
        rc, out = run(cfg["validar"])
        if rc != 0:
            return False, f"Validação recusou: {out[:300]}"
    run(["systemctl", "restart", servico], timeout=30)
    time.sleep(1)
    e = estado(servico)
    return e == "active", f"estado após restart: {e}"


def tratar_config(p):
    s = str(p.get("servico", "")).strip()
    modo = str(p.get("modo", "ler")).strip().lower()
    cfg = CONFIG_MAP.get(s)
    if not cfg:
        return 400, {"sucesso": False, "erro": "Serviço sem configuração autorizada."}
    bak = cfg["arquivo"] + BACKUP_SUFIXO
    if modo == "ler":
        return 200, {"sucesso": True, "servico": s, "chave": cfg["chave"], "valor": ler_valor(cfg) or "não definido",
                     "min": cfg["min"], "max": cfg["max"], "tem_backup": os.path.exists(bak)}
    if modo in ("aplicar", "salvar"):
        try:
            v = int(str(p.get("valor", "")).strip())
        except ValueError:
            return 400, {"sucesso": False, "erro": "Valor deve ser inteiro."}
        if not cfg["min"] <= v <= cfg["max"]:
            return 400, {"sucesso": False, "erro": f"Valor fora da faixa {cfg['min']}–{cfg['max']}."}
        anterior = ler_valor(cfg)
        shutil.copy2(cfg["arquivo"], bak)  # cópia da versão válida anterior
        gravar_valor(cfg, v)
        ok, info = validar_e_reiniciar(s, cfg)
        if not ok:
            shutil.copy2(bak, cfg["arquivo"])
            validar_e_reiniciar(s, cfg)
            return 422, {"sucesso": False, "erro": f"Alteração recusada e revertida ({info})."}
        return 200, {"sucesso": True, "mensagem": f"{cfg['chave']}: {anterior} -> {v} ({info}).", "tem_backup": True}
    if modo in ("restaurar", "rollback"):
        if not os.path.exists(bak):
            return 404, {"sucesso": False, "erro": "Não há cópia anterior para restaurar."}
        atual = cfg["arquivo"] + ".antes-restauracao"
        shutil.copy2(cfg["arquivo"], atual)
        shutil.copy2(bak, cfg["arquivo"])
        ok, info = validar_e_reiniciar(s, cfg)
        if not ok:
            shutil.copy2(atual, cfg["arquivo"])
            validar_e_reiniciar(s, cfg)
            return 422, {"sucesso": False, "erro": f"Restauração falhou e foi desfeita ({info})."}
        return 200, {"sucesso": True, "mensagem": f"Configuração anterior restaurada: {cfg['chave']}={ler_valor(cfg)} ({info})."}
    return 400, {"sucesso": False, "erro": "Modo não permitido."}


# ------------------------------------------------------------- servidor
class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _resp(self, code, payload):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())

    def do_GET(self):
        self._resp(405, {"sucesso": False, "erro": "Use POST."})

    def do_POST(self):
        if not hmac.compare_digest(self.headers.get("X-Agent-Token", ""), TOKEN):
            return self._resp(401, {"sucesso": False, "erro": "Token inválido."})
        n = int(self.headers.get("Content-Length") or 0)
        if n > 10000:
            return self._resp(413, {"sucesso": False, "erro": "Requisição grande demais."})
        try:
            p = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._resp(400, {"sucesso": False, "erro": "JSON inválido."})
        usuario = self.headers.get("X-Console-Usuario", "-")[:150]
        perfil = self.headers.get("X-Console-Perfil", "LEITOR").strip().upper()
        recusa = autorizar(self.path, p, perfil)
        if recusa:
            sys.stderr.write(f"NEGADO usuario={usuario} perfil={perfil} rota={self.path}: {recusa}\n")
            return self._resp(403, {"sucesso": False, "erro": recusa, "negado_pelo_agente": True})
        try:
            if self.path == "/service":
                code, d = tratar_service(p)
            elif self.path == "/config":
                code, d = tratar_config(p)
            elif self.path == "/lb":
                code, d = balanceador.tratar(p)
            elif self.path == "/hostname":
                code, d = hostname_agente.tratar(p)
            elif self.path in ("/dns", "/dhcp"):
                code, d = redes.tratar(self.path, p)
            else:
                code, d = 404, {"sucesso": False, "erro": "Rota inexistente."}
        except Exception as e:  # nunca devolve traceback
            code, d = 500, {"sucesso": False, "erro": f"Falha interna do agente: {type(e).__name__}"}
        self._resp(code, d)



# ---- O Apache hospeda o console (HTTPS). Parar o apache2 pelo painel derrubaria o próprio painel,
# e o religamento automático de 90 s (systemd-run) falhou no teste de 2026-12-04. Por isso o agente
# recusa "stop" do apache2; iniciar e reiniciar continuam permitidos. Contingência: console da VM.
_tratar_service_original = tratar_service
def tratar_service(p):
    if str(p.get("servico", "")).strip() == "apache2" and str(p.get("acao", "")).strip() == "stop":
        return 409, {"sucesso": False,
                     "erro": "O Apache hospeda o console e não pode ser parado pelo painel. "
                             "Use Reiniciar ou, se precisar pará-lo, o console da VM."}
    return _tratar_service_original(p)
# ---- fim Sprint 2.5 ----

if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 9001), Handler).serve_forever()
