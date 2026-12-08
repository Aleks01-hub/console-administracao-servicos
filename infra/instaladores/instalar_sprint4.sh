#!/bin/bash
# Sprint 4 do Projeto Final N2 - Incremento 4, Opção 11: Balanceamento adaptativo (HAProxy).
# Instala 3 backends leves (web1-3 em 127.0.0.1:8081-8083), o HAProxy (entrada :8088 com health check),
# o controlador lb-adaptativo (mede latência e ajusta pesos pelo socket de runtime), a rota /lb no
# agente e a tela /lb/ no console, com auditoria.
# Uso no Debian:  sudo bash instalar_sprint4.sh
# Faz backup de tudo antes de alterar. Pode ser rodado de novo sem estragar o que já foi feito.
[ "$(id -u)" -eq 0 ] || { echo "Rode com: sudo bash $0"; exit 1; }
SRC=/root/sprint4-arquivos
echo "Extraindo arquivos em $SRC..."
mkdir -p "$SRC/lab" "$SRC/ctl" "$SRC/agente" "$SRC/django/templates" "$SRC/infra" "$SRC/ubuntu"
cat > "$SRC/lab/backend.py" <<'__FIM_ARQUIVO__'
#!/usr/bin/env python3
# /opt/lb-lab/backend.py
# Sprint 4 - Backend HTTP leve do laboratório de balanceamento (um processo por instância).
# Uso: backend.py web1|web2|web3  (porta 8081, 8082, 8083; escuta só em 127.0.0.1).
# Falhas controladas para o experimento vêm de /var/lib/lb-lab/falhas.json
# (gravado SOMENTE pelo agente do console):  {"web2": {"atraso_ms": 400, "erros_pct": 0}}
#   GET /        -> página da aplicação (sofre atraso/erro injetado)
#   GET /health  -> verificação de vida do HAProxy (não sofre atraso: lento != morto)
import json
import os
import random
import socket
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORTAS = {"web1": 8081, "web2": 8082, "web3": 8083}
FALHAS = "/var/lib/lb-lab/falhas.json"
NOME = sys.argv[1] if len(sys.argv) > 1 else ""
if NOME not in PORTAS:
    sys.exit("uso: backend.py web1|web2|web3")

_cache = {"mtime": None, "dados": {}}


def falha_atual():
    """Lê o arquivo de falhas só quando ele muda (barato a cada requisição)."""
    try:
        m = os.stat(FALHAS).st_mtime
        if m != _cache["mtime"]:
            with open(FALHAS) as f:
                _cache["dados"] = json.load(f).get(NOME, {})
            _cache["mtime"] = m
    except (OSError, ValueError):
        _cache["dados"] = {}
    d = _cache["dados"]
    return max(0, min(int(d.get("atraso_ms", 0)), 3000)), max(0, min(int(d.get("erros_pct", 0)), 100))


class Handler(BaseHTTPRequestHandler):
    server_version = "lb-lab/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _enviar(self, codigo, texto):
        corpo = texto.encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("X-Backend", NOME)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        if self.path.startswith("/health"):
            return self._enviar(200, "ok\n")
        atraso, erros = falha_atual()
        t0 = time.monotonic()
        if atraso:
            time.sleep(atraso / 1000)
        if erros and random.randint(1, 100) <= erros:
            return self._enviar(500, f"{NOME}: erro injetado pelo experimento\n")
        ms = (time.monotonic() - t0) * 1000
        self._enviar(200, f"Atendido por {NOME} ({socket.gethostname()}:{PORTAS[NOME]}) em {ms:.0f} ms\n")


