# /opt/console-agent/redes.py
# Sprint 2 - Adaptadores de DNS (BIND 9) e DHCP (Kea DHCPv4) do agente local.
# Executado pelo console-agent (root, 127.0.0.1:9001). Nenhuma entrada do
# navegador vira comando de shell: tudo passa por lista permitida, validação
# e subprocess com argumentos separados.

import csv
import datetime as dt
import ipaddress
import json
import os
import pwd
import re
import shutil
import socket
import subprocess
import threading
import time

LOCK = threading.Lock()

# ---------------------------------------------------------------- utilidades

def _run(args, timeout=15):
    """Executa comando com argumentos separados (sem shell)."""
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    except FileNotFoundError:
        return 127, f"comando não encontrado: {args[0]}"


def _agora_id():
    return dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")


def _escrever_como(destino, conteudo, modelo=None, modo=0o644, grupo=None):
    """Grava em arquivo temporário e troca atomicamente, preservando dono/permissão."""
    tmp = destino + ".tmp-console"
    with open(tmp, "w") as f:
        f.write(conteudo)
    if modelo and os.path.exists(modelo):
        st = os.stat(modelo)
        os.chown(tmp, st.st_uid, st.st_gid)
        os.chmod(tmp, st.st_mode & 0o7777)
    else:
        os.chmod(tmp, modo)
        if grupo:
            try:
                shutil.chown(tmp, group=grupo)
            except (LookupError, PermissionError):
                pass
    os.replace(tmp, destino)


def _logs(unidade, linhas=40):
    linhas = max(5, min(int(linhas or 40), 200))
    _, out = _run(["journalctl", "-u", unidade, "-n", str(linhas), "--no-pager", "-o", "short-iso"])
    return out


def _escutando_udp(porta):
    _, out = _run(["ss", "-lnuH"])
    return any(l.split()[3].endswith(f":{porta}") for l in out.splitlines() if len(l.split()) >= 4)


def _porta_aberta(host, porta, timeout=1.0):
    t0 = time.monotonic()
    try:
        with socket.create_connection((host, porta), timeout=timeout):
            return True, round((time.monotonic() - t0) * 1000, 1)
    except OSError:
        return False, None


