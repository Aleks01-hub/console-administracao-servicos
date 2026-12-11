# ~/console-n2/console/views_lab.py
# Sprint 3 - Incremento 3: Laboratório virtual sob demanda.
#
# Separação console / provisionador / executor (ADR-005):
#   - o Django decide (perfil do usuário, cota, reserva de capacidade em transação,
#     estado da instância, auditoria) e NUNCA chama VBoxManage;
#   - o agente-vbox no host Windows (127.0.0.1:9101, alcançado pela NAT em 10.0.2.2)
#     executa clone/configuração/início/desligamento/exclusão com lista permitida;
#   - a prontidão do desktop é conferida aqui: IP pela concessão do Kea (ou ARP) e
#     handshake RDP real (X.224 Connection Confirm) na porta 3389.
import csv
import json
import re
import secrets
import socket
import string
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from urllib import error as urlerror
from urllib import request as urlrequest

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import close_old_connections, transaction
from django.db.models import F, Sum
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone

from .models import TarefaOperacao, _perfil_user, registrar_auditoria
from .models_lab import LabControle, LabInstancia

RECURSO = "laboratorio"
AGENTE_URL = getattr(settings, "LAB_AGENTE_URL", "http://10.0.2.2:9101")
AGENTE_TOKEN_ARQ = getattr(settings, "LAB_AGENTE_TOKEN_ARQ", "/etc/console-lab/agente.key")
POOL_RAM_MIB = getattr(settings, "LAB_POOL_RAM_MIB", 512)        # teto atribuído ao laboratório
COTA_INSTANCIAS = getattr(settings, "LAB_COTA_INSTANCIAS", 1)    # instâncias por usuário
# RAM livre medida no host exigida ANTES de ligar uma VM. O Windows comprime a memória dos outros processos
# para acomodar a VM (medido: 192 MiB livres -> cai a ~70 MiB e volta a ~180 MiB em 20 s); abaixo disso ele
# já está sem margem e a VM do Debian pode travar. O teto total do laboratório é o pool (POOL_RAM_MIB).
FOLGA_HOST_MIB = getattr(settings, "LAB_FOLGA_HOST_MIB", 150)
LEASES_KEA = getattr(settings, "LAB_LEASES_KEA", "/var/lib/kea/kea-leases4.csv")
FAIXA_DINAMICA = getattr(settings, "LAB_FAIXA_DINAMICA", ("192.168.100.", 100, 150))
PRONTIDAO_S = 180
PERFIS = {
    "P1": {"nome": "P1 · Mínimo", "vcpu": 1, "ram_mib": 192, "uso": "terminal e testes rápidos"},
    "P2": {"nome": "P2 · Padrão", "vcpu": 2, "ram_mib": 384, "uso": "terminal + mais folga de memória"},
}
GRUPOS_ESCRITA = ("ADMIN", "OPERADOR")
RE_USUARIO = re.compile(r"[^a-z0-9]")


# ------------------------------------------------------------------ agente do host
def _token():
    with open(AGENTE_TOKEN_ARQ, encoding="utf-8") as f:
        return f.read().strip()


