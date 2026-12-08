# /opt/console-agent/hostname_agente.py
# P-06 - Alteração do hostname feita pelo agente (root), e não pela aplicação web com sudo.
# Rota POST /hostname:
#   {"op": "ler"}                              -> hostname atual
#   {"op": "alterar", "hostname": "novo-nome"} -> valida (RFC 1123), aplica com hostnamectl,
#                                                 confere /etc/hostname e ajusta a linha 127.0.1.1 do /etc/hosts
import os
import re
import shutil
import subprocess

RX = re.compile(r"^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$")
HOSTS = "/etc/hosts"


def _run(args):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=20,
                           env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"})
        return p.returncode, (p.stdout + p.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    except FileNotFoundError:
        return 127, "hostnamectl não encontrado"


def atual():
    try:
        with open("/etc/hostname") as f:
            return f.read().strip()
    except OSError:
        return os.uname().nodename


def _ajustar_hosts(nome):
    """Mantém 127.0.1.1 apontando para o nome novo (evita 'sudo: unable to resolve host')."""
    with open(HOSTS) as f:
        linhas = f.readlines()
    nova = f"127.0.1.1\t{nome}\n"
    achou = False
    for i, l in enumerate(linhas):
        if re.match(r"^\s*127\.0\.1\.1\s", l):
            linhas[i] = nova
            achou = True
            break
    if not achou:
        linhas.insert(1 if linhas else 0, nova)
    shutil.copy2(HOSTS, HOSTS + ".console-n2.bak")
    tmp = HOSTS + ".tmp-console"
    with open(tmp, "w") as f:
        f.writelines(linhas)
    st = os.stat(HOSTS)
    os.chown(tmp, st.st_uid, st.st_gid)
    os.chmod(tmp, st.st_mode & 0o7777)
    os.replace(tmp, HOSTS)


def tratar(p):
    op = str(p.get("op", "ler")).strip().lower()
    if op == "ler":
        return 200, {"sucesso": True, "hostname": atual()}
    if op != "alterar":
        return 400, {"sucesso": False, "erro": "Operação não permitida."}
    nome = str(p.get("hostname", "")).strip().lower()
    if not RX.match(nome):
        return 400, {"sucesso": False, "erro": "Hostname inválido: use letras minúsculas, números e hífen "
                                               "(até 63 por parte, sem começar/terminar com hífen)."}
    anterior = atual()
    if nome == anterior:
        return 200, {"sucesso": True, "hostname": nome, "anterior": anterior,
                     "mensagem": f"O hostname já era {nome}; nada foi alterado."}
    rc, out = _run(["hostnamectl", "set-hostname", nome])
    depois = atual()
    if rc != 0 or depois != nome:  # só há sucesso se a verificação posterior confirmar
        return 500, {"sucesso": False, "hostname": depois,
                     "erro": f"Alteração não confirmada (hostname atual: {depois}). {out[:200]}"}
    try:
        _ajustar_hosts(nome)
        aviso = ""
    except OSError as e:
        aviso = f" Atenção: /etc/hosts não foi ajustado ({type(e).__name__})."
    return 200, {"sucesso": True, "hostname": nome, "anterior": anterior,
                 "mensagem": f"Hostname alterado: {anterior} -> {nome}.{aviso}"}