class Servidor(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


if __name__ == "__main__":
    Servidor(("127.0.0.1", PORTAS[NOME]), Handler).serve_forever()
__FIM_ARQUIVO__
cat > "$SRC/lab/lb-backend@.service" <<'__FIM_ARQUIVO__'
[Unit]
Description=Sprint 4 - backend HTTP do laboratorio de balanceamento (%i)
After=network.target

[Service]
ExecStart=/usr/bin/python3 /opt/lb-lab/backend.py %i
DynamicUser=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
NoNewPrivileges=yes
ReadOnlyPaths=/var/lib/lb-lab
MemoryMax=48M
Restart=on-failure
RestartSec=2

[Install]
WantedBy=multi-user.target
__FIM_ARQUIVO__
cat > "$SRC/ctl/controlador.py" <<'__FIM_ARQUIVO__'
#!/usr/bin/env python3
# /opt/lb-adaptativo/controlador.py
# Sprint 4 - Controlador de balanceamento adaptativo (Opção 11).
# Roda como usuário técnico lbctl (grupo haproxy), sem root.
# A cada ciclo:
#   1. sonda cada backend direto (GET / com tempo medido)  -> latência real
#      + taxa de erro 5xx do ciclo lida do HAProxy (passiva)  -> erro pesa como lentidão
#   2. suaviza com média móvel exponencial (EWMA)            -> evita reagir a ruído
#   3. lê o estado do HAProxy pelo socket de runtime (show stat)
#   4. modo "adaptativo": peso = 100 * (ref / latência)^expoente  (ref = backend mais rápido)
#      modo "fixo":       peso = pesos_fixos da configuração
#   5. aplica "set server be_app/webN weight X" só quando a diferença passa da histerese
#   6. grava estado.json (lido pelo agente/console) e ajustes.log (histórico de mudanças)
import csv
import datetime as dt
import http.client
import io
import json
import os
import signal
import socket
import sys
import time

CONF = "/etc/lb-adaptativo/config.json"
SOCK = "/run/haproxy/admin.sock"
DIR = os.environ.get("STATE_DIRECTORY", "/var/lib/lb-adaptativo")
ESTADO = os.path.join(DIR, "estado.json")
AJUSTES = os.path.join(DIR, "ajustes.log")
BACKEND = "be_app"
SERVIDORES = {"web1": 8081, "web2": 8082, "web3": 8083}
PADRAO = {
    "modo": "adaptativo",       # adaptativo | fixo
    "intervalo_s": 2,           # período do ciclo de controle
    "alfa": 0.5,                # peso da medida nova na EWMA (0.1 = lento, 1 = sem suavização)
    "piso_ms": 50,              # latências abaixo disso contam como iguais (ruído)
    "expoente": 2,              # 1 = proporcional; 2 = penaliza mais o lento
    "peso_min": 1,              # nunca zera um backend vivo (continua recebendo um pouco)
    "histerese": 10,            # % mínima de mudança para reaplicar o peso
    "limiar_lento_ms": 200,     # acima disso o backend é sinalizado como LENTO
    "timeout_sonda_ms": 2000,   # sonda que estoura conta como esta latência
    "pesos_fixos": {"web1": 100, "web2": 100, "web3": 100},
}

rodando = True


def parar(*_):
    global rodando
    rodando = False


signal.signal(signal.SIGTERM, parar)
signal.signal(signal.SIGINT, parar)


def log(msg):
    print(msg, flush=True)        # vai para o journal (journalctl -u lb-adaptativo)


def carregar_conf():
    c = json.loads(json.dumps(PADRAO))
    try:
        with open(CONF) as f:
            dados = json.load(f)
        for k in PADRAO:
            if k in dados:
                c[k] = dados[k]
    except (OSError, ValueError) as e:
        log(f"aviso: configuração ilegível ({e}); usando padrão")
    return c


def haproxy(cmd):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(2)
    try:
        s.connect(SOCK)
        s.sendall((cmd + "\n").encode())
        partes = []
        while True:
            b = s.recv(65536)
            if not b:
                break
            partes.append(b)
        return b"".join(partes).decode(errors="replace")
    finally:
        s.close()


def ler_stats():
    txt = haproxy("show stat").lstrip("# ")
    res = {}
    for linha in csv.DictReader(io.StringIO(txt)):
        if linha.get("pxname") == BACKEND and linha.get("svname") in SERVIDORES:
            res[linha["svname"]] = linha
    return res


def sondar(porta, timeout_ms):
    t0 = time.monotonic()
    try:
        c = http.client.HTTPConnection("127.0.0.1", porta, timeout=timeout_ms / 1000)
        c.request("GET", "/?sonda=lb-adaptativo", headers={"User-Agent": "lb-adaptativo/1.0"})
        r = c.getresponse()
        r.read()
        c.close()
        ms = (time.monotonic() - t0) * 1000
        return 200 <= r.status < 400, round(ms, 1), f"HTTP {r.status}"
    except (OSError, http.client.HTTPException) as e:
        return False, None, type(e).__name__


def _int(v, padrao=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return padrao


def gravar_json(caminho, dados):
    tmp = caminho + ".tmp"
    with open(tmp, "w") as f:
        json.dump(dados, f, ensure_ascii=False)
    os.replace(tmp, caminho)


def registrar_ajuste(reg):
    try:
        if os.path.exists(AJUSTES) and os.path.getsize(AJUSTES) > 1_000_000:
            with open(AJUSTES) as f:
                linhas = f.readlines()[-2000:]
            with open(AJUSTES, "w") as f:
                f.writelines(linhas)
        with open(AJUSTES, "a") as f:
            f.write(json.dumps(reg, ensure_ascii=False) + "\n")
    except OSError as e:
        log(f"aviso: não gravou ajustes.log ({e})")


def calcular_alvos(conf, ewma, stats):
    if conf["modo"] == "fixo":
        return {n: max(0, min(_int(conf["pesos_fixos"].get(n), 100), 256)) for n in SERVIDORES}
    piso = float(conf["piso_ms"])
    vivos = [n for n in SERVIDORES if stats.get(n, {}).get("status", "").startswith("UP") and n in ewma]
    ref = min((max(ewma[n], piso) for n in vivos), default=piso)
    alvos = {}
    for n in SERVIDORES:
        lat = max(ewma.get(n, piso), piso)
        p = round(100 * (ref / lat) ** float(conf["expoente"]))
        alvos[n] = max(int(conf["peso_min"]), min(p, 100))
    return alvos


def main():
    os.makedirs(DIR, exist_ok=True)
    ewma = {}
    anterior = {}            # (stot, erros) do ciclo anterior, por servidor
    taxa_ant = {}            # última taxa de erro conhecida, por servidor
    modo_anterior = None
    log("lb-adaptativo iniciado")
    while rodando:
        inicio = time.monotonic()
        conf_epoch = time.time()          # o agente usa isto para confirmar que a nova config foi lida
        conf = carregar_conf()
        alfa = float(conf["alfa"])
        timeout_ms = int(conf["timeout_sonda_ms"])
        erro, stats = None, {}
        try:
            stats = ler_stats()
        except OSError as e:
            erro = f"socket do HAProxy indisponível: {e}"

        medidas = {}
        for n, porta in SERVIDORES.items():
            # taxa de erro PASSIVA: respostas 5xx/erros do HAProxy desde o ciclo anterior
            s = stats.get(n, {})
            tot, err = _int(s.get("stot")), _int(s.get("hrsp_5xx")) + _int(s.get("eresp"))
            d_tot, d_err = tot - anterior.get(n, (0, 0))[0], err - anterior.get(n, (0, 0))[1]
            anterior[n] = (tot, err)
            if d_tot >= 5 and 0 <= d_err <= d_tot:
                taxa = d_err / d_tot
            else:   # pouco tráfego (peso baixo): decai devagar em vez de "esquecer" o erro de uma vez
                taxa = taxa_ant.get(n, 0.0) * 0.8
            taxa_ant[n] = taxa
            # latência ATIVA: sonda direta no backend
            ok, ms, info = sondar(porta, timeout_ms)
            efetiva = (ms if ok else float(timeout_ms)) + taxa * timeout_ms   # erro pesa como lentidão
            ewma[n] = round(efetiva, 1) if n not in ewma else round(alfa * efetiva + (1 - alfa) * ewma[n], 1)
            medidas[n] = {"ok": ok, "ms": ms, "info": info, "taxa_erro": round(taxa * 100, 1), "req_ciclo": max(0, d_tot)}

        alvos = calcular_alvos(conf, ewma, stats) if not erro else {}
        if conf["modo"] != modo_anterior:
            log(f"modo atual: {conf['modo']}")
            registrar_ajuste({"ts": dt.datetime.now().isoformat(timespec="seconds"), "tipo": "modo",
                              "modo": conf["modo"], "de": modo_anterior})
            modo_anterior = conf["modo"]

        servidores = {}
        for n, porta in SERVIDORES.items():
            s = stats.get(n, {})
            atual = _int(s.get("uweight") or s.get("weight"), -1)
            alvo = alvos.get(n, atual)
            aplicado = atual
            if not erro and atual >= 0 and alvo != atual:
                limite = max(2, round(max(alvo, atual) * float(conf["histerese"]) / 100))
                if conf["modo"] == "fixo" or abs(alvo - atual) >= limite or alvo in (int(conf["peso_min"]), 100):
                    try:
                        resp = haproxy(f"set server {BACKEND}/{n} weight {alvo}").strip()
                        if resp:
                            raise OSError(resp)
                        aplicado = alvo
                        registrar_ajuste({"ts": dt.datetime.now().isoformat(timespec="seconds"), "tipo": "peso",
                                          "modo": conf["modo"], "servidor": n, "de": atual, "para": alvo,
                                          "ewma_ms": ewma.get(n), "sonda": medidas[n]["info"]})
                        log(f"{n}: peso {atual} -> {alvo} (EWMA {ewma.get(n)} ms, modo {conf['modo']})")
                    except OSError as e:
                        erro = f"falha ao aplicar peso em {n}: {e}"
            servidores[n] = {
                "porta": porta,
                "estado_haproxy": s.get("status", "DESCONHECIDO"),
                "check": s.get("check_status", ""),
                "peso": aplicado,
                "peso_alvo": alvo,
                "latencia_ms": medidas[n]["ms"],
                "sonda_ok": medidas[n]["ok"],
                "sonda_info": medidas[n]["info"],
                "taxa_erro_pct": medidas[n]["taxa_erro"],
                "req_ciclo": medidas[n]["req_ciclo"],
                "ewma_ms": ewma.get(n),
                "lento": (ewma.get(n) or 0) > float(conf["limiar_lento_ms"]),
                "rtime_ms": _int(s.get("rtime"), None),
                "sessoes_atuais": _int(s.get("scur")),
                "total_req": _int(s.get("stot")),
                "erros_5xx": _int(s.get("hrsp_5xx")),
                "erros_resp": _int(s.get("eresp")),
                "erros_conexao": _int(s.get("econ")),
            }
        gravar_json(ESTADO, {
            "atualizado_em": dt.datetime.now().isoformat(timespec="seconds"),
            "epoch": time.time(),
            "conf_epoch": conf_epoch,
            "modo": conf["modo"],
            "intervalo_s": conf["intervalo_s"],
            "origem": "sonda HTTP GET / direta em 127.0.0.1:808x (latência do backend, sem o HAProxy) "
                      "+ show stat do HAProxy (rtime = média das últimas 1024 respostas)",
            "haproxy_ok": erro is None,
            "erro": erro,
            "servidores": servidores,
        })
        if erro:
            log(erro)
        espera = float(conf["intervalo_s"]) - (time.monotonic() - inicio)
        while rodando and espera > 0:
            time.sleep(min(espera, 0.5))
            espera -= 0.5
    log("lb-adaptativo encerrado")


if __name__ == "__main__":
    sys.exit(main())
__FIM_ARQUIVO__
cat > "$SRC/ctl/lb-adaptativo.service" <<'__FIM_ARQUIVO__'
[Unit]
Description=Sprint 4 - controlador de balanceamento adaptativo (pesos do HAProxy)
After=haproxy.service
Wants=haproxy.service

[Service]
ExecStart=/usr/bin/python3 /opt/lb-adaptativo/controlador.py
User=lbctl
Group=lbctl
SupplementaryGroups=haproxy
StateDirectory=lb-adaptativo
StateDirectoryMode=0755
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
NoNewPrivileges=yes
MemoryMax=64M
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
__FIM_ARQUIVO__
cat > "$SRC/agente/balanceador.py" <<'__FIM_ARQUIVO__'
# /opt/console-agent/balanceador.py
# Sprint 4 - Adaptador do balanceamento adaptativo (Opção 11) no agente local.
# Executado pelo console-agent (root, 127.0.0.1:9001), rota POST /lb.
# Nada do navegador vira comando de shell: operações em lista permitida, campos
# validados por faixa e subprocess com argumentos separados.
#
#   leitura : status, logs, ajustes, validar, versoes
#   operação: modo (fixo|adaptativo), falha (atraso/erros num backend),
#             backend (start|stop|restart de webN), zerar_contadores
#   admin   : configurar (parâmetros do controlador), restaurar (versão anterior)
import datetime as dt
import http.client
import json
import os
import socket
import subprocess
import threading
import time

LOCK = threading.Lock()
LB = {
    "conf": "/etc/lb-adaptativo/config.json",
    "estado": "/var/lib/lb-adaptativo/estado.json",
    "ajustes": "/var/lib/lb-adaptativo/ajustes.log",
    "falhas": "/var/lib/lb-lab/falhas.json",
    "versoes": "/var/lib/console-agent/lb/versoes",
    "sock": "/run/haproxy/admin.sock",
    "haproxy_cfg": "/etc/haproxy/haproxy.cfg",
    "backend": "be_app",
    "frontend": ("127.0.0.1", 8088),
}
SERVIDORES = {"web1": 8081, "web2": 8082, "web3": 8083}
# campo -> (tipo, mínimo, máximo)
FAIXAS = {
    "intervalo_s": (int, 1, 30),
    "alfa": (float, 0.1, 1.0),
    "piso_ms": (int, 5, 1000),
    "expoente": (float, 1.0, 3.0),
    "peso_min": (int, 1, 50),
    "histerese": (int, 0, 50),
    "limiar_lento_ms": (int, 50, 5000),
    "timeout_sonda_ms": (int, 200, 5000),
}


def _run(args, timeout=20):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                           env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"})
        return p.returncode, (p.stdout + p.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    except FileNotFoundError:
        return 127, f"comando não encontrado: {args[0]}"


def _ativo(unidade):
    out = _run(["systemctl", "is-active", unidade])[1].strip()
    return out if out in ("active", "inactive", "failed", "activating", "deactivating", "reloading") else "unknown"


def _ler_json(caminho, padrao=None):
    try:
        with open(caminho) as f:
            return json.load(f)
    except (OSError, ValueError):
        return padrao


def _gravar_json(caminho, dados, modo=0o644):
    tmp = caminho + ".tmp-console"
    with open(tmp, "w") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
    os.chmod(tmp, modo)
    os.replace(tmp, caminho)


def _haproxy(cmd):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(3)
    try:
        s.connect(LB["sock"])
        s.sendall((cmd + "\n").encode())
        partes = []
        while True:
            b = s.recv(65536)
            if not b:
                break
            partes.append(b)
        return b"".join(partes).decode(errors="replace")
    finally:
        s.close()


def _runtime():
    """Estado AUTORITATIVO lido agora do HAProxy (não do controlador)."""
    import csv, io
    txt = _haproxy("show stat").lstrip("# ")
    res = {}
    for l in csv.DictReader(io.StringIO(txt)):
        if l.get("pxname") == LB["backend"] and l.get("svname") in SERVIDORES:
            res[l["svname"]] = {"estado": l.get("status"), "peso": int(l.get("uweight") or l.get("weight") or 0),
                                "check": l.get("check_status"), "total_req": int(l.get("stot") or 0),
                                "erros_5xx": int(l.get("hrsp_5xx") or 0), "rtime_ms": int(l.get("rtime") or 0)}
    return res


def _sonda(porta, timeout=4):
    t0 = time.monotonic()
    try:
        c = http.client.HTTPConnection("127.0.0.1", porta, timeout=timeout)
        c.request("GET", "/?sonda=console")
        r = c.getresponse()
        r.read()
        return r.status, round((time.monotonic() - t0) * 1000, 1)
    except (OSError, http.client.HTTPException):
        return None, None


def _porta_aberta(host, porta):
    t0 = time.monotonic()
    try:
        with socket.create_connection((host, porta), timeout=1):
            return True, round((time.monotonic() - t0) * 1000, 1)
    except OSError:
        return False, None


def _conf():
    return _ler_json(LB["conf"], {})


# ------------------------------------------------------------------ versões
def _salvar_versao(conf, motivo):
    os.makedirs(LB["versoes"], mode=0o700, exist_ok=True)
    vid = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    _gravar_json(os.path.join(LB["versoes"], vid + ".json"), {"motivo": motivo, "conf": conf}, 0o600)
    arqs = sorted(os.listdir(LB["versoes"]))
    for velho in arqs[:-30]:                     # retenção: 30 versões
        os.remove(os.path.join(LB["versoes"], velho))
    return vid


def _versoes():
    if not os.path.isdir(LB["versoes"]):
        return []
    out = []
    for a in sorted(os.listdir(LB["versoes"]), reverse=True)[:30]:
        d = _ler_json(os.path.join(LB["versoes"], a), {})
        c = d.get("conf", {})
        out.append({"id": a[:-5], "motivo": d.get("motivo", ""), "modo": c.get("modo"),
                    "intervalo_s": c.get("intervalo_s"), "expoente": c.get("expoente")})
    return out


def _aguardar_controlador(t_ref, cond, conf):
    """Confirma que o controlador já leu a nova configuração (estado mais novo que t_ref)."""
    limite = time.time() + 3 * float(conf.get("intervalo_s", 2)) + 3
    while time.time() < limite:
        e = _ler_json(LB["estado"], {})
        if e.get("conf_epoch", 0) > t_ref and cond(e):
            return True, e
        time.sleep(0.5)
    return False, _ler_json(LB["estado"], {})


def _aplicar_conf(nova, motivo):
    atual = _conf()
    vid = _salvar_versao(atual, motivo)
    t_ref = time.time()
    _gravar_json(LB["conf"], nova)
    ok, e = _aguardar_controlador(t_ref, lambda e: e.get("modo") == nova["modo"], nova)
    if not ok:
        return 504, {"sucesso": False, "timeout": True, "versao_anterior": vid,
                     "erro": "Configuração gravada, mas o controlador não confirmou a leitura "
                             f"(lb-adaptativo: {_ativo('lb-adaptativo')}). Resultado desconhecido."}
    if nova["modo"] == "fixo":                   # verificação posterior no próprio HAProxy
        time.sleep(0.5)
        rt = _runtime()
        divergentes = {n: v["peso"] for n, v in rt.items() if v["peso"] != int(nova["pesos_fixos"][n])}
        if divergentes:
            return 500, {"sucesso": False, "erro": f"Pesos no HAProxy não conferem: {divergentes}"}
    return 200, {"sucesso": True, "versao_anterior": vid,
                 "mensagem": f"{motivo}: confirmado pelo controlador às {e.get('atualizado_em')}."}


# ------------------------------------------------------------------ operações
def _status():
    estado = _ler_json(LB["estado"], {})
    conf = _conf()
    idade = round(time.time() - estado.get("epoch", 0), 1) if estado else None
    desatualizado = idade is None or idade > 3 * float(conf.get("intervalo_s", 2))
    try:
        rt, erro_rt = _runtime(), None
    except OSError as e:
        rt, erro_rt = {}, f"socket indisponível: {e}"
    fe_ok, fe_ms = _porta_aberta(*LB["frontend"])
    return 200, {
        "sucesso": True,
        "unidades": {"haproxy": _ativo("haproxy"), "lb-adaptativo": _ativo("lb-adaptativo"),
                     **{f"lb-backend@{n}": _ativo(f"lb-backend@{n}") for n in SERVIDORES}},
        "frontend": {"endereco": "192.168.100.10:8088", "aberto": fe_ok, "conexao_tcp_ms": fe_ms},
        "conf": conf,
        "falhas": _ler_json(LB["falhas"], {}),
        "controlador": estado,
        "idade_s": idade,
        "desatualizado": desatualizado,
        "runtime": rt,
        "erro_runtime": erro_rt,
        "coletado_em": dt.datetime.now().isoformat(timespec="seconds"),
    }


def _logs(p):
    try:
        n = max(5, min(int(p.get("linhas") or 40), 200))
    except ValueError:
        n = 40
    out = {}
    for u in ("haproxy", "lb-adaptativo"):
        out[u] = _run(["journalctl", "-u", u, "-n", str(n), "--no-pager", "-o", "short-iso"])[1]
    return 200, {"sucesso": True, "logs": out}


def _ajustes(p):
    try:
        n = max(5, min(int(p.get("linhas") or 50), 500))
    except ValueError:
        n = 50
    try:
        with open(LB["ajustes"]) as f:
            linhas = f.readlines()[-n:]
    except OSError:
        linhas = []
    itens = []
    for l in reversed(linhas):
        try:
            itens.append(json.loads(l))
        except ValueError:
            pass
    return 200, {"sucesso": True, "ajustes": itens}


def _servidor(p):
    s = str(p.get("servidor", "")).strip()
    if s not in SERVIDORES:
        raise ValueError(f"Servidor não permitido: use {', '.join(SERVIDORES)}.")
    return s


def _inteiro(p, campo, mn, mx):
    try:
        v = int(str(p.get(campo, "0")).strip() or 0)
    except ValueError:
        raise ValueError(f"{campo} deve ser inteiro.")
    if not mn <= v <= mx:
        raise ValueError(f"{campo} fora da faixa {mn}–{mx}.")
    return v


def _op_modo(p):
    modo = str(p.get("modo", "")).strip().lower()
    if modo not in ("fixo", "adaptativo"):
        return 400, {"sucesso": False, "erro": "Modo deve ser 'fixo' ou 'adaptativo'."}
    conf = _conf()
    if conf.get("modo") == modo:
        return 200, {"sucesso": True, "mensagem": f"O balanceador já está no modo {modo}."}
    conf["modo"] = modo
    return _aplicar_conf(conf, f"modo -> {modo}")


def _op_falha(p):
    s = _servidor(p)
    atraso = _inteiro(p, "atraso_ms", 0, 3000)
    erros = _inteiro(p, "erros_pct", 0, 100)
    falhas = _ler_json(LB["falhas"], {}) or {}
    falhas[s] = {"atraso_ms": atraso, "erros_pct": erros}
    _gravar_json(LB["falhas"], falhas)
    time.sleep(0.3)
    codigo, ms = _sonda(SERVIDORES[s])          # confere o efeito no próprio backend
    if codigo is None:
        return 200, {"sucesso": True, "aviso": f"{s} não respondeu à sonda (está parado?).",
                     "mensagem": f"Falha registrada em {s}: atraso {atraso} ms, erros {erros}%."}
    if atraso and ms < atraso * 0.8:
        return 500, {"sucesso": False, "erro": f"Atraso não confirmado: sonda levou {ms} ms."}
    return 200, {"sucesso": True, "mensagem": f"{s}: atraso {atraso} ms, erros {erros}% "
                                              f"(sonda de conferência: HTTP {codigo} em {ms} ms)."}


def _op_backend(p):
    s = _servidor(p)
    acao = str(p.get("acao", "")).strip()
    if acao not in ("start", "stop", "restart"):
        return 400, {"sucesso": False, "erro": "Ação deve ser start, stop ou restart."}
    unidade = f"lb-backend@{s}"
    rc, out = _run(["systemctl", acao, unidade], timeout=20)
    if rc == 124:
        return 504, {"sucesso": False, "timeout": True, "erro": "Timeout: resultado desconhecido; reconsulte."}
    time.sleep(1)
    e = _ativo(unidade)
    esperado = "inactive" if acao == "stop" else "active"
    if e != esperado:
        return 500, {"sucesso": False, "erro": f"{acao} em {unidade} não confirmado (estado: {e}). {out[:200]}"}
    return 200, {"sucesso": True, "mensagem": f"{unidade}: {acao} confirmado (estado {e}). O HAProxy marca "
                                              "DOWN após 3 checagens falhas (~6 s) e UP após 2 sucessos (~4 s)."}


def _op_zerar():
    resp = _haproxy("clear counters").strip()
    if resp:
        return 500, {"sucesso": False, "erro": f"HAProxy recusou: {resp[:200]}"}
    return 200, {"sucesso": True, "mensagem": "Contadores do HAProxy zerados (início de nova rodada do experimento)."}


def _op_configurar(p):
    conf = _conf()
    nova = dict(conf)
    mudou = []
    for campo, (tipo, mn, mx) in FAIXAS.items():
        if p.get(campo) in (None, ""):
            continue
        try:
            v = tipo(str(p[campo]).replace(",", "."))
        except ValueError:
            return 400, {"sucesso": False, "erro": f"{campo} inválido."}
        if not mn <= v <= mx:
            return 400, {"sucesso": False, "erro": f"{campo} fora da faixa {mn}–{mx}."}
        if conf.get(campo) != v:
            nova[campo] = v
            mudou.append(f"{campo}={conf.get(campo)}→{v}")
    fixos = dict(conf.get("pesos_fixos", {}))
    for n in SERVIDORES:
        campo = f"peso_{n}"
        if p.get(campo) not in (None, ""):
            v = _inteiro(p, campo, 0, 256)
            if fixos.get(n) != v:
                mudou.append(f"{campo}={fixos.get(n)}→{v}")
                fixos[n] = v
    nova["pesos_fixos"] = fixos
    if nova["peso_min"] > 100:
        return 400, {"sucesso": False, "erro": "peso_min deve ser menor que 100."}
    if not mudou:
        return 400, {"sucesso": False, "erro": "Nenhum valor alterado."}
    code, d = _aplicar_conf(nova, "configurar " + ", ".join(mudou))
    d.setdefault("diff", mudou)
    return code, d


def _op_restaurar(p):
    vs = _versoes()
    if not vs:
        return 404, {"sucesso": False, "erro": "Não há versão anterior para restaurar."}
    vid = str(p.get("versao") or vs[0]["id"])
    if vid not in {v["id"] for v in vs}:
        return 404, {"sucesso": False, "erro": "Versão inexistente."}
    antiga = _ler_json(os.path.join(LB["versoes"], vid + ".json"), {}).get("conf")
    if not antiga or antiga.get("modo") not in ("fixo", "adaptativo"):
        return 422, {"sucesso": False, "erro": "Versão corrompida; mantida a configuração atual."}
    return _aplicar_conf(antiga, f"restaurar versão {vid}")


def tratar(p):
    op = str(p.get("op", "")).strip()
    try:
        with LOCK:
            if op == "status":
                return _status()
            if op == "logs":
                return _logs(p)
            if op == "ajustes":
                return _ajustes(p)
            if op == "versoes":
                return 200, {"sucesso": True, "versoes": _versoes()}
            if op == "validar":
                rc, out = _run(["haproxy", "-c", "-f", LB["haproxy_cfg"]])
                return 200, {"sucesso": rc == 0, "validacao": out[-500:],
                             **({} if rc == 0 else {"erro": "haproxy -c recusou a configuração."})}
            if op == "modo":
                return _op_modo(p)
            if op == "falha":
                return _op_falha(p)
            if op == "backend":
                return _op_backend(p)
            if op == "zerar_contadores":
                return _op_zerar()
            if op == "configurar":
                return _op_configurar(p)
            if op == "restaurar":
                return _op_restaurar(p)
        return 400, {"sucesso": False, "erro": "Operação de balanceamento não permitida."}
    except ValueError as e:
        return 400, {"sucesso": False, "erro": str(e)}
    except OSError as e:
        return 503, {"sucesso": False, "erro": f"HAProxy/arquivos indisponíveis: {type(e).__name__}"}
    except Exception as e:  # nunca devolver traceback ao navegador
        return 500, {"sucesso": False, "erro": f"Falha interna do agente: {type(e).__name__}"}
__FIM_ARQUIVO__
cat > "$SRC/agente/integrar_agente.py" <<'__FIM_ARQUIVO__'
# Integra a rota /lb ao /opt/console-agent/agent.py (versão do corrigir2.sh). Idempotente.
import sys
p = sys.argv[1]
s = open(p).read()
if "balanceador" in s:
    print("agent.py já integrado"); sys.exit(0)
A1 = "import redes  # noqa: E402\n"
A2 = '            elif self.path in ("/dns", "/dhcp"):\n'
A3 = '"named", "kea-dhcp4-server"}'
if A1 in s and A2 in s:
    s = s.replace(A1, A1 + "import balanceador  # noqa: E402  (Sprint 4)\n", 1)
    s = s.replace(A2, '            elif self.path == "/lb":\n                code, d = balanceador.tratar(p)\n' + A2, 1)
    s = s.replace(A3, '"named", "kea-dhcp4-server", "haproxy", "lb-adaptativo"}', 1)
    s = s.replace("#   /dhcp     -> adaptador Kea     (redes.py)\n",
                  "#   /dhcp     -> adaptador Kea     (redes.py)\n#   /lb       -> balanceamento adaptativo HAProxy (balanceador.py)\n", 1)
    open(p, "w").write(s); print("agent.py integrado (rota /lb no do_POST)"); sys.exit(0)
# agente antigo (Sprint 2 por monkeypatch): acrescenta um bloco equivalente antes do início do servidor
linhas = s.split("\n")
idx = next((i for i, l in enumerate(linhas) if l.startswith("if __name__")), None)
if idx is None:
    print("ERRO: formato do agent.py desconhecido"); sys.exit(2)
bloco = '''
# ---- Sprint 4: rota /lb (balanceador.py) ----
import hmac as _hmac4, json as _json4, sys as _sys4
_sys4.path.insert(0, "/opt/console-agent")
import balanceador
_do_post_ant4 = Handler.do_POST
def _do_post_lb(self):
    if self.path != "/lb":
        return _do_post_ant4(self)
    if not _hmac4.compare_digest(self.headers.get("X-Agent-Token", ""), TOKEN):
        return self._resp(401, {"sucesso": False, "erro": "Token inválido."})
    n = int(self.headers.get("Content-Length") or 0)
    if n > 10000:
        return self._resp(413, {"sucesso": False, "erro": "Requisição grande demais."})
    try:
        payload = _json4.loads(self.rfile.read(n) or b"{}")
    except ValueError:
        return self._resp(400, {"sucesso": False, "erro": "JSON inválido."})
    code, dados = balanceador.tratar(payload)
    return self._resp(code, dados)
Handler.do_POST = _do_post_lb
# ---- fim Sprint 4 ----
'''
linhas.insert(idx, bloco)
open(p, "w").write("\n".join(linhas)); print("agent.py integrado (bloco Sprint 4)")
__FIM_ARQUIVO__
cat > "$SRC/django/views_lb.py" <<'__FIM_ARQUIVO__'
# ~/console-n2/console/views_lb.py
# Sprint 4 - Módulo de Balanceamento Adaptativo (Opção 11) do console.
# O Django NÃO executa nada como root: valida perfil, registra tarefa/auditoria
# e delega ao agente local (127.0.0.1:9001, rota /lb).

import uuid
from datetime import timedelta

from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone

from .agent_client import chamar_agente
from .models import TarefaOperacao, _perfil_user, registrar_auditoria

RECURSO = "balanceamento"
OPS_LEITURA = {"status", "logs", "ajustes", "validar", "versoes"}
OPS_OPERACAO = {"modo", "falha", "backend", "zerar_contadores"}   # ADMIN e OPERADOR
OPS_ADMIN = {"configurar", "restaurar"}                            # só ADMIN (altera configuração)
CAMPOS = {"modo", "servidor", "atraso_ms", "erros_pct", "acao", "versao", "linhas",
          "intervalo_s", "alfa", "piso_ms", "expoente", "peso_min", "histerese",
          "limiar_lento_ms", "timeout_sonda_ms", "peso_web1", "peso_web2", "peso_web3"}


def pagina_lb(request):
    perfil = _perfil_user(request.user)
    registrar_auditoria(request.user, RECURSO, "ACESSO_PAGINA", "SUCESSO")
    return render(request, "console/lb.html", {"perfil": perfil})


def _payload(fonte, op):
    dados = {k: fonte.get(k) for k in CAMPOS if fonte.get(k) not in (None, "")}
    dados["op"] = op
    return dados


def api_lb(request):
    fonte = request.GET if request.method == "GET" else request.POST
    op = (fonte.get("op") or "").strip()
    perfil = _perfil_user(request.user)

    # ---- leitura: qualquer perfil autenticado, via GET (polling de status não é auditado)
    if op in OPS_LEITURA:
        if request.method != "GET":
            return JsonResponse({"sucesso": False, "erro": "Use GET para consultas."}, status=405)
        code, resp = chamar_agente("/lb", _payload(fonte, op))
        if op in ("logs", "validar"):
            registrar_auditoria(request.user, RECURSO, f"CONSULTA_{op.upper()}",
                                "SUCESSO" if resp.get("sucesso") else "FALHA")
        return JsonResponse(resp, status=code)

    if op not in OPS_OPERACAO | OPS_ADMIN:
        return JsonResponse({"sucesso": False, "erro": "Operação não permitida."}, status=400)
    if request.method != "POST":
        return JsonResponse({"sucesso": False, "erro": "Método inválido."}, status=405)

    # ---- autorização por perfil, verificada no backend a cada requisição
    if perfil not in ("ADMIN", "OPERADOR") or (op in OPS_ADMIN and perfil != "ADMIN"):
        registrar_auditoria(request.user, RECURSO, f"LB_{op.upper()}", "NEGADO", f"perfil={perfil}")
        return JsonResponse({"sucesso": False, "erro": "Permissão insuficiente para esta operação."}, status=403)

    # ---- idempotência: o navegador gera um UUID por envio; repetir não reaplica
    try:
        tarefa_id = uuid.UUID(request.POST.get("tarefa_id") or str(uuid.uuid4()))
    except ValueError:
        return JsonResponse({"sucesso": False, "erro": "tarefa_id inválido."}, status=400)
    existente = TarefaOperacao.objects.filter(id=tarefa_id).first()
    if existente:
        return JsonResponse({"sucesso": existente.estado == "CONCLUIDA", "repetida": True,
                             "tarefa_id": str(existente.id), "tarefa_estado": existente.estado,
                             "mensagem": existente.mensagem}, status=200)

    # ---- impede operações concorrentes no módulo
    recente = timezone.now() - timedelta(seconds=60)
    if TarefaOperacao.objects.filter(recurso=RECURSO, estado="EM_EXECUCAO", criada_em__gte=recente).exists():
        return JsonResponse({"sucesso": False, "erro": "Já existe uma operação em execução neste módulo."}, status=409)

    dados = _payload(request.POST, op)
    t = TarefaOperacao.objects.create(id=tarefa_id, usuario=request.user.username, recurso=RECURSO,
                                      acao=f"LB_{op.upper()}", estado="EM_EXECUCAO")
    inicio = timezone.now()
    code, resp = chamar_agente("/lb", dados, timeout=30)
    duracao = (timezone.now() - inicio).total_seconds()

    if resp.get("timeout"):
        t.estado = "DESCONHECIDO"
    else:
        t.estado = "CONCLUIDA" if resp.get("sucesso") else "FALHA"
    t.mensagem = (resp.get("mensagem") or resp.get("erro") or "")[:500]
    t.save()

    alvo = {k: v for k, v in dados.items() if k != "op"}
    diff = f" | diff={resp['diff']}" if resp.get("diff") else ""
    registrar_auditoria(request.user, RECURSO, t.acao,
                        {"CONCLUIDA": "SUCESSO", "FALHA": "FALHA"}.get(t.estado, "DESCONHECIDO"),
                        f"alvo={alvo}{diff} | {t.mensagem} | duracao={duracao:.1f}s", correlacao_id=t.id)
    return JsonResponse({**resp, "tarefa_id": str(t.id), "tarefa_estado": t.estado}, status=code)
__FIM_ARQUIVO__
cat > "$SRC/django/templates/lb.html" <<'__FIM_ARQUIVO__'
{% extends "console/_redes_base.html" %}
{% block titulo %}Balanceamento · Console N2{% endblock %}
{% block nav_lb %}ativo{% endblock %}
{% block h1 %}Balanceamento adaptativo (HAProxy){% endblock %}
{% block sub %}Opção 11 · entrada 192.168.100.10:8088 → web1/web2/web3 · pesos ajustados pela latência medida{% endblock %}
{% block conteudo %}
<style>
  .barra{background:#e2e8f0;border-radius:4px;height:14px;min-width:120px;position:relative}
  .barra span{display:block;height:100%;border-radius:4px;background:#0b7a3e}
  .barra.lento span{background:#d97706}.barra.down span{background:#b91c1c}
  .tag{display:inline-block;padding:1px 7px;border-radius:10px;font-size:11px;font-weight:700}
  .t-up{background:#dcfce7;color:#14532d}.t-down{background:#fee2e2;color:#7f1d1d}.t-lento{background:#fef3c7;color:#78350f}
  fieldset{border:1px solid #e2e8f0;border-radius:6px;padding:10px;margin:0 0 10px} legend{font-size:13px;font-weight:600;color:#334155}
</style>

<section class="card" aria-labelledby="t-status">
  <h2 id="t-status">Resumo do serviço</h2>
  <div class="grid">
    <div class="kv">HAProxy (haproxy.service)<b id="s-haproxy">carregando…</b></div>
    <div class="kv">Controlador (lb-adaptativo)<b id="s-ctl">carregando…</b></div>
    <div class="kv">Modo de balanceamento<b id="s-modo">—</b></div>
    <div class="kv">Entrada 192.168.100.10:8088<b id="s-fe">—</b></div>
    <div class="kv">Última medição do controlador<b id="s-idade">—</b></div>
  </div>
  <small id="s-coleta" style="color:#64748b"></small>
</section>

<section class="card" aria-labelledby="t-srv">
  <h2 id="t-srv">Servidores do pool be_app</h2>
  <table>
    <thead><tr><th>Servidor</th><th>Estado no HAProxy</th><th>Latência sonda (EWMA)</th><th>rtime HAProxy</th><th>Peso aplicado</th><th>Requisições</th><th>Erros 5xx</th><th>Falha injetada</th></tr></thead>
    <tbody id="tb-srv"><tr><td colspan="8">Carregando…</td></tr></tbody>
  </table>
  <small style="color:#64748b">Latência: sonda HTTP GET / feita pelo controlador direto em 127.0.0.1:808x a cada ciclo, suavizada por EWMA. rtime: média das últimas 1024 respostas medida pelo HAProxy (só muda com tráfego). Peso: valor atual lido do HAProxy pelo socket de runtime.</small>
</section>

<section class="card" aria-labelledby="t-op" id="sec-op">
  <h2 id="t-op">Operações do experimento</h2>
  <p id="op-ro" hidden style="color:#64748b;font-size:13px">Perfil LEITOR: somente consulta.</p>
  <fieldset><legend>Modo de balanceamento</legend>
    <form class="linha" id="f-modo">
      <label><input type="radio" name="modo" value="fixo"> Fixo (pesos da configuração)</label>
      <label><input type="radio" name="modo" value="adaptativo"> Adaptativo (pesos pela latência)</label>
      <button type="submit">Aplicar modo</button>
    </form>
  </fieldset>
  <fieldset><legend>Injetar lentidão/erros num backend (falha controlada)</legend>
    <form class="linha" id="f-falha">
      <label>Servidor <select id="fa-srv"><option>web1</option><option selected>web2</option><option>web3</option></select></label>
      <label>Atraso (ms, 0–3000) <input id="fa-atraso" type="number" min="0" max="3000" value="400" style="width:90px"></label>
      <label>Erros HTTP 500 (%, 0–100) <input id="fa-erros" type="number" min="0" max="100" value="0" style="width:70px"></label>
      <button type="submit">Aplicar falha</button>
      <button type="button" class="sec" id="b-limpar">Remover falha deste servidor</button>
    </form>
  </fieldset>
  <fieldset><legend>Ciclo de vida de um backend (simular queda)</legend>
    <form class="linha" id="f-bk">
      <label>Servidor <select id="bk-srv"><option>web1</option><option>web2</option><option selected>web3</option></select></label>
      <button type="button" data-acao="start">Iniciar</button>
      <button type="button" class="sec" data-acao="restart">Reiniciar</button>
      <button type="button" class="perigo" data-acao="stop">Parar</button>
      <button type="button" class="sec" id="b-zerar" style="margin-left:auto">Zerar contadores (nova rodada)</button>
    </form>
  </fieldset>
</section>

<section class="card" aria-labelledby="t-conf" id="sec-conf">
  <h2 id="t-conf">Configuração do controlador (somente ADMIN)</h2>
  <form id="f-conf" class="grid" aria-label="Parâmetros do controlador adaptativo">
    <label class="kv">Intervalo do ciclo (s, 1–30)<input id="c-intervalo_s" type="number" min="1" max="30"></label>
    <label class="kv">Alfa da EWMA (0,1–1)<input id="c-alfa" type="number" step="0.05" min="0.1" max="1"></label>
    <label class="kv">Piso de latência (ms, 5–1000)<input id="c-piso_ms" type="number" min="5" max="1000"></label>
    <label class="kv">Expoente (1–3)<input id="c-expoente" type="number" step="0.5" min="1" max="3"></label>
    <label class="kv">Peso mínimo (1–50)<input id="c-peso_min" type="number" min="1" max="50"></label>
    <label class="kv">Histerese (%, 0–50)<input id="c-histerese" type="number" min="0" max="50"></label>
    <label class="kv">Limiar de lentidão (ms)<input id="c-limiar_lento_ms" type="number" min="50" max="5000"></label>
    <label class="kv">Timeout da sonda (ms)<input id="c-timeout_sonda_ms" type="number" min="200" max="5000"></label>
    <label class="kv">Peso fixo web1 (0–256)<input id="c-peso_web1" type="number" min="0" max="256"></label>
    <label class="kv">Peso fixo web2 (0–256)<input id="c-peso_web2" type="number" min="0" max="256"></label>
    <label class="kv">Peso fixo web3 (0–256)<input id="c-peso_web3" type="number" min="0" max="256"></label>
    <div class="kv"><button type="submit">Validar e aplicar</button></div>
  </form>
  <h3 style="font-size:14px">Versões anteriores (restauração)</h3>
  <table><thead><tr><th>Versão</th><th>Alteração que a substituiu</th><th>Modo</th><th>Ação</th></tr></thead><tbody id="tb-ver"></tbody></table>
</section>

<section class="card" aria-labelledby="t-aj">
  <h2 id="t-aj">Histórico de ajustes de peso <button class="sec" id="b-aj" type="button">Atualizar</button></h2>
  <table><thead><tr><th>Horário</th><th>Tipo</th><th>Servidor</th><th>De → para</th><th>EWMA (ms)</th><th>Modo</th></tr></thead><tbody id="tb-aj"></tbody></table>
</section>

<section class="card" aria-labelledby="t-log">
  <h2 id="t-log">Logs (haproxy e lb-adaptativo) <button class="sec" id="b-logs" type="button">Carregar</button>
    <button class="sec" id="b-validar" type="button">Validar haproxy.cfg</button></h2>
  <pre id="logs">Clique em Carregar.</pre>
</section>
{% csrf_token %}
{% endblock %}

{% block scripts %}
<script>
const API="/api/lb/";
const SRVS=["web1","web2","web3"];
const SOU_ADMIN = window.PERFIL_ATUAL==="ADMIN";
let confCarregada=false;

function txtEstado(u){ return u==="active" ? "ativo" : (u==="inactive" ? "inativo" : (u==="failed" ? "falha" : (u||"desconhecido"))); }
function marcarEstado(id, u){ const b=document.getElementById(id); b.textContent=txtEstado(u); b.className = u==="active"?"estado-ativo":"estado-inativo"; }

iniciarPolling(API, (d, velho)=>{
  if (velho){ ["s-haproxy","s-ctl","s-fe","s-idade"].forEach(i=>{const b=document.getElementById(i); b.textContent="desatualizado (sem resposta em 3 ciclos)"; b.className="desatualizado";}); return; }
  marcarEstado("s-haproxy", d.unidades["haproxy"]);
  marcarEstado("s-ctl", d.unidades["lb-adaptativo"]);
  document.getElementById("s-modo").textContent = (d.conf.modo||"—").toUpperCase();
  const fe=document.getElementById("s-fe");
  fe.textContent = d.frontend.aberto ? `aberta (TCP ${d.frontend.conexao_tcp_ms} ms)` : "fechada"; fe.className = d.frontend.aberto?"estado-ativo":"estado-inativo";
  const id=document.getElementById("s-idade");
  id.textContent = d.idade_s===null ? "sem dados" : `${d.controlador.atualizado_em} (há ${d.idade_s} s)` + (d.desatualizado?" · DESATUALIZADA":"");
  id.className = d.desatualizado ? "desatualizado" : "";
  document.getElementById("s-coleta").textContent = `Coletado em ${d.coletado_em} · ${d.controlador.origem||""}` + (d.erro_runtime? " · "+d.erro_runtime : "");
  document.querySelectorAll("#f-modo input").forEach(r=>{ if(!document.activeElement || document.activeElement.name!=="modo") r.checked = (r.value===d.conf.modo); });

  const tb=document.getElementById("tb-srv"); tb.replaceChildren();
  const ctl=(d.controlador.servidores)||{};
  SRVS.forEach(n=>{
    const rt=d.runtime[n]||{}, c=ctl[n]||{}, f=(d.falhas||{})[n]||{};
    const tr=document.createElement("tr");
    tr.append(el("td", `${n} (:${c.porta||""})`));
    const tdE=el("td"); const st=rt.estado||"DESCONHECIDO";
    tdE.append(el("span", st, {className:"tag "+(st.startsWith("UP")?"t-up":"t-down")}));
    if (c.lento) tdE.append(" ", el("span","LENTO",{className:"tag t-lento"}));
    if (d.unidades["lb-backend@"+n]!=="active") tdE.append(" ", el("span","processo "+txtEstado(d.unidades["lb-backend@"+n]),{className:"tag t-down"}));
    tr.append(tdE);
    tr.append(el("td", c.ewma_ms==null ? "—" : `${c.latencia_ms==null?"erro ("+c.sonda_info+")":c.latencia_ms+" ms"} (EWMA ${c.ewma_ms} ms)`));
    tr.append(el("td", rt.rtime_ms==null ? "—" : rt.rtime_ms+" ms"));
    const tdP=el("td"); const peso=rt.peso??0;
    const bar=el("div",undefined,{className:"barra"+(st.startsWith("UP")?(c.lento?" lento":""):" down"), title:`peso ${peso}`});
    const sp=el("span"); sp.style.width=Math.min(100,peso)+"%"; bar.append(sp);
    tdP.append(el("b", String(peso)), bar); tr.append(tdP);
    tr.append(el("td", String(rt.total_req??"—")));
    tr.append(el("td", String(rt.erros_5xx??"—")));
    tr.append(el("td", (f.atraso_ms||f.erros_pct) ? `+${f.atraso_ms||0} ms · ${f.erros_pct||0}% erros` : "nenhuma"));
    tb.append(tr);
  });

  if (!confCarregada && d.conf){
    ["intervalo_s","alfa","piso_ms","expoente","peso_min","histerese","limiar_lento_ms","timeout_sonda_ms"].forEach(k=>{ document.getElementById("c-"+k).value = d.conf[k]; });
    SRVS.forEach(n=>{ document.getElementById("c-peso_"+n).value = (d.conf.pesos_fixos||{})[n]; });
    confCarregada=true;
  }
});

// ---- permissões na interface (o backend verifica de novo a cada requisição)
if (!PODE_ESCREVER){ document.querySelectorAll("#sec-op form").forEach(f=>f.hidden=true); document.getElementById("op-ro").hidden=false; }
if (!SOU_ADMIN){ document.querySelectorAll("#f-conf input, #f-conf button").forEach(e=>e.disabled=true); }

document.getElementById("f-modo").addEventListener("submit", async ev=>{
  ev.preventDefault();
  const m=(document.querySelector("#f-modo input:checked")||{}).value; if(!m) return aviso("Escolha um modo.","erro");
  await apiPost(API, {op:"modo", modo:m}, `Servidor Debian 192.168.100.10 · serviço HAProxy (be_app)\nAlterar o modo para ${m.toUpperCase()}?\nConsequência: os pesos de web1/web2/web3 passam a ser ${m==="fixo"?"os fixos da configuração":"calculados pela latência a cada ciclo"}.`);
  carregarAjustes();
});
async function aplicarFalha(atraso, erros){
  const s=document.getElementById("fa-srv").value;
  await apiPost(API, {op:"falha", servidor:s, atraso_ms:atraso, erros_pct:erros}, `Servidor Debian 192.168.100.10 · backend ${s}\nAplicar atraso de ${atraso} ms e ${erros}% de erros HTTP 500?\nConsequência: requisições encaminhadas a ${s} ficam mais lentas/falham até a falha ser removida.`);
}
document.getElementById("f-falha").addEventListener("submit", ev=>{ ev.preventDefault(); aplicarFalha(document.getElementById("fa-atraso").value||0, document.getElementById("fa-erros").value||0); });
document.getElementById("b-limpar").addEventListener("click", ()=>aplicarFalha(0,0));
document.querySelectorAll("#f-bk [data-acao]").forEach(b=>b.addEventListener("click", ()=>{
  const s=document.getElementById("bk-srv").value, a=b.dataset.acao;
  const cons={start:"o processo sobe e o HAProxy o recoloca no pool após 2 checagens OK.", restart:"o processo é reiniciado; conexões em andamento nele são interrompidas.", stop:"o processo PARA; o HAProxy o retira do pool após 3 checagens falhas (~6 s). Requisições nesse intervalo podem falhar."}[a];
  apiPost(API, {op:"backend", servidor:s, acao:a}, `Servidor Debian 192.168.100.10 · unidade lb-backend@${s}\nAção: ${a.toUpperCase()}\nConsequência: ${cons}`);
}));
document.getElementById("b-zerar").addEventListener("click", ()=>apiPost(API, {op:"zerar_contadores"}, "Servidor Debian 192.168.100.10 · HAProxy\nZerar contadores (requisições, erros, rtime)?\nConsequência: começa uma nova rodada do experimento; os totais atuais são perdidos (anote antes)."));

document.getElementById("f-conf").addEventListener("submit", async ev=>{
  ev.preventDefault();
  const p={op:"configurar"};
  ["intervalo_s","alfa","piso_ms","expoente","peso_min","histerese","limiar_lento_ms","timeout_sonda_ms","peso_web1","peso_web2","peso_web3"].forEach(k=>p[k]=document.getElementById("c-"+k).value);
  const d=await apiPost(API, p, "Servidor Debian 192.168.100.10 · controlador lb-adaptativo\nAplicar os novos parâmetros?\nConsequência: a versão atual é guardada para restauração e o controlador passa a usar os novos valores no próximo ciclo.");
  if (d && d.sucesso){ confCarregada=false; carregarVersoes(); }
});

async function carregarVersoes(){
  const [c,d]=await apiGet(API,{op:"versoes"}); const tb=document.getElementById("tb-ver"); tb.replaceChildren();
  if(!d.sucesso || !d.versoes.length){ const tr=el("tr"); tr.append(el("td","Nenhuma versão anterior.",{colSpan:4})); tb.append(tr); return; }
  d.versoes.slice(0,10).forEach(v=>{
    const tr=document.createElement("tr"); tr.append(el("td",v.id), el("td",v.motivo), el("td",v.modo||"—"));
    const td=el("td"); if(SOU_ADMIN){ const b=el("button","Restaurar",{className:"sec",type:"button"}); b.onclick=async()=>{ const r=await apiPost(API,{op:"restaurar",versao:v.id},`Servidor Debian 192.168.100.10 · controlador lb-adaptativo\nRestaurar a configuração da versão ${v.id}?\nConsequência: a configuração atual é guardada e substituída por essa versão.`); if(r&&r.sucesso){confCarregada=false; carregarVersoes();} }; td.append(b);} else td.textContent="—";
    tr.append(td); tb.append(tr);
  });
}
async function carregarAjustes(){
  const [c,d]=await apiGet(API,{op:"ajustes",linhas:40}); const tb=document.getElementById("tb-aj"); tb.replaceChildren();
  if(!d.sucesso || !d.ajustes.length){ const tr=el("tr"); tr.append(el("td","Nenhum ajuste registrado ainda.",{colSpan:6})); tb.append(tr); return; }
  d.ajustes.forEach(a=>{ const tr=document.createElement("tr");
    tr.append(el("td",a.ts), el("td",a.tipo), el("td",a.servidor||"—"), el("td", a.tipo==="peso"?`${a.de} → ${a.para}`:`${a.de||"—"} → ${a.modo}`), el("td", a.ewma_ms==null?"—":String(a.ewma_ms)), el("td",a.modo));
    tb.append(tr); });
}
document.getElementById("b-aj").addEventListener("click", carregarAjustes);
document.getElementById("b-logs").addEventListener("click", async()=>{
  const [c,d]=await apiGet(API,{op:"logs",linhas:40});
  document.getElementById("logs").textContent = d.sucesso ? `== haproxy ==\n${d.logs.haproxy}\n\n== lb-adaptativo ==\n${d.logs["lb-adaptativo"]}` : (d.erro||"Falha ao ler logs.");
});
document.getElementById("b-validar").addEventListener("click", async()=>{
  const [c,d]=await apiGet(API,{op:"validar"});
  document.getElementById("logs").textContent = `haproxy -c -f /etc/haproxy/haproxy.cfg → ${d.sucesso?"VÁLIDA":"INVÁLIDA"}\n${d.validacao||d.erro||""}`;
});
carregarVersoes(); carregarAjustes(); setInterval(carregarAjustes, 10000);
</script>
{% endblock %}
__FIM_ARQUIVO__
cat > "$SRC/infra/haproxy.cfg" <<'__FIM_ARQUIVO__'
# /etc/haproxy/haproxy.cfg - GERADO PELA SPRINT 4 DO CONSOLE N2 (Opção 11: balanceamento adaptativo)
# Os PESOS são ajustados em tempo de execução pelo lb-adaptativo pelo socket de runtime.
# Esta configuração define apenas o estado inicial (peso 100 em todos).
global
    log /dev/log local0
    log /dev/log local1 notice
    chroot /var/lib/haproxy
    # socket de runtime: só root e o grupo haproxy (controlador lbctl) acessam
    stats socket /run/haproxy/admin.sock mode 660 level admin group haproxy
    stats timeout 30s
    user haproxy
    group haproxy
    daemon
    maxconn 2000

defaults
    log     global
    mode    http
    option  httplog
    option  dontlognull
    option  redispatch
    retries 2
    timeout connect 2s
    timeout client  30s
    timeout server  10s
    timeout check   1500ms

# Entrada da aplicação balanceada (cliente Ubuntu acessa http://192.168.100.10:8088/)
frontend fe_app
    bind 192.168.100.10:8088
    bind 127.0.0.1:8088
    http-response set-header X-LB "haproxy-console-n2"
    default_backend be_app

backend be_app
    balance roundrobin
    # verificação de saúde HTTP: 3 falhas seguidas (~6 s) = DOWN; 2 sucessos = UP
    option httpchk
    http-check send meth GET uri /health
    http-check expect status 200
    default-server inter 2s fall 3 rise 2 weight 100
    server web1 127.0.0.1:8081 check
    server web2 127.0.0.1:8082 check
    server web3 127.0.0.1:8083 check

# Página de estatísticas: SOMENTE local (o console lê pelo agente)
listen stats
    bind 127.0.0.1:8404
    stats enable
    stats uri /stats
    stats refresh 5s
__FIM_ARQUIVO__
cat > "$SRC/infra/config.json" <<'__FIM_ARQUIVO__'
{
  "modo": "adaptativo",
  "intervalo_s": 2,
  "alfa": 0.5,
  "piso_ms": 50,
  "expoente": 2,
  "peso_min": 1,
  "histerese": 10,
  "limiar_lento_ms": 200,
  "timeout_sonda_ms": 2000,
  "pesos_fixos": {"web1": 100, "web2": 100, "web3": 100}
}
__FIM_ARQUIVO__
cat > "$SRC/ubuntu/carga.py" <<'__FIM_ARQUIVO__'
#!/usr/bin/env python3
# carga.py - gerador de carga do experimento da Sprint 4 (rodar no Ubuntu 192.168.100.20).
# Só usa a biblioteca padrão. Cada requisição abre conexão nova (o HAProxy decide o backend).
#
# Exemplo:  python3 carga.py --rotulo fixo-lento -c 10 -d 60
# Saída: resumo na tela, linha em resultados.csv e cada requisição em bruto-<rotulo>.csv
import argparse
import csv
import http.client
import os
import statistics
import threading
import time
from collections import Counter

ap = argparse.ArgumentParser(description="Carga HTTP controlada para comparar balanceamento fixo x adaptativo")
ap.add_argument("--alvo", default="192.168.100.10:8088", help="host:porta do HAProxy")
ap.add_argument("-c", "--concorrencia", type=int, default=10, help="clientes simultâneos (1-100)")
ap.add_argument("-d", "--duracao", type=int, default=60, help="segundos de carga (5-600)")
ap.add_argument("--timeout", type=float, default=5.0, help="timeout por requisição (s)")
ap.add_argument("--rotulo", required=True, help="nome da rodada, ex.: fixo-lento, adaptativo-lento")
a = ap.parse_args()
a.concorrencia = max(1, min(a.concorrencia, 100))
a.duracao = max(5, min(a.duracao, 600))
host, _, porta = a.alvo.partition(":")
porta = int(porta or 80)

registros = []          # (t_relativo_s, latencia_ms, status, backend)
trava = threading.Lock()
inicio_txt = time.strftime("%Y-%m-%d %H:%M:%S")
inicio = time.monotonic()
fim = inicio + a.duracao


def cliente():
    while time.monotonic() < fim:
        t0 = time.monotonic()
        status, backend = "ERRO", "-"
        try:
            c = http.client.HTTPConnection(host, porta, timeout=a.timeout)
            c.request("GET", "/", headers={"User-Agent": "carga-sprint4/1.0", "Connection": "close"})
            r = c.getresponse()
            r.read()
            status, backend = str(r.status), r.getheader("X-Backend", "-")
            c.close()
        except (OSError, http.client.HTTPException) as e:
            status = type(e).__name__
        ms = (time.monotonic() - t0) * 1000
        with trava:
            registros.append((round(t0 - inicio, 3), round(ms, 1), status, backend))


print(f"Carga em http://{a.alvo}/ · {a.concorrencia} clientes · {a.duracao} s · rodada '{a.rotulo}'")
ths = [threading.Thread(target=cliente, daemon=True) for _ in range(a.concorrencia)]
for t in ths:
    t.start()
while any(t.is_alive() for t in ths):
    time.sleep(1)
    restante = max(0, fim - time.monotonic())
    print(f"\r  {len(registros)} requisições · faltam {restante:4.0f} s", end="", flush=True)
print()

lat = sorted(r[1] for r in registros)
ok = [r for r in registros if r[2].startswith("2")]
erros = len(registros) - len(ok)


def pct(p):
    if not lat:
        return 0
    k = max(0, min(len(lat) - 1, round(p / 100 * len(lat) + 0.5) - 1))
    return lat[k]


dist = Counter(r[3] for r in registros)
res = {
    "rotulo": a.rotulo,
    "inicio": inicio_txt,
    "concorrencia": a.concorrencia,
    "duracao_s": a.duracao,
    "total": len(registros),
    "vazao_rps": round(len(registros) / a.duracao, 1),
    "erros": erros,
    "erros_pct": round(100 * erros / max(1, len(registros)), 2),
    "media_ms": round(statistics.mean(lat), 1) if lat else 0,
    "p50_ms": pct(50), "p90_ms": pct(90), "p95_ms": pct(95), "p99_ms": pct(99),
    "max_ms": lat[-1] if lat else 0,
    "web1_pct": round(100 * dist.get("web1", 0) / max(1, len(registros)), 1),
    "web2_pct": round(100 * dist.get("web2", 0) / max(1, len(registros)), 1),
    "web3_pct": round(100 * dist.get("web3", 0) / max(1, len(registros)), 1),
}
print("\n=========== RESULTADO ===========")
for k, v in res.items():
    print(f"  {k:<13} {v}")
print("  status       ", dict(Counter(r[2] for r in registros)))

novo = not os.path.exists("resultados.csv")
with open("resultados.csv", "a", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(res))
    if novo:
        w.writeheader()
    w.writerow(res)
with open(f"bruto-{a.rotulo}.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["t_s", "latencia_ms", "status", "backend"])
    w.writerows(registros)

# p95 por janela de 5 s: mostra o tempo de reação do modo adaptativo
print("\n  p95 por janela de 5 s (ms):")
janelas = {}
for t, ms, _, _ in registros:
    janelas.setdefault(int(t // 5) * 5, []).append(ms)
print("  " + " | ".join(f"{k:>3}s:{sorted(v)[max(0, int(len(v) * .95) - 1)]:.0f}" for k, v in sorted(janelas.items())))
print(f"\nGravado: resultados.csv (resumo) e bruto-{a.rotulo}.csv (cada requisição)")
__FIM_ARQUIVO__
# ============================ AÇÕES ============================
U="${SUDO_USER:-aleks}"
HOME_U=$(getent passwd "$U" | cut -d: -f6)
PROJ="$HOME_U/console-n2"
BK="/root/backup-sprint4-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$BK"
RES=()
ok()    { echo -e "  \e[32m[OK]\e[0m $1";    RES+=("OK     $1"); }
falha() { echo -e "  \e[31m[FALHA]\e[0m $1"; RES+=("FALHA  $1"); }
etapa() { echo; echo "=== $1 ==="; }
resumo() {
  echo; echo "================ RESUMO ================"
  printf '%s\n' "${RES[@]}"
  echo "Backups: $BK"
  echo "Console: http://192.168.100.10:8080/lb/   ·   Aplicação balanceada: http://192.168.100.10:8088/"
  echo "No Ubuntu: wget http://192.168.100.10/sprint4/carga.py  (ou copie de $SRC/ubuntu/carga.py)"
}
porta_livre_ou_nossa() {   # $1 = porta; ok se livre ou se já é haproxy/python3 (reexecução)
  local dono; dono=$(ss -lntpH "sport = :$1" 2>/dev/null | grep -o 'users:(("[^"]*' | head -1 | cut -d'"' -f2)
  [ -z "$dono" ] || [ "$dono" = haproxy ] || [ "$dono" = python3 ]
}

etapa "1. Verificando o ambiente"
ip -o -4 addr show | grep -q ' 192\.168\.100\.10/' && ok "Debian com 192.168.100.10" || { falha "Nenhuma interface com 192.168.100.10 (abortando)"; resumo; exit 1; }
[ "$(systemctl is-active console-agent)" = active ] && ok "console-agent ativo" || falha "console-agent não está ativo (a rota /lb não vai responder)"
MEM=$(free -m | awk '/^Mem:/{print $7}'); ok "Memória disponível: ${MEM} MB (a Sprint 4 usa ~80 MB: HAProxy + 3 backends + controlador)"
for P in 8088 8081 8082 8083 8404; do
  porta_livre_ou_nossa $P || { falha "Porta $P ocupada por outro programa: $(ss -lntpH "sport = :$P" | head -1)"; resumo; exit 1; }
done
ok "Portas 8088, 8081-8083 e 8404 livres (ou já da Sprint 4)"

etapa "2. Instalando pacotes (precisa de internet pela NAT)"
if command -v haproxy >/dev/null && command -v socat >/dev/null; then ok "haproxy e socat já instalados: $(haproxy -v | head -1 | cut -d' ' -f1-3)"
elif apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq haproxy socat >/dev/null; then
  ok "Pacotes: $(haproxy -v | head -1 | cut -d' ' -f1-3) e socat"
else falha "apt-get install haproxy socat (sem internet?)"; resumo; exit 1; fi

etapa "3. Backups em $BK"
cp -a /etc/haproxy "$BK/haproxy" 2>/dev/null
cp -a /etc/lb-adaptativo "$BK/lb-adaptativo" 2>/dev/null
cp -a /opt/console-agent/agent.py "$BK/agent.py"
cp -a "$PROJ/console/urls.py" "$BK/urls.py" 2>/dev/null
cp -a "$PROJ/console/templates/console/_redes_base.html" "$BK/_redes_base.html" 2>/dev/null
ok "Backups de /etc/haproxy, agent.py, urls.py e _redes_base.html"

etapa "4. Backends do laboratório (web1, web2, web3)"
mkdir -p /opt/lb-lab /var/lib/lb-lab
install -m 755 "$SRC/lab/backend.py" /opt/lb-lab/backend.py
install -m 644 "$SRC/lab/lb-backend@.service" /etc/systemd/system/lb-backend@.service
[ -f /var/lib/lb-lab/falhas.json ] || echo '{"web1": {"atraso_ms": 0, "erros_pct": 0}, "web2": {"atraso_ms": 0, "erros_pct": 0}, "web3": {"atraso_ms": 0, "erros_pct": 0}}' > /var/lib/lb-lab/falhas.json
chmod 755 /var/lib/lb-lab; chmod 644 /var/lib/lb-lab/falhas.json
systemctl daemon-reload
for N in web1 web2 web3; do systemctl enable -q lb-backend@$N; systemctl restart lb-backend@$N; done
sleep 2
for N in 1 2 3; do
  R=$(curl -s -m 3 -D - -o /dev/null "http://127.0.0.1:808$N/" | tr -d '\r' | awk -F': ' '/^X-Backend/{print $2}')
  [ "$R" = "web$N" ] && ok "web$N respondendo em 127.0.0.1:808$N" || falha "web$N não respondeu (journalctl -u lb-backend@web$N)"
done

etapa "5. HAProxy"
install -m 644 "$SRC/infra/haproxy.cfg" /etc/haproxy/haproxy.cfg.nova
if haproxy -c -f /etc/haproxy/haproxy.cfg.nova >/tmp/sprint4-hap.txt 2>&1; then
  cat /etc/haproxy/haproxy.cfg.nova > /etc/haproxy/haproxy.cfg
  ok "haproxy -c validou a configuração (frontend :8088, backend be_app, health check /health)"
else
  falha "haproxy -c recusou: $(grep -i alert /tmp/sprint4-hap.txt | head -2)"
fi
rm -f /etc/haproxy/haproxy.cfg.nova
systemctl enable -q haproxy; systemctl restart haproxy; sleep 3
[ "$(systemctl is-active haproxy)" = active ] && ok "haproxy ativo" || falha "haproxy não ficou ativo (journalctl -u haproxy)"
[ -S /run/haproxy/admin.sock ] && echo "show info" | socat - /run/haproxy/admin.sock | grep -q '^Version' \
  && ok "Socket de runtime /run/haproxy/admin.sock responde ($(stat -c '%U:%G %a' /run/haproxy/admin.sock))" || falha "Socket de runtime não responde"

etapa "6. Controlador adaptativo (lb-adaptativo)"
id lbctl >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin lbctl
usermod -aG haproxy lbctl
mkdir -p /opt/lb-adaptativo /etc/lb-adaptativo
install -m 755 "$SRC/ctl/controlador.py" /opt/lb-adaptativo/controlador.py
if [ ! -f /etc/lb-adaptativo/config.json ]; then
  install -m 644 "$SRC/infra/config.json" /etc/lb-adaptativo/config.json; ok "config.json inicial criado (modo adaptativo)"
else ok "config.json já existia (mantido): modo $(python3 -c 'import json;print(json.load(open("/etc/lb-adaptativo/config.json"))["modo"])')"; fi
install -m 644 "$SRC/ctl/lb-adaptativo.service" /etc/systemd/system/lb-adaptativo.service
systemctl daemon-reload; systemctl enable -q lb-adaptativo; systemctl restart lb-adaptativo; sleep 6
[ "$(systemctl is-active lb-adaptativo)" = active ] && ok "lb-adaptativo ativo (usuário lbctl, sem root)" || falha "lb-adaptativo não ficou ativo (journalctl -u lb-adaptativo)"
if python3 - <<'EOF'
import json, time, sys
e = json.load(open("/var/lib/lb-adaptativo/estado.json"))
assert time.time() - e["epoch"] < 10 and e["haproxy_ok"], e.get("erro")
print("  pesos:", {n: s["peso"] for n, s in e["servidores"].items()}, "| EWMA ms:", {n: s["ewma_ms"] for n, s in e["servidores"].items()})
EOF
then ok "Controlador mede latência e lê o HAProxy (estado.json atualizado)"
else falha "estado.json ausente ou velho (journalctl -u lb-adaptativo -n 20)"; fi

etapa "7. Agente local (rota /lb)"
install -m 644 "$SRC/agente/balanceador.py" /opt/console-agent/balanceador.py
mkdir -p /var/lib/console-agent/lb/versoes; chmod 700 /var/lib/console-agent
if python3 "$SRC/agente/integrar_agente.py" /opt/console-agent/agent.py && python3 -m py_compile /opt/console-agent/agent.py /opt/console-agent/balanceador.py; then
  systemctl restart console-agent; sleep 2
  [ "$(systemctl is-active console-agent)" = active ] && ok "console-agent reiniciado com a rota /lb" \
    || { falha "console-agent não subiu; restaurando agent.py"; cp -a "$BK/agent.py" /opt/console-agent/agent.py; systemctl restart console-agent; }
else
  falha "Integração do agent.py (me mande: grep -n 'import\|self.path' /opt/console-agent/agent.py)"
  cp -a "$BK/agent.py" /opt/console-agent/agent.py
fi

etapa "8. Console Django"
if [ -d "$PROJ/console/templates/console" ]; then
  install -o "$U" -g "$U" -m 644 "$SRC/django/views_lb.py" "$PROJ/console/views_lb.py"
  install -o "$U" -g "$U" -m 644 "$SRC/django/templates/lb.html" "$PROJ/console/templates/console/lb.html"
  python3 - "$PROJ/console/urls.py" <<'EOF'
import sys, re
p = sys.argv[1]; s = open(p).read()
if "views_lb" in s:
    print("  urls.py já integrado"); sys.exit(0)
m = re.search(r"^from \. import ([^\n]*)$", s, re.M)
if not m or "urlpatterns = [\n" not in s:
    print("  ERRO: urls.py diferente do esperado"); sys.exit(2)
s = s[:m.end()] + ", views_lb" + s[m.end():]
dec_api = "api_login_required" if "api_login_required" in s else "login_required"
s = s.replace("urlpatterns = [\n", f'''urlpatterns = [
    # Sprint 4 - Balanceamento adaptativo (perfil verificado dentro da view)
    path("lb/", login_required(views_lb.pagina_lb), name="pagina_lb"),
    path("api/lb/", {dec_api}(views_lb.api_lb), name="api_lb"),
''', 1)
open(p, "w").write(s); print("  urls.py integrado")
EOF
  [ $? -eq 0 ] && ok "views_lb.py, lb.html e rotas /lb/ e /api/lb/ instalados" || falha "urls.py (me mande o início do arquivo)"
  python3 - "$PROJ/console/templates/console/_redes_base.html" <<'EOF'
import sys
p = sys.argv[1]; s = open(p).read()
if 'href="/lb/"' in s:
    print("  menu já tem Balanceamento"); sys.exit(0)
linhas = s.split("\n")
i = next((i for i, l in enumerate(linhas) if 'href="/dhcp/"' in l), None)
if i is None:
    print("  ERRO: link do DHCP não encontrado no menu"); sys.exit(2)
linhas.insert(i + 1, '  <a href="/lb/" class="{% block nav_lb %}{% endblock %}">Balanceamento</a>')
open(p, "w").write("\n".join(linhas)); print("  item Balanceamento adicionado ao menu")
EOF
  [ $? -eq 0 ] && ok "Menu lateral com o item Balanceamento" || falha "Menu (_redes_base.html)"
  PY="$PROJ/venv/bin/python"; [ -x "$PY" ] || PY=python3
  if (cd "$PROJ" && sudo -u "$U" "$PY" manage.py check >/tmp/sprint4-check.txt 2>&1); then ok "python manage.py check"
  else falha "manage.py check: $(tail -3 /tmp/sprint4-check.txt)"; cp -a "$BK/urls.py" "$PROJ/console/urls.py"; fi
  for UN in console-n2 gunicorn console-web; do
    [ "$(systemctl is-active $UN 2>/dev/null)" = active ] && systemctl restart $UN && ok "Serviço web $UN reiniciado"
  done
else falha "Projeto Django não encontrado em $PROJ"; fi

etapa "9. Ferramenta de carga para o Ubuntu"
if [ -d /var/www/html ]; then
  mkdir -p /var/www/html/sprint4; install -m 644 "$SRC/ubuntu/carga.py" /var/www/html/sprint4/carga.py
  ok "carga.py publicado em http://192.168.100.10/sprint4/carga.py"
else ok "Apache sem /var/www/html: copie $SRC/ubuntu/carga.py para o Ubuntu por scp"; fi

etapa "10. Verificações finais"
DIST=$(for i in $(seq 1 30); do curl -s -m 3 -D - -o /dev/null http://127.0.0.1:8088/ | tr -d '\r' | awk -F': ' '/^X-Backend/{print $2}'; done | sort | uniq -c | tr '\n' ' ')
echo "  30 requisições em :8088 -> $DIST"
[ "$(echo "$DIST" | grep -o web | wc -l)" -ge 2 ] && ok "HAProxy distribui entre os backends ($DIST)" || falha "Distribuição pela :8088 ($DIST)"
ss -lntH | awk '{print $4}' | grep -q '^192\.168\.100\.10:8088$' && ok "Entrada 192.168.100.10:8088 aberta para o Ubuntu" || falha "Nada ouvindo em 192.168.100.10:8088"
ss -lntH | awk '{print $4}' | grep -q '^127\.0\.0\.1:8404$' && ok "Página de estatísticas só local (127.0.0.1:8404)" || falha "Estatísticas 8404"
TOKEN=$(cat /opt/console-agent/token.key)
curl -s -m 10 -H "X-Agent-Token: $TOKEN" -d '{"op":"status"}' http://127.0.0.1:9001/lb | grep -q '"sucesso": true' && ok "Agente /lb responde (status)" || falha "Agente /lb"
curl -s -m 10 -H "X-Agent-Token: $TOKEN" -d '{"op":"falha","servidor":"web9","atraso_ms":"10"}' http://127.0.0.1:9001/lb | grep -q 'não permitido' && ok "Agente recusa servidor fora da lista (web9)" || falha "Validação de servidor no agente"
curl -s -m 10 -H "X-Agent-Token: $TOKEN" -d '{"op":"falha","servidor":"web2","atraso_ms":"99999"}' http://127.0.0.1:9001/lb | grep -q 'fora da faixa' && ok "Agente recusa atraso fora da faixa (99999 ms)" || falha "Validação de faixa no agente"
[ "$(curl -s -o /dev/null -w '%{http_code}' -H 'X-Agent-Token: errado' -d '{"op":"status"}' http://127.0.0.1:9001/lb)" = 401 ] && ok "Token errado recusado (401)" || falha "Token errado não foi recusado"
unset TOKEN
ss -lntH | awk '{print $4}' | grep -q ':8080$' && ok "Console ouvindo na 8080" || falha "Nada ouvindo na 8080: rode 'python manage.py runserver 0.0.0.0:8080' no ~/console-n2"
resumo