RE_LABEL = r"(?!-)[a-z0-9-]{1,63}(?<!-)"
RE_NOME = re.compile(rf"^{RE_LABEL}(\.{RE_LABEL})*$")
RE_FQDN = re.compile(rf"^{RE_LABEL}(\.{RE_LABEL})+\.?$")
RE_MAC = re.compile(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$")


# =================================================================== DNS ====

DNS = {
    "zona": "empresa.test",
    "reversa": "100.168.192.in-addr.arpa",
    "rede": ipaddress.ip_network("192.168.100.0/24"),
    "dir_zonas": "/etc/bind/zones",
    "arq_direta": "/etc/bind/zones/db.empresa.test",
    "arq_reversa": "/etc/bind/zones/db.192.168.100",
    "estado": "/var/lib/console-agent/dns/registros.json",
    "versoes": "/var/lib/console-agent/dns/versoes",
    "ns": "ns1.empresa.test.",
    "email_admin": "admin.empresa.test.",
    "unidade": "named",
}
TIPOS_DNS = {"A", "CNAME", "MX", "TXT"}          # tipos editáveis pelo console
TIPOS_CONSULTA = {"A", "CNAME", "MX", "TXT", "NS", "SOA", "PTR"}


def _dns_carregar():
    with open(DNS["estado"]) as f:
        return json.load(f)


def _dns_validar_registro(r, todos, ignorar_id=None):
    nome = str(r.get("nome", "")).strip().lower()
    tipo = str(r.get("tipo", "")).strip().upper()
    valor = str(r.get("valor", "")).strip()
    ttl = r.get("ttl") or 3600
    if tipo not in TIPOS_DNS:
        return None, f"Tipo não permitido: {tipo}. Permitidos: {', '.join(sorted(TIPOS_DNS))}"
    if nome != "@" and not RE_NOME.match(nome):
        return None, "Nome inválido (use letras minúsculas, números e hífen; ex.: intranet)."
    if nome.endswith(DNS["zona"]):
        return None, "Informe o nome relativo à zona (ex.: intranet, não intranet.empresa.test)."
    try:
        ttl = int(ttl)
        assert 60 <= ttl <= 86400
    except (ValueError, AssertionError):
        return None, "TTL deve ser inteiro entre 60 e 86400."

    if tipo == "A":
        try:
            ip = ipaddress.IPv4Address(valor)
        except ValueError:
            return None, "Endereço IPv4 inválido."
        if ip not in DNS["rede"] or ip in (DNS["rede"].network_address, DNS["rede"].broadcast_address):
            return None, f"O IP deve pertencer à rede do laboratório {DNS['rede']}."
        valor = str(ip)
    elif tipo == "CNAME":
        if nome == "@":
            return None, "CNAME não pode ser usado no apex da zona."
        if not (RE_FQDN.match(valor.lower()) or RE_NOME.match(valor.lower())):
            return None, "Alvo do CNAME inválido."
        valor = valor.lower()
    elif tipo == "MX":
        partes = valor.split()
        if len(partes) != 2 or not partes[0].isdigit() or not (0 <= int(partes[0]) <= 65535):
            return None, "MX deve ter o formato 'prioridade alvo' (ex.: 10 mail)."
        alvo = partes[1].lower()
        if not (RE_FQDN.match(alvo) or RE_NOME.match(alvo)):
            return None, "Alvo do MX inválido."
        valor = f"{int(partes[0])} {alvo}"
    elif tipo == "TXT":
        if not (1 <= len(valor) <= 255) or any(c in valor for c in '"\\\n\r') or not valor.isprintable():
            return None, "TXT deve ter 1 a 255 caracteres imprimíveis, sem aspas ou barra invertida."

    outros = [x for x in todos if x.get("id") != ignorar_id]
    for x in outros:
        if x["nome"] == nome and x["tipo"] == tipo and x["valor"] == valor:
            return None, "Registro duplicado: já existe com mesmo nome, tipo e valor."
        if x["nome"] == nome and (tipo == "CNAME" or x["tipo"] == "CNAME"):
            return None, f"Conflito: '{nome}' já possui registro {x['tipo']}; CNAME não pode coexistir com outros tipos."
    return {"nome": nome, "tipo": tipo, "valor": valor, "ttl": ttl}, None


def _novo_serial(antigo):
    hoje = int(dt.date.today().strftime("%Y%m%d")) * 100
    return max(int(antigo) + 1, hoje + 1)


def _fmt_nome(nome):
    return "@" if nome == "@" else nome


def _dns_render(estado):
    z, s = DNS["zona"], estado["serial"]
    soa = (f"$TTL 3600\n@ IN SOA {DNS['ns']} {DNS['email_admin']} (\n"
           f"    {s} ; serial (gerado pelo console)\n    3600 ; refresh\n    900 ; retry\n"
           f"    604800 ; expire\n    300 ) ; negative TTL (NXDOMAIN)\n")
    cab = f"; Zona {z} - GERADA PELO CONSOLE N2. Não editar à mão; use o painel.\n"
    direta = [cab, soa, f"@ 3600 IN NS {DNS['ns']}\n"]
    for r in estado["registros"]:
        valor = r["valor"]
        if r["tipo"] == "TXT":
            valor = f'"{valor}"'
        direta.append(f"{_fmt_nome(r['nome'])} {r['ttl']} IN {r['tipo']} {valor}\n")

    reversa = [f"; Zona reversa {DNS['reversa']} - GERADA PELO CONSOLE N2.\n", soa,
               f"@ 3600 IN NS {DNS['ns']}\n"]
    vistos = set()
    for r in estado["registros"]:          # 1º registro A de cada IP gera o PTR
        if r["tipo"] != "A" or r["valor"] in vistos:
            continue
        vistos.add(r["valor"])
        octeto = r["valor"].split(".")[-1]
        fqdn = f"{z}." if r["nome"] == "@" else f"{r['nome']}.{z}."
        reversa.append(f"{octeto} {r['ttl']} IN PTR {fqdn}\n")
    return "".join(direta), "".join(reversa)


def _dns_serial_publicado():
    rc, out = _run(["dig", "+short", "+time=2", "+tries=1", "@127.0.0.1", DNS["zona"], "SOA"])
    try:
        return int(out.split()[2]) if rc == 0 and out else None
    except (IndexError, ValueError):
        return None


def _dns_aplicar(novo_estado, motivo):
    """Valida, versiona, grava e recarrega. Em erro, mantém a versão válida."""
    atual = _dns_carregar()
    novo_estado["serial"] = _novo_serial(atual["serial"])
    direta, reversa = _dns_render(novo_estado)

    tmp_d, tmp_r = DNS["arq_direta"] + ".candidata", DNS["arq_reversa"] + ".candidata"
    for caminho, texto in ((tmp_d, direta), (tmp_r, reversa)):
        with open(caminho, "w") as f:
            f.write(texto)
    try:
        for zona, arq in ((DNS["zona"], tmp_d), (DNS["reversa"], tmp_r)):
            rc, out = _run(["named-checkzone", zona, arq])
            if rc != 0:
                return 422, {"sucesso": False, "erro": "Validação do BIND recusou a alteração. Versão anterior mantida.",
                             "validacao": out}
    finally:
        for c in (tmp_d, tmp_r):
            if os.path.exists(c):
                os.remove(c)

    # versão anterior (estado + arquivos) antes de substituir
    vid = _agora_id()
    pasta = os.path.join(DNS["versoes"], vid)
    os.makedirs(pasta)
    shutil.copy2(DNS["estado"], os.path.join(pasta, "registros.json"))
    for arq in (DNS["arq_direta"], DNS["arq_reversa"]):
        if os.path.exists(arq):
            shutil.copy2(arq, pasta)
    with open(os.path.join(pasta, "motivo.txt"), "w") as f:
        f.write(f"{motivo} (estado substituído; serial {atual['serial']})\n")

    _escrever_como(DNS["arq_direta"], direta, modelo=DNS["arq_direta"], grupo="bind")
    _escrever_como(DNS["arq_reversa"], reversa, modelo=DNS["arq_reversa"], grupo="bind")
    _escrever_como(DNS["estado"], json.dumps(novo_estado, indent=2, ensure_ascii=False), modo=0o600)

    rc_conf, out_conf = _run(["named-checkconf"])
    rc1, out1 = _run(["rndc", "reload", DNS["zona"]])
    rc2, out2 = _run(["rndc", "reload", DNS["reversa"]])
    publicado = None
    for _ in range(10):
        publicado = _dns_serial_publicado()
        if publicado == novo_estado["serial"]:
            break
        time.sleep(0.3)

    if rc_conf or rc1 or rc2 or publicado != novo_estado["serial"]:
        # rollback para a versão recém-salva
        shutil.copy2(os.path.join(pasta, "registros.json"), DNS["estado"])
        for arq in (DNS["arq_direta"], DNS["arq_reversa"]):
            copia = os.path.join(pasta, os.path.basename(arq))
            if os.path.exists(copia):
                shutil.copy2(copia, arq)
        _run(["rndc", "reload"])
        shutil.rmtree(pasta, ignore_errors=True)
        return 500, {"sucesso": False, "erro": "Recarga não confirmada; configuração anterior restaurada.",
                     "detalhes": " | ".join(x for x in (out_conf, out1, out2) if x)}

    return 200, {"sucesso": True, "mensagem": f"Zona recarregada. Serial publicado: {publicado}.",
                 "serial": publicado, "versao_anterior": vid}


def _dns_status():
    rc, estado = _run(["systemctl", "is-active", DNS["unidade"]])
    udp53 = _escutando_udp(53)
    tcp53, lat = _porta_aberta("127.0.0.1", 53)
    return {"sucesso": True, "unidade": DNS["unidade"], "estado": estado, "porta": "53/udp+tcp",
            "escutando_udp": udp53, "escutando_tcp": tcp53, "latencia_tcp_ms": lat,
            "zona": DNS["zona"], "reversa": DNS["reversa"], "serial_publicado": _dns_serial_publicado(),
            "coletado_em": dt.datetime.now().isoformat(timespec="seconds")}


def _dns_consultar(p):
    nome = str(p.get("nome", "")).strip().lower().rstrip(".")
    tipo = str(p.get("tipo", "A")).strip().upper()
    if tipo not in TIPOS_CONSULTA:
        return 400, {"sucesso": False, "erro": "Tipo de consulta não permitido."}
    if tipo == "PTR":
        try:
            args = ["-x", str(ipaddress.IPv4Address(nome))]
        except ValueError:
            return 400, {"sucesso": False, "erro": "Para PTR informe um IPv4."}
    else:
        if not (RE_NOME.match(nome)):
            return 400, {"sucesso": False, "erro": "Nome inválido."}
        if "." not in nome or not nome.endswith(DNS["zona"]):
            nome = f"{nome}.{DNS['zona']}" if nome != DNS["zona"] else nome
        args = [nome, tipo]
    rc, out = _run(["dig", "+time=2", "+tries=1", "@127.0.0.1", *args, "+noall", "+comments", "+answer"])
    m = re.search(r"status: (\w+)", out)
    return 200, {"sucesso": rc == 0, "status_dns": m.group(1) if m else "DESCONHECIDO", "saida": out}


def _dns_versoes():
    if not os.path.isdir(DNS["versoes"]):
        return []
    itens = []
    for v in sorted(os.listdir(DNS["versoes"]), reverse=True)[:30]:
        try:
            with open(os.path.join(DNS["versoes"], v, "motivo.txt")) as f:
                motivo = f.read().strip()
        except OSError:
            motivo = ""
        itens.append({"id": v, "motivo": motivo})
    return itens


def tratar_dns(p):
    op = str(p.get("op", "")).strip()
    if op == "status":
        return 200, _dns_status()
    if op == "listar":
        e = _dns_carregar()
        return 200, {"sucesso": True, "zona": DNS["zona"], "serial": e["serial"], "registros": e["registros"]}
    if op == "consultar":
        return _dns_consultar(p)
    if op == "logs":
        return 200, {"sucesso": True, "logs": _logs(DNS["unidade"], p.get("linhas"))}
    if op == "versoes":
        return 200, {"sucesso": True, "versoes": _dns_versoes()}

    with LOCK:   # operações de escrita: uma de cada vez
        e = _dns_carregar()
        regs = e["registros"]
        if op == "criar":
            r, erro = _dns_validar_registro(p, regs)
            if erro:
                return 400, {"sucesso": False, "erro": erro}
            r["id"] = max([x["id"] for x in regs] + [0]) + 1
            regs.append(r)
            return _dns_aplicar(e, f"criar {r['nome']} {r['tipo']} {r['valor']}")
        if op in ("alterar", "remover"):
            try:
                rid = int(p.get("id"))
            except (TypeError, ValueError):
                return 400, {"sucesso": False, "erro": "Identificador do registro inválido."}
            alvo = next((x for x in regs if x["id"] == rid), None)
            if not alvo:
                return 404, {"sucesso": False, "erro": "Registro não encontrado."}
            if alvo.get("protegido"):
                return 403, {"sucesso": False, "erro": "Registro de infraestrutura protegido (ns1/servidor)."}
            if op == "remover":
                e["registros"] = [x for x in regs if x["id"] != rid]
                return _dns_aplicar(e, f"remover {alvo['nome']} {alvo['tipo']} {alvo['valor']}")
            r, erro = _dns_validar_registro(p, regs, ignorar_id=rid)
            if erro:
                return 400, {"sucesso": False, "erro": erro}
            alvo.update(r)
            return _dns_aplicar(e, f"alterar id={rid} -> {r['nome']} {r['tipo']} {r['valor']}")
        if op == "restaurar":
            vid = str(p.get("versao", ""))
            if not re.fullmatch(r"\d{8}-\d{6}-\d{6}", vid):
                return 400, {"sucesso": False, "erro": "Versão inválida."}
            caminho = os.path.join(DNS["versoes"], vid, "registros.json")
            if not os.path.exists(caminho):
                return 404, {"sucesso": False, "erro": "Versão não encontrada."}
            with open(caminho) as f:
                antigo = json.load(f)
            return _dns_aplicar(antigo, f"restaurar versão {vid}")
    return 400, {"sucesso": False, "erro": "Operação DNS não permitida."}


# ================================================================== DHCP ====

KEA = {
    "conf": "/etc/kea/kea-dhcp4.conf",
    "versoes": "/var/lib/console-agent/dhcp/versoes",
    "leases": "/var/lib/kea/kea-leases4.csv",
    "socket": "/run/kea/kea4-ctrl-socket",
    "unidade": "kea-dhcp4-server",
    "protegidos": {"192.168.100.10"},       # IP fixo do Debian: nunca reservar
}


def _kea_carregar():
    with open(KEA["conf"]) as f:
        return json.load(f)


def _kea_subnet(conf):
    return conf["Dhcp4"]["subnet4"][0]


def _kea_pool(sub):
    ini, fim = [ipaddress.IPv4Address(x.strip()) for x in sub["pools"][0]["pool"].split("-")]
    return ini, fim


def _kea_comando(cmd):
    """Envia comando ao socket de controle do Kea; None se indisponível."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(5)
            s.connect(KEA["socket"])
            s.sendall(json.dumps({"command": cmd}).encode())
            dados = b""
            while True:
                bloco = s.recv(65536)
                if not bloco:
                    break
                dados += bloco
        return json.loads(dados.decode())
    except (OSError, ValueError):
        return None


def _kea_leases():
    """Lê o memfile do Kea: última linha de cada endereço é a vigente."""
    atuais = {}
    for arq in (KEA["leases"] + ".2", KEA["leases"] + ".1", KEA["leases"]):   # arquivos do LFC
        if not os.path.exists(arq):
            continue
        with open(arq, newline="") as f:
            for row in csv.DictReader(f):
                atuais[row["address"]] = row
    agora = int(time.time())
    lista = []
    for ip, r in sorted(atuais.items(), key=lambda kv: ipaddress.IPv4Address(kv[0])):
        try:
            expira = int(r.get("expire") or 0)
        except ValueError:
            expira = 0
        if int(r.get("valid_lifetime") or 0) == 0:
            continue            # lease liberada (release) gravada com lifetime 0
        st = r.get("state", "0")
        if st == "1":
            estado = "recusada (declined)"
        elif st == "2" or expira <= agora:
            estado = "expirada"
        else:
            estado = "ativa"
        lista.append({
            "ip": ip, "mac": r.get("hwaddr", ""), "hostname": r.get("hostname", ""),
            "expira_em": dt.datetime.fromtimestamp(expira).isoformat(timespec="seconds") if expira else "",
            "restante_s": max(0, expira - agora), "estado": estado,
        })
    return lista


def _kea_validar_reserva(p, reservas, sub, ignorar_mac=None):
    mac = str(p.get("mac", "")).strip().lower().replace("-", ":")
    hostname = str(p.get("hostname", "")).strip().lower()
    try:
        ip = ipaddress.IPv4Address(str(p.get("ip", "")).strip())
    except ValueError:
        return None, "IPv4 inválido."
    if not RE_MAC.match(mac):
        return None, "MAC inválido (formato aa:bb:cc:dd:ee:ff)."
    if mac == "ff:ff:ff:ff:ff:ff" or int(mac.split(":")[0], 16) & 1:
        return None, "MAC de broadcast/multicast não é permitido."
    rede = ipaddress.ip_network(sub["subnet"])
    if ip not in rede or ip in (rede.network_address, rede.broadcast_address):
        return None, f"IP fora da sub-rede {rede}."
    if str(ip) in KEA["protegidos"]:
        return None, "IP de infraestrutura (Debian) não pode ser reservado."
    ini, fim = _kea_pool(sub)
    if ini <= ip <= fim:
        return None, f"IP dentro da faixa dinâmica {ini}-{fim}; reserve fora dela."
    if hostname and not RE_NOME.match(hostname):
        return None, "Hostname inválido."
    for r in reservas:
        if r.get("hw-address") == ignorar_mac:
            continue
        if r.get("hw-address") == mac:
            return None, "Já existe reserva para este MAC."
        if r.get("ip-address") == str(ip):
            return None, f"IP já reservado para {r.get('hw-address')}."
    for l in _kea_leases():
        if l["ip"] == str(ip) and l["estado"] == "ativa" and l["mac"].lower() != mac:
            return None, f"Conflito: {ip} está em concessão ativa para {l['mac']}."
    r = {"hw-address": mac, "ip-address": str(ip)}
    if hostname:
        r["hostname"] = hostname
    return r, None


def _kea_testar(caminho):
    """kea-dhcp4 -t executado como o usuário do Kea (_kea): o AppArmor do Debian
    nega ao root as capacidades dac_override/dac_read_search em /etc/kea."""
    try:
        st = os.stat("/var/lib/kea")
        usuario = pwd.getpwuid(st.st_uid).pw_name
        if caminho != KEA["conf"]:   # nunca mexe no dono do arquivo real
            os.chown(caminho, 0, st.st_gid)
            os.chmod(caminho, 0o640)
    except (OSError, KeyError):
        usuario = "root"
    if usuario == "root":
        return _run(["kea-dhcp4", "-t", caminho])
    return _run(["runuser", "-u", usuario, "--", "kea-dhcp4", "-t", caminho])


def _kea_aplicar(conf, motivo):
    candidata = KEA["conf"] + ".candidata"
    with open(candidata, "w") as f:
        json.dump(conf, f, indent=2)
    rc, out = _kea_testar(candidata)
    os.remove(candidata)
    if rc != 0:
        return 422, {"sucesso": False, "erro": "Kea recusou a configuração. Versão válida mantida.", "validacao": out}

    vid = _agora_id()
    pasta = os.path.join(KEA["versoes"], vid)
    os.makedirs(pasta)
    shutil.copy2(KEA["conf"], os.path.join(pasta, "kea-dhcp4.conf"))
    with open(os.path.join(pasta, "motivo.txt"), "w") as f:
        f.write(motivo + "\n")

    _escrever_como(KEA["conf"], json.dumps(conf, indent=2), modelo=KEA["conf"])
    resp = _kea_comando("config-reload")
    metodo = "config-reload (socket de controle)"
    if not resp or resp.get("result") != 0:
        _run(["systemctl", "restart", KEA["unidade"]])
        metodo = "systemctl restart (socket indisponível)"
    time.sleep(1)
    rc, estado = _run(["systemctl", "is-active", KEA["unidade"]])
    if estado != "active":
        shutil.copy2(os.path.join(pasta, "kea-dhcp4.conf"), KEA["conf"])
        _run(["systemctl", "restart", KEA["unidade"]])
        shutil.rmtree(pasta, ignore_errors=True)
        return 500, {"sucesso": False, "erro": "Kea não voltou ativo; configuração anterior restaurada.",
                     "logs": _logs(KEA["unidade"], 15)}
    return 200, {"sucesso": True, "mensagem": f"Configuração aplicada via {metodo}. Serviço: {estado}.",
                 "versao_anterior": vid}


def _kea_status():
    _, estado = _run(["systemctl", "is-active", KEA["unidade"]])
    udp67 = _escutando_udp(67)
    conf = _kea_carregar()
    sub = _kea_subnet(conf)
    return {"sucesso": True, "unidade": KEA["unidade"], "estado": estado, "porta": "67/udp",
            "escutando_udp": udp67, "interfaces": conf["Dhcp4"]["interfaces-config"]["interfaces"],
            "subnet": sub["subnet"], "pool": sub["pools"][0]["pool"],
            "valid_lifetime_s": conf["Dhcp4"].get("valid-lifetime"),
            "opcoes": sub.get("option-data", []),
            "coletado_em": dt.datetime.now().isoformat(timespec="seconds")}


def _kea_versoes():
    if not os.path.isdir(KEA["versoes"]):
        return []
    out = []
    for v in sorted(os.listdir(KEA["versoes"]), reverse=True)[:30]:
        try:
            with open(os.path.join(KEA["versoes"], v, "motivo.txt")) as f:
                out.append({"id": v, "motivo": f.read().strip()})
        except OSError:
            out.append({"id": v, "motivo": ""})
    return out


def tratar_dhcp(p):
    op = str(p.get("op", "")).strip()
    if op == "status":
        return 200, _kea_status()
    if op == "listar":
        conf = _kea_carregar()
        return 200, {"sucesso": True, "reservas": _kea_subnet(conf).get("reservations", []),
                     "concessoes": _kea_leases()}
    if op == "logs":
        return 200, {"sucesso": True, "logs": _logs(KEA["unidade"], p.get("linhas"))}
    if op == "versoes":
        return 200, {"sucesso": True, "versoes": _kea_versoes()}
    if op == "validar":
        rc, out = _kea_testar(KEA["conf"])
        return 200, {"sucesso": rc == 0, "validacao": out}

    with LOCK:
        conf = _kea_carregar()
        sub = _kea_subnet(conf)
        reservas = sub.setdefault("reservations", [])
        if op == "criar":
            r, erro = _kea_validar_reserva(p, reservas, sub)
            if erro:
                return 400, {"sucesso": False, "erro": erro}
            reservas.append(r)
            return _kea_aplicar(conf, f"criar reserva {r['hw-address']} -> {r['ip-address']}")
        if op in ("alterar", "remover"):
            mac_orig = str(p.get("mac_original") or p.get("mac", "")).strip().lower().replace("-", ":")
            alvo = next((r for r in reservas if r.get("hw-address") == mac_orig), None)
            if not alvo:
                return 404, {"sucesso": False, "erro": "Reserva não encontrada."}
            if op == "remover":
                sub["reservations"] = [r for r in reservas if r is not alvo]
                res = _kea_aplicar(conf, f"remover reserva {mac_orig} ({alvo.get('ip-address')})")
                if res[0] == 200:
                    res[1]["aviso"] = ("Reserva removida. A concessão ativa do cliente NÃO é revogada: "
                                       "ela vale até expirar; na renovação o cliente recebe IP da faixa dinâmica.")
                return res
            r, erro = _kea_validar_reserva(p, reservas, sub, ignorar_mac=mac_orig)
            if erro:
                return 400, {"sucesso": False, "erro": erro}
            alvo.clear()
            alvo.update(r)
            return _kea_aplicar(conf, f"alterar reserva {mac_orig} -> {r['hw-address']} {r['ip-address']}")
        if op == "restaurar":
            vid = str(p.get("versao", ""))
            if not re.fullmatch(r"\d{8}-\d{6}-\d{6}", vid):
                return 400, {"sucesso": False, "erro": "Versão inválida."}
            caminho = os.path.join(KEA["versoes"], vid, "kea-dhcp4.conf")
            if not os.path.exists(caminho):
                return 404, {"sucesso": False, "erro": "Versão não encontrada."}
            with open(caminho) as f:
                antigo = json.load(f)
            return _kea_aplicar(antigo, f"restaurar versão {vid}")
    return 400, {"sucesso": False, "erro": "Operação DHCP não permitida."}


def tratar(rota, payload):
    try:
        if rota == "/dns":
            return tratar_dns(payload)
        if rota == "/dhcp":
            return tratar_dhcp(payload)
        return 404, {"sucesso": False, "erro": "Rota inexistente."}
    except FileNotFoundError as e:
        return 503, {"sucesso": False, "erro": f"Arquivo de configuração ausente: {e.filename}"}
    except Exception as e:  # nunca devolver traceback ao navegador
        return 500, {"sucesso": False, "erro": f"Falha interna do agente: {type(e).__name__}"}