def chamar_agente_vbox(rota, dados=None, timeout=60):
    """Devolve (status_http, dict). Timeout/queda vira {'timeout': True} -> estado DESCONHECIDO."""
    corpo = json.dumps(dados or {}).encode()
    try:
        req = urlrequest.Request(AGENTE_URL + rota, data=corpo, method="POST",
                                 headers={"Content-Type": "application/json", "X-Agent-Token": _token()})
        with urlrequest.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode())
    except urlerror.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode())
        except ValueError:
            return e.code, {"sucesso": False, "erro": f"Agente respondeu HTTP {e.code}."}
    except (urlerror.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
        return 503, {"sucesso": False, "timeout": True,
                     "erro": f"Agente do laboratório (host Windows) não respondeu: {getattr(e, 'reason', e)}"}
    except OSError as e:
        return 500, {"sucesso": False, "erro": f"Token do agente indisponível: {e}"}


_cache = {"catalogo": (0, None), "inventario": (0, None)}


def catalogo():
    t, v = _cache["catalogo"]
    if v and time.time() - t < 300:
        return v
    code, r = chamar_agente_vbox("/catalogo", timeout=10)
    if r.get("sucesso"):
        _cache["catalogo"] = (time.time(), r.get("imagens", []))
        return r.get("imagens", [])
    return v or []


def inventario(max_idade=4):
    t, v = _cache["inventario"]
    if v and time.time() - t < max_idade:
        return v
    code, r = chamar_agente_vbox("/inventario", timeout=20)
    if r.get("sucesso"):
        _cache["inventario"] = (time.time(), r)
        return r
    return None


# ------------------------------------------------------------------ prontidão (IP + RDP)
def _ip_por_lease(mac):
    """Última concessão ativa do Kea para o MAC (o CSV é o mesmo que a tela DHCP lê)."""
    try:
        melhor = None
        with open(LEASES_KEA, newline="") as f:
            for linha in csv.DictReader(f):
                if (linha.get("hwaddr") or "").lower() != mac:
                    continue
                try:
                    if int(linha.get("expire") or 0) < time.time() or (linha.get("state") or "0") != "0":
                        continue
                except ValueError:
                    continue
                melhor = linha.get("address")
        return melhor
    except OSError:
        return None


def _ip_por_arp(mac):
    """Sem acesso ao arquivo de concessões: provoca ARP na faixa dinâmica e lê /proc/net/arp."""
    prefixo, ini, fim = FAIXA_DINAMICA

    def toque(ip):
        try:
            socket.create_connection((ip, 3389), timeout=0.4).close()
        except OSError:
            pass
    with ThreadPoolExecutor(max_workers=26) as ex:
        list(ex.map(toque, [f"{prefixo}{n}" for n in range(ini, fim + 1)]))
    try:
        with open("/proc/net/arp") as f:
            for linha in f.read().splitlines()[1:]:
                c = linha.split()
                if len(c) >= 4 and c[3].lower() == mac and c[2] != "0x0":
                    return c[0]
    except OSError:
        pass
    return None


def descobrir_ip(mac):
    return _ip_por_lease(mac) or _ip_por_arp(mac)


def rdp_pronto(ip, timeout=3):
    """Handshake RDP de verdade: X.224 Connection Request -> espera Connection Confirm (0xD0)."""
    pedido = bytes.fromhex("030000130ee000000000000100080003000000")
    try:
        with socket.create_connection((ip, 3389), timeout=timeout) as s:
            s.settimeout(timeout)
            s.sendall(pedido)
            resp = s.recv(64)
            return len(resp) >= 6 and resp[0] == 3 and resp[5] == 0xD0
    except OSError:
        return False


# ------------------------------------------------------------------ auxiliares
def _usuario_curto(user):
    return _usuario_curto_nome(user.username)


def _senha():
    alf = string.ascii_letters + string.digits
    return "".join(secrets.choice(alf) for _ in range(12))


def _reservado_mib():
    return LabInstancia.objects.filter(reserva_ativa=True).aggregate(s=Sum("ram_mib"))["s"] or 0


def _instancias_que_contam(username):
    return LabInstancia.objects.filter(proprietario=username).exclude(estado__in=("EXCLUIDA", "FALHA"))


def _resultado(estado):
    return {"CONCLUIDA": "SUCESSO", "FALHA": "FALHA"}.get(estado, "DESCONHECIDO")


def _ser(i, perfil, username, medidas=None):
    dono = perfil == "ADMIN" or i.proprietario == username
    d = {
        "id": str(i.id), "nome": i.nome, "hostname": i.hostname, "proprietario": i.proprietario,
        "imagem": i.imagem, "perfil": i.perfil, "vcpu": i.vcpu, "ram_mib": i.ram_mib,
        "estado": i.estado, "estado_txt": i.get_estado_display(), "vm_uuid": i.vm_uuid, "mac": i.mac,
        "ip": i.ip, "reserva_ativa": i.reserva_ativa, "mensagem": i.mensagem,
        "criada_em": i.criada_em.isoformat(), "atualizada_em": i.atualizada_em.isoformat(),
        "disponivel_em": i.disponivel_em.isoformat() if i.disponivel_em else None,
        "pode_agir": dono and perfil in GRUPOS_ESCRITA,
        "medido": (medidas or {}).get(i.vm_uuid),
    }
    # Dados de conexão só para o dono (ou ADMIN) e só depois do teste RDP (RF-VDI-04).
    if dono and i.estado == "DISPONIVEL" and i.ip:
        d["conexao"] = {"protocolo": "RDP", "endereco": i.ip, "porta": 3389, "usuario": "aluno",
                        "senha": i.senha, "sessao": "Xorg"}
    return d


def _atualizar(inst_id, **campos):
    LabInstancia.objects.filter(id=inst_id).update(atualizada_em=timezone.now(), **campos)


def _finalizar_tarefa(tarefa_id, user, acao, estado, mensagem, detalhe=""):
    TarefaOperacao.objects.filter(id=tarefa_id).update(estado=estado, mensagem=mensagem[:500])
    registrar_auditoria(user, RECURSO, acao, _resultado(estado), f"{detalhe} | {mensagem}"[:900],
                        correlacao_id=tarefa_id)


def _em_segundo_plano(fn, *args):
    def alvo():
        close_old_connections()
        try:
            fn(*args)
        finally:
            close_old_connections()
    threading.Thread(target=alvo, daemon=True).start()


# ------------------------------------------------------------------ fluxos (rodam em segundo plano)
def _esperar_prontidao(inst_id, segundos=PRONTIDAO_S):
    inst = LabInstancia.objects.get(id=inst_id)
    limite = time.time() + segundos
    ip = None
    while time.time() < limite:
        ip = ip or descobrir_ip(inst.mac)
        if ip:
            _atualizar(inst_id, ip=ip, mensagem=f"IP {ip} obtido por DHCP; testando RDP na porta 3389...")
            if rdp_pronto(ip):
                _atualizar(inst_id, estado="DISPONIVEL", disponivel_em=timezone.now(),
                           mensagem=f"Desktop pronto: handshake RDP confirmado em {ip}:3389.")
                return True, ip
        time.sleep(4)
    _atualizar(inst_id, mensagem=("RDP ainda não respondeu" if ip else "Sem concessão DHCP para o MAC")
               + f" após {segundos}s; a tela segue verificando.")
    return False, ip


def _limpar_parcial(inst):
    """Remove o clone de uma operação que falhou no meio (nunca toca a base nem outras VMs)."""
    if inst.vm_uuid:
        chamar_agente_vbox("/excluir", {"uuid": inst.vm_uuid, "nome": inst.nome,
                                        "proprietario": _usuario_curto_nome(inst.proprietario)}, timeout=150)


def _remover_clone_parcial(inst_id):
    """Remove o clone adotado de uma criação interrompida e deixa a instância em FALHA (reserva já liberada)."""
    inst = LabInstancia.objects.get(id=inst_id)
    code, r = chamar_agente_vbox("/excluir", {"uuid": inst.vm_uuid, "nome": inst.nome,
                                              "proprietario": _usuario_curto_nome(inst.proprietario)}, timeout=150)
    if r.get("sucesso") or code == 404:
        _atualizar(inst_id, estado="FALHA", reserva_ativa=False, ip=None,
                   mensagem="Criação interrompida; clone parcial removido pela reconciliação. Solicite de novo.")
        registrar_auditoria(None, RECURSO, "LAB_LIMPAR_PARCIAL", "SUCESSO",
                            f"instancia={inst.nome} uuid={inst.vm_uuid}", correlacao_id=inst.operacao_id)
    else:
        _atualizar(inst_id, estado="FALHA", reserva_ativa=False,
                   mensagem=("Criação interrompida; não foi possível remover o clone parcial: " + r.get("erro", ""))[:500])
        registrar_auditoria(None, RECURSO, "LAB_LIMPAR_PARCIAL", "FALHA",
                            f"instancia={inst.nome} uuid={inst.vm_uuid} | {r.get('erro', '')}"[:900],
                            correlacao_id=inst.operacao_id)


def _usuario_curto_nome(username):
    return RE_USUARIO.sub("", username.lower())[:12] or "u"


def _fluxo_criar(inst_id, tarefa_id, user_id):
    user = get_user_model().objects.get(id=user_id)
    inst = LabInstancia.objects.get(id=inst_id)
    inicio = time.time()
    dono = _usuario_curto(user)
    _atualizar(inst_id, estado="EM_CRIACAO", mensagem="Clonando a imagem base (clone linkado)...")
    code, r = chamar_agente_vbox("/clonar", {"base": inst.imagem, "nome": inst.nome,
                                             "operacao_id": str(inst.operacao_id), "proprietario": dono}, timeout=150)
    if not r.get("sucesso"):
        estado = "DESCONHECIDO" if r.get("timeout") else "FALHA"
        _atualizar(inst_id, estado=estado, reserva_ativa=(estado == "DESCONHECIDO"), mensagem=r.get("erro", "")[:500])
        return _finalizar_tarefa(tarefa_id, user, "LAB_CRIAR", "DESCONHECIDO" if estado == "DESCONHECIDO" else "FALHA",
                                 r.get("erro", "Falha ao clonar."), f"instancia={inst.nome}")
    vm = r["vm"]
    _atualizar(inst_id, vm_uuid=vm["uuid"], mac=vm["mac"], mensagem="Aplicando perfil (CPU, RAM, MAC, hostname)...")
    code, r = chamar_agente_vbox("/configurar", {"uuid": vm["uuid"], "vcpu": inst.vcpu, "ram_mib": inst.ram_mib,
                                                 "hostname": inst.hostname, "senha": inst.senha, "perfil": inst.perfil},
                                 timeout=60)
    if r.get("sucesso"):
        _atualizar(inst_id, mac=r["vm"]["mac"], estado="INICIANDO", mensagem="Iniciando em modo headless...")
        code, r = chamar_agente_vbox("/iniciar", {"uuid": vm["uuid"]}, timeout=120)
    if not r.get("sucesso"):
        inst.refresh_from_db()
        if r.get("timeout"):
            _atualizar(inst_id, estado="DESCONHECIDO", mensagem=r.get("erro", "")[:500])
            return _finalizar_tarefa(tarefa_id, user, "LAB_CRIAR", "DESCONHECIDO", r.get("erro", ""), f"instancia={inst.nome}")
        _limpar_parcial(inst)
        _atualizar(inst_id, estado="FALHA", reserva_ativa=False,
                   mensagem=("Falha no provisionamento; clone parcial removido. " + r.get("erro", ""))[:500])
        return _finalizar_tarefa(tarefa_id, user, "LAB_CRIAR", "FALHA", r.get("erro", "Falha."), f"instancia={inst.nome}")
    ok, ip = _esperar_prontidao(inst_id)
    inst.refresh_from_db()
    msg = (f"{inst.nome} disponível em {ip}:3389 ({inst.vcpu} vCPU, {inst.ram_mib} MiB, UUID {inst.vm_uuid}) "
           f"em {time.time() - inicio:.0f}s." if ok else inst.mensagem)
    _finalizar_tarefa(tarefa_id, user, "LAB_CRIAR", "CONCLUIDA" if ok else "DESCONHECIDO", msg,
                      f"instancia={inst.nome} perfil={inst.perfil} mac={inst.mac}")


def _fluxo_acao(inst_id, tarefa_id, user_id, acao, forcar):
    user = get_user_model().objects.get(id=user_id)
    inst = LabInstancia.objects.get(id=inst_id)
    nome_acao = f"LAB_{acao.upper()}"
    if acao == "iniciar":
        code, r = chamar_agente_vbox("/iniciar", {"uuid": inst.vm_uuid}, timeout=120)
        if not r.get("sucesso"):
            _atualizar(inst_id, estado="DESCONHECIDO" if r.get("timeout") else "DESLIGADA",
                       reserva_ativa=bool(r.get("timeout")), mensagem=r.get("erro", "")[:500])
            return _finalizar_tarefa(tarefa_id, user, nome_acao, "DESCONHECIDO" if r.get("timeout") else "FALHA",
                                     r.get("erro", "Falha ao iniciar."), f"instancia={inst.nome}")
        ok, ip = _esperar_prontidao(inst_id)
        inst.refresh_from_db()
        return _finalizar_tarefa(tarefa_id, user, nome_acao, "CONCLUIDA" if ok else "DESCONHECIDO",
                                 f"{inst.nome} ligada e RDP pronto em {ip}:3389." if ok else inst.mensagem,
                                 f"instancia={inst.nome}")
    if acao == "desligar":
        code, r = chamar_agente_vbox("/desligar", {"uuid": inst.vm_uuid, "forcar": bool(forcar)}, timeout=90)
        if r.get("sucesso"):
            _atualizar(inst_id, estado="DESLIGADA", reserva_ativa=False, ip=None, mensagem=r.get("mensagem", ""))
            return _finalizar_tarefa(tarefa_id, user, nome_acao, "CONCLUIDA", r.get("mensagem", ""),
                                     f"instancia={inst.nome} forcar={bool(forcar)}")
        estado_vm = (r.get("vm") or {}).get("estado")
        _atualizar(inst_id, estado="DISPONIVEL" if estado_vm == "running" else "DESCONHECIDO",
                   mensagem=r.get("mensagem") or r.get("erro", ""))
        return _finalizar_tarefa(tarefa_id, user, nome_acao, "DESCONHECIDO" if r.get("timeout") else "FALHA",
                                 r.get("mensagem") or r.get("erro", "Falha ao desligar."), f"instancia={inst.nome}")
    if acao == "excluir":
        code, r = chamar_agente_vbox("/excluir", {"uuid": inst.vm_uuid, "nome": inst.nome,
                                                  "proprietario": _usuario_curto_nome(inst.proprietario)}, timeout=150)
        if r.get("sucesso") or code == 404:
            _atualizar(inst_id, estado="EXCLUIDA", reserva_ativa=False, ip=None,
                       mensagem=r.get("mensagem") or "VM já não existia no host; registro encerrado.")
            return _finalizar_tarefa(tarefa_id, user, nome_acao, "CONCLUIDA", r.get("mensagem") or "Excluída.",
                                     f"instancia={inst.nome} uuid={inst.vm_uuid}")
        _atualizar(inst_id, estado="DESCONHECIDO", mensagem=r.get("erro", "")[:500])
        return _finalizar_tarefa(tarefa_id, user, nome_acao, "DESCONHECIDO" if r.get("timeout") else "FALHA",
                                 r.get("erro", "Falha ao excluir."), f"instancia={inst.nome}")


# ------------------------------------------------------------------ reconciliação (banco x host)
_ultima_reconciliacao = [0.0]


def reconciliar(forcar=False):
    """Compara LabInstancia com o inventário do host e corrige estados após queda/timeout."""
    if not forcar and time.time() - _ultima_reconciliacao[0] < 15:
        return None
    inv = inventario(max_idade=0 if forcar else 4)
    if inv is None:
        return {"sucesso": False, "erro": "Agente do host indisponível; estados mantidos (ausência de resposta não é desligamento)."}
    _ultima_reconciliacao[0] = time.time()
    vms = {v["uuid"]: v for v in inv["instancias"]}
    por_op = {v["marca"].get("operacao_id"): v for v in inv["instancias"]}
    agora = timezone.now()
    parado_ha = agora - timedelta(minutes=4)      # transição sem progresso há 4 min = fluxo morreu
    ajustes = []
    for i in LabInstancia.objects.exclude(estado__in=("EXCLUIDA",)):
        vm = vms.get(i.vm_uuid) if i.vm_uuid else por_op.get(str(i.operacao_id))
        travada = i.estado in LabInstancia.TRANSITORIOS and i.atualizada_em < parado_ha
        if i.estado == "FALHA" and not vm:
            continue
        if vm and not i.vm_uuid and (i.estado in ("DESCONHECIDO", "FALHA") or travada):
            # Clone de uma criação interrompida (ex.: agente caiu durante o clonevm e o agente o
            # marcou pelo diário ao voltar). Nunca foi configurado: adota pela operacao_id e remove
            # só esse clone, liberando a reserva (seção 8.3.1, passo 9).
            _atualizar(i.id, vm_uuid=vm["uuid"], mac=vm["mac"], estado="EM_EXCLUSAO", reserva_ativa=False,
                       mensagem="Reconciliação: criação interrompida; removendo o clone parcial desta operação.")
            _em_segundo_plano(_remover_clone_parcial, i.id)
            ajustes.append(f"{i.nome}: clone parcial {vm['uuid'][:8]} adotado pela operacao_id e em remoção")
            continue
        if not vm:
            if i.estado == "EM_EXCLUSAO" or (i.vm_uuid and i.estado != "SOLICITADA"):
                novo = "EXCLUIDA" if i.estado == "EM_EXCLUSAO" else "FALHA"
                _atualizar(i.id, estado=novo, reserva_ativa=False, ip=None,
                           mensagem="Reconciliação: a VM não existe mais no host.")
                ajustes.append(f"{i.nome}: {i.estado} -> {novo} (VM ausente)")
            elif travada or i.estado == "DESCONHECIDO":
                _atualizar(i.id, estado="FALHA", reserva_ativa=False,
                           mensagem="Reconciliação: provisionamento interrompido antes do clone; reserva liberada.")
                ajustes.append(f"{i.nome}: {i.estado} -> FALHA (sem clone)")
            continue
        if not i.vm_uuid:   # clone criado, mas o banco não soube (queda no meio): adota pela operacao_id
            _atualizar(i.id, vm_uuid=vm["uuid"], mac=vm["mac"])
            ajustes.append(f"{i.nome}: clone {vm['uuid'][:8]} adotado pela operacao_id")
        ligada = vm["estado"] == "running"
        if i.estado == "FALHA":
            ajustes.append(f"{i.nome}: em FALHA mas a VM existe no host (exclua pelo console)")
            _atualizar(i.id, estado="DESLIGADA" if not ligada else "DESCONHECIDO", reserva_ativa=ligada)
        elif ligada and i.estado in ("DESLIGADA", "DESCONHECIDO") or (ligada and travada and i.estado != "DISPONIVEL"):
            _atualizar(i.id, estado="INICIANDO", reserva_ativa=True, mensagem="Reconciliação: VM ligada no host; conferindo RDP.")
            ajustes.append(f"{i.nome}: {i.estado} -> INICIANDO")
        elif not ligada and i.estado in ("DISPONIVEL", "INICIANDO", "DESCONHECIDO", "DESLIGANDO") and (
                i.estado != "INICIANDO" or travada or vm["estado"] in ("poweroff", "aborted")):
            if i.estado == "INICIANDO" and not travada and vm["estado"] == "poweroff" and i.atualizada_em > agora - timedelta(seconds=40):
                continue   # acabou de pedir o início; o agente ainda está ligando
            _atualizar(i.id, estado="DESLIGADA", reserva_ativa=False, ip=None,
                       mensagem=f"Reconciliação: VM {vm['estado']} no host.")
            ajustes.append(f"{i.nome}: {i.estado} -> DESLIGADA")
    conhecidos = set(LabInstancia.objects.exclude(vm_uuid="").values_list("vm_uuid", flat=True))
    orfas = [v for v in inv["instancias"] if v["uuid"] not in conhecidos
             and not LabInstancia.objects.filter(operacao_id=v["marca"].get("operacao_id") or uuid.UUID(int=0)).exists()]
    return {"sucesso": True, "ajustes": ajustes, "orfas": [{"nome": v["nome"], "uuid": v["uuid"], "estado": v["estado"]} for v in orfas]}


def _conferir_iniciando():
    """Polling da tela: instâncias INICIANDO cujo fluxo já terminou sem RDP continuam sendo testadas."""
    limite = timezone.now() - timedelta(seconds=PRONTIDAO_S + 20)
    for i in LabInstancia.objects.filter(estado="INICIANDO", atualizada_em__lt=limite).exclude(mac=""):
        ip = i.ip or descobrir_ip(i.mac)
        if ip and rdp_pronto(ip, timeout=2):
            _atualizar(i.id, ip=ip, estado="DISPONIVEL", disponivel_em=timezone.now(),
                       mensagem=f"Desktop pronto: handshake RDP confirmado em {ip}:3389.")
        else:
            _atualizar(i.id, mensagem="Aguardando o desktop remoto (RDP) responder...")


# ------------------------------------------------------------------ páginas e APIs
def pagina_lab(request):
    perfil = _perfil_user(request.user)
    registrar_auditoria(request.user, RECURSO, "ACESSO_PAGINA", "SUCESSO")
    return render(request, "console/lab.html", {"perfil": perfil, "perfis": PERFIS,
                                                "pool": POOL_RAM_MIB, "cota": COTA_INSTANCIAS})


def api_catalogo(request):
    imgs = catalogo()
    return JsonResponse({"sucesso": bool(imgs), "imagens": imgs,
                         "perfis": [{"id": k, **v} for k, v in PERFIS.items()],
                         "erro": None if imgs else "Catálogo indisponível (agente do host não respondeu)."})


def api_capacidade(request):
    inv = inventario()
    reservado = _reservado_mib()
    meus = _instancias_que_contam(request.user.username).count()
    medido_vms = {}
    if inv:
        for v in inv["instancias"]:
            if v.get("medido"):
                medido_vms[v["nome"]] = v["medido"]
    return JsonResponse({
        "sucesso": inv is not None,
        "erro": None if inv else "Agente do host não respondeu: medidas indisponíveis (dado desatualizado).",
        "atribuido": {"pool_ram_mib": POOL_RAM_MIB, "reservado_ram_mib": reservado,
                      "livre_ram_mib": max(POOL_RAM_MIB - reservado, 0),
                      "folga_host_mib": FOLGA_HOST_MIB,
                      "origem": "banco do console (soma da RAM dos perfis das instâncias ligadas ou ligando)"},
        "medido": inv["host"] if inv else None,
        "medido_instancias": medido_vms,
        "outras_vms": inv["outras_vms"] if inv else [],
        "cota": {"limite": COTA_INSTANCIAS, "usadas": meus},
    })


def api_tarefa(request, tarefa_id):
    t = TarefaOperacao.objects.filter(id=tarefa_id, recurso=RECURSO).first()
    if not t:
        return JsonResponse({"sucesso": False, "erro": "Tarefa não encontrada."}, status=404)
    perfil = _perfil_user(request.user)
    if t.usuario != request.user.username and perfil != "ADMIN":
        registrar_auditoria(request.user, RECURSO, "CONSULTA_TAREFA", "NEGADO", f"tarefa={tarefa_id}")
        return JsonResponse({"sucesso": False, "erro": "Acesso negado: a tarefa é de outro usuário."}, status=403)
    return JsonResponse({"sucesso": True, "tarefa_id": str(t.id), "acao": t.acao, "estado": t.estado,
                         "mensagem": t.mensagem, "criada_em": t.criada_em.isoformat()})


def api_instancias(request):
    perfil = _perfil_user(request.user)
    if request.method == "GET":
        rec = reconciliar()
        _conferir_iniciando()
        qs = LabInstancia.objects.exclude(estado="EXCLUIDA")
        if perfil != "ADMIN":
            qs = qs.filter(proprietario=request.user.username)
        inv = _cache["inventario"][1]
        medidas = {v["uuid"]: v.get("medido") for v in (inv or {}).get("instancias", [])}
        return JsonResponse({"sucesso": True, "instancias": [_ser(i, perfil, request.user.username, medidas) for i in qs],
                             "reconciliacao": rec, "agente_ok": inv is not None and time.time() - _cache["inventario"][0] < 30})
    if request.method != "POST":
        return JsonResponse({"sucesso": False, "erro": "Método inválido."}, status=405)
    return _solicitar(request, perfil)


def _solicitar(request, perfil):
    if perfil not in GRUPOS_ESCRITA:
        registrar_auditoria(request.user, RECURSO, "LAB_CRIAR", "NEGADO", f"perfil={perfil}")
        return JsonResponse({"sucesso": False, "erro": "Permissão insuficiente para solicitar desktop virtual."}, status=403)
    try:
        tarefa_id = uuid.UUID(request.POST.get("tarefa_id") or "")
    except ValueError:
        return JsonResponse({"sucesso": False, "erro": "tarefa_id inválido."}, status=400)
    # Idempotência: repetir o mesmo envio devolve a mesma instância, sem novo clone.
    existente = LabInstancia.objects.filter(operacao_id=tarefa_id).first()
    if existente:
        t = TarefaOperacao.objects.filter(id=tarefa_id).first()
        return JsonResponse({"sucesso": True, "repetida": True, "tarefa_id": str(tarefa_id),
                             "tarefa_estado": t.estado if t else "DESCONHECIDO",
                             "mensagem": f"Solicitação já registrada: {existente.nome} ({existente.get_estado_display()})."})
    imagem = (request.POST.get("imagem") or "").strip()
    perfil_vm = (request.POST.get("perfil") or "").strip()
    imgs = {i["id"] for i in catalogo()}
    if imagem not in imgs:
        return JsonResponse({"sucesso": False, "erro": "Imagem fora do catálogo (ou agente do host indisponível)."}, status=400)
    if perfil_vm not in PERFIS:
        return JsonResponse({"sucesso": False, "erro": "Perfil inválido."}, status=400)
    p = PERFIS[perfil_vm]
    inv = inventario(max_idade=0)
    if inv is None:
        return JsonResponse({"sucesso": False, "erro": "Agente do host indisponível: nada foi reservado."}, status=503)
    livre_host = inv["host"]["ram_disponivel_mib"]
    if livre_host < FOLGA_HOST_MIB:
        registrar_auditoria(request.user, RECURSO, "LAB_CRIAR", "FALHA",
                            f"recusada: host com {livre_host} MiB livres (mínimo {FOLGA_HOST_MIB})")
        return JsonResponse({"sucesso": False, "erro": (
            f"Memória insuficiente no host agora: {livre_host} MiB livres medidos; o console exige pelo menos "
            f"{FOLGA_HOST_MIB} MiB livres no Windows antes de ligar uma VM. Feche programas e tente de novo.")}, status=429)
    user = request.user
    curto = _usuario_curto(user)
    with transaction.atomic():
        # Trava de admissão: a primeira escrita da transação serializa reservas concorrentes.
        ctl, _ = LabControle.objects.get_or_create(id=1)
        LabControle.objects.filter(id=1).update(seq=F("seq") + 1)
        if _instancias_que_contam(user.username).count() >= COTA_INSTANCIAS:
            registrar_auditoria(user, RECURSO, "LAB_CRIAR", "FALHA", f"cota de {COTA_INSTANCIAS} instância(s) atingida")
            return JsonResponse({"sucesso": False, "erro": (
                f"Cota atingida: cada usuário pode ter {COTA_INSTANCIAS} instância(s). Exclua a atual para pedir outra.")},
                status=409)
        reservado = _reservado_mib()
        if reservado + p["ram_mib"] > POOL_RAM_MIB:
            registrar_auditoria(user, RECURSO, "LAB_CRIAR", "FALHA", f"capacidade: {reservado}+{p['ram_mib']}>{POOL_RAM_MIB} MiB")
            return JsonResponse({"sucesso": False, "erro": (
                f"Capacidade do laboratório esgotada: {reservado} de {POOL_RAM_MIB} MiB já reservados; "
                f"o perfil {perfil_vm} pede {p['ram_mib']} MiB. Aguarde alguém desligar ou excluir.")}, status=409)
        usados = set(LabInstancia.objects.filter(nome__startswith=f"LAB-{curto}-").values_list("nome", flat=True))
        n = next(k for k in range(1, 1000) if f"LAB-{curto}-{k}" not in usados)
        inst = LabInstancia.objects.create(
            operacao_id=tarefa_id, nome=f"LAB-{curto}-{n}", hostname=f"lab-{curto}-{n}", proprietario=user.username,
            imagem=imagem, perfil=perfil_vm, vcpu=p["vcpu"], ram_mib=p["ram_mib"], senha=_senha(),
            estado="SOLICITADA", reserva_ativa=True, mensagem="Capacidade reservada; aguardando o agente do host.")
        TarefaOperacao.objects.create(id=tarefa_id, usuario=user.username, recurso=RECURSO,
                                      acao="LAB_CRIAR", estado="EM_EXECUCAO")
    registrar_auditoria(user, RECURSO, "LAB_SOLICITAR", "SUCESSO",
                        f"instancia={inst.nome} imagem={imagem} perfil={perfil_vm} reservado={reservado + p['ram_mib']}/{POOL_RAM_MIB}MiB",
                        correlacao_id=tarefa_id)
    _em_segundo_plano(_fluxo_criar, inst.id, tarefa_id, user.id)
    return JsonResponse({"sucesso": True, "tarefa_id": str(tarefa_id), "tarefa_estado": "EM_EXECUCAO",
                         "instancia": str(inst.id),
                         "mensagem": f"Solicitação aceita: {inst.nome} ({p['vcpu']} vCPU, {p['ram_mib']} MiB) em criação. "
                                     f"Os dados de conexão aparecem quando o RDP responder."}, status=202)


def api_acao(request, inst_id):
    perfil = _perfil_user(request.user)
    if request.method != "POST":
        return JsonResponse({"sucesso": False, "erro": "Método inválido."}, status=405)
    acao = (request.POST.get("acao") or "").strip()
    if acao not in ("iniciar", "desligar", "excluir"):
        return JsonResponse({"sucesso": False, "erro": "Ação não permitida."}, status=400)
    inst = LabInstancia.objects.filter(id=inst_id).exclude(estado="EXCLUIDA").first()
    if not inst:
        return JsonResponse({"sucesso": False, "erro": "Instância não encontrada."}, status=404)
    if perfil not in GRUPOS_ESCRITA or (inst.proprietario != request.user.username and perfil != "ADMIN"):
        registrar_auditoria(request.user, RECURSO, f"LAB_{acao.upper()}", "NEGADO",
                            f"instancia={inst.nome} dono={inst.proprietario} perfil={perfil}")
        return JsonResponse({"sucesso": False, "erro": "Acesso negado: a instância é de outro usuário."}, status=403)
    try:
        tarefa_id = uuid.UUID(request.POST.get("tarefa_id") or "")
    except ValueError:
        return JsonResponse({"sucesso": False, "erro": "tarefa_id inválido."}, status=400)
    t = TarefaOperacao.objects.filter(id=tarefa_id).first()
    if t:
        return JsonResponse({"sucesso": t.estado == "CONCLUIDA", "repetida": True, "tarefa_id": str(t.id),
                             "tarefa_estado": t.estado, "mensagem": t.mensagem})
    if inst.estado in LabInstancia.TRANSITORIOS and inst.atualizada_em > timezone.now() - timedelta(minutes=4):
        return JsonResponse({"sucesso": False, "erro": f"{inst.nome} está em {inst.get_estado_display()}; aguarde terminar."}, status=409)
    if not inst.vm_uuid:
        if acao == "excluir":
            return _encerrar_sem_vm(request, inst, tarefa_id)
        return JsonResponse({"sucesso": False, "erro": "A instância não tem VM no host (use Excluir para encerrar o registro)."},
                            status=409)
    forcar = request.POST.get("forcar") == "1"
    with transaction.atomic():
        LabControle.objects.get_or_create(id=1)
        LabControle.objects.filter(id=1).update(seq=F("seq") + 1)
        inst.refresh_from_db()
        if acao == "iniciar":
            if inst.estado not in ("DESLIGADA", "DESCONHECIDO", "FALHA"):
                return JsonResponse({"sucesso": False, "erro": f"{inst.nome} já está {inst.get_estado_display().lower()}."}, status=409)
            reservado = _reservado_mib() - (inst.ram_mib if inst.reserva_ativa else 0)
            if reservado + inst.ram_mib > POOL_RAM_MIB:
                registrar_auditoria(request.user, RECURSO, "LAB_INICIAR", "FALHA", f"capacidade {reservado}+{inst.ram_mib}>{POOL_RAM_MIB}")
                return JsonResponse({"sucesso": False, "erro": f"Capacidade esgotada ({reservado}/{POOL_RAM_MIB} MiB reservados)."}, status=409)
            inv = _cache["inventario"][1]
            if inv and inv["host"]["ram_disponivel_mib"] < FOLGA_HOST_MIB:
                return JsonResponse({"sucesso": False, "erro": (
                    f"Memória insuficiente no host: {inv['host']['ram_disponivel_mib']} MiB livres medidos.")}, status=429)
            novo, reserva = "INICIANDO", True
        elif acao == "desligar":
            novo, reserva = "DESLIGANDO", inst.reserva_ativa
        else:
            novo, reserva = "EM_EXCLUSAO", inst.reserva_ativa
        LabInstancia.objects.filter(id=inst.id).update(estado=novo, reserva_ativa=reserva, atualizada_em=timezone.now(),
                                                       mensagem={"INICIANDO": "Ligando...", "DESLIGANDO": "Desligando (ACPI)...",
                                                                 "EM_EXCLUSAO": "Excluindo VM e disco diferencial..."}[novo])
        TarefaOperacao.objects.create(id=tarefa_id, usuario=request.user.username, recurso=RECURSO,
                                      acao=f"LAB_{acao.upper()}", estado="EM_EXECUCAO")
    _em_segundo_plano(_fluxo_acao, inst.id, tarefa_id, request.user.id, acao, forcar)
    return JsonResponse({"sucesso": True, "tarefa_id": str(tarefa_id), "tarefa_estado": "EM_EXECUCAO",
                         "mensagem": f"{acao.capitalize()} {inst.nome}: pedido enviado ao agente do host."}, status=202)


def _encerrar_sem_vm(request, inst, tarefa_id):
    LabInstancia.objects.filter(id=inst.id).update(estado="EXCLUIDA", reserva_ativa=False,
                                                   mensagem="Registro encerrado (não havia VM no host).")
    TarefaOperacao.objects.create(id=tarefa_id, usuario=request.user.username, recurso=RECURSO,
                                  acao="LAB_EXCLUIR", estado="CONCLUIDA", mensagem="Registro sem VM encerrado.")
    registrar_auditoria(request.user, RECURSO, "LAB_EXCLUIR", "SUCESSO", f"instancia={inst.nome} sem VM", correlacao_id=tarefa_id)
    return JsonResponse({"sucesso": True, "tarefa_id": str(tarefa_id), "tarefa_estado": "CONCLUIDA",
                         "mensagem": f"{inst.nome}: registro encerrado (não havia VM no host)."})


def api_reconciliar(request):
    perfil = _perfil_user(request.user)
    if request.method != "POST":
        return JsonResponse({"sucesso": False, "erro": "Método inválido."}, status=405)
    if perfil != "ADMIN":
        registrar_auditoria(request.user, RECURSO, "LAB_RECONCILIAR", "NEGADO", f"perfil={perfil}")
        return JsonResponse({"sucesso": False, "erro": "Só ADMIN pode reconciliar."}, status=403)
    r = reconciliar(forcar=True)
    registrar_auditoria(request.user, RECURSO, "LAB_RECONCILIAR", "SUCESSO" if r.get("sucesso") else "FALHA",
                        json.dumps(r, ensure_ascii=False)[:900])
    msg = (f"Reconciliação feita: {len(r.get('ajustes', []))} ajuste(s), {len(r.get('orfas', []))} VM(s) órfã(s)."
           if r.get("sucesso") else r.get("erro"))
    return JsonResponse({**r, "mensagem": msg}, status=200 if r.get("sucesso") else 503)
