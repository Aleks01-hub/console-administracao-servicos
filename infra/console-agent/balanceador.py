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
