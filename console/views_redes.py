# ~/console-n2/console/views_redes.py
# Sprint 2 - Módulos DNS e DHCP do console (backend Django).
# O Django NÃO executa nada como root: valida perfil, registra tarefa/auditoria
# e delega ao agente local (127.0.0.1:9001), que aplica a lista permitida.
 
import uuid
from datetime import timedelta
 
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
 
from .agent_client import chamar_agente
from .models import (TarefaOperacao, _perfil_user, criar_tarefa_idempotente, registrar_auditoria,
                     resposta_repetida)
 
OPS_LEITURA = {"status", "listar", "logs", "versoes", "consultar", "validar"}
OPS_ESCRITA = {"criar", "alterar", "remover"}
OPS_ADMIN = {"restaurar"}
 
# Campos que o navegador pode enviar para cada módulo (o resto é descartado)
CAMPOS = {
    "dns": {"id", "nome", "tipo", "valor", "ttl", "versao", "linhas"},
    "dhcp": {"mac", "mac_original", "ip", "hostname", "versao", "linhas"},
}
 
 
def pagina_dns(request):
    perfil = _perfil_user(request.user)
    registrar_auditoria(request.user, "dns", "ACESSO_PAGINA", "SUCESSO")
    return render(request, "console/dns.html", {"perfil": perfil})
 
 
def pagina_dhcp(request):
    perfil = _perfil_user(request.user)
    registrar_auditoria(request.user, "dhcp", "ACESSO_PAGINA", "SUCESSO")
    return render(request, "console/dhcp.html", {"perfil": perfil})
 
 
def _payload(request, modulo, op):
    fonte = request.GET if request.method == "GET" else request.POST
    dados = {k: fonte.get(k) for k in CAMPOS[modulo] if fonte.get(k) not in (None, "")}
    dados["op"] = op
    return dados
 
 
def _api_modulo(request, modulo):
    rota = f"/{modulo}"
    fonte = request.GET if request.method == "GET" else request.POST
    op = (fonte.get("op") or "").strip()
    perfil = _perfil_user(request.user)
 
    # ---- leitura: qualquer perfil autenticado, sempre via GET
    if op in OPS_LEITURA:
        if request.method != "GET":
            return JsonResponse({"sucesso": False, "erro": "Use GET para consultas."}, status=405)
        code, resp = chamar_agente(rota, _payload(request, modulo, op), user=request.user)
        if op == "consultar":   # polling de status não é auditado, consultas explícitas sim
            registrar_auditoria(request.user, modulo, "CONSULTA", "SUCESSO" if resp.get("sucesso") else "FALHA",
                                f"{fonte.get('nome', '')} {fonte.get('tipo', '')} -> {resp.get('status_dns', '-')}")
        return JsonResponse(resp, status=code)
 
    if op not in OPS_ESCRITA | OPS_ADMIN:
        return JsonResponse({"sucesso": False, "erro": "Operação não permitida."}, status=400)
    if request.method != "POST":
        return JsonResponse({"sucesso": False, "erro": "Método inválido."}, status=405)
 
    # ---- autorização por perfil (verificada no backend a cada requisição)
    if perfil not in ("ADMIN", "OPERADOR") or (op in OPS_ADMIN and perfil != "ADMIN"):
        registrar_auditoria(request.user, modulo, op.upper(), "NEGADO", f"perfil={perfil}")
        return JsonResponse({"sucesso": False, "erro": "Permissão insuficiente para esta operação."}, status=403)
 
    # ---- idempotência: o navegador gera um UUID por envio; repetir não reaplica
    try:
        tarefa_id = uuid.UUID(request.POST.get("tarefa_id") or str(uuid.uuid4()))
    except ValueError:
        return JsonResponse({"sucesso": False, "erro": "tarefa_id inválido."}, status=400)
    existente = TarefaOperacao.objects.filter(id=tarefa_id).first()
    if existente:
        return JsonResponse(resposta_repetida(existente), status=200)
 
    # ---- impede operações concorrentes no mesmo módulo
    recente = timezone.now() - timedelta(seconds=60)
    if TarefaOperacao.objects.filter(recurso=modulo, estado="EM_EXECUCAO", criada_em__gte=recente).exists():
        return JsonResponse({"sucesso": False, "erro": "Já existe uma operação em execução neste módulo."}, status=409)
 
    dados = _payload(request, modulo, op)
    # dois envios simultâneos com o mesmo tarefa_id passam pela checagem acima;
    # a chave primária decide quem executa e o outro recebe "repetida"
    t, repetida = criar_tarefa_idempotente(tarefa_id, usuario=request.user.username, recurso=modulo,
                                           acao=f"{modulo.upper()}_{op.upper()}", estado="EM_EXECUCAO")
    if repetida:
        return JsonResponse(resposta_repetida(t), status=200)
    inicio = timezone.now()
    code, resp = chamar_agente(rota, dados, timeout=30, user=request.user)
    duracao = (timezone.now() - inicio).total_seconds()
 
    if resp.get("timeout"):
        t.estado = "DESCONHECIDO"
    else:
        t.estado = "CONCLUIDA" if resp.get("sucesso") else "FALHA"
    t.mensagem = (resp.get("mensagem") or resp.get("erro") or "")[:500]
    t.save()
 
    alvo = {k: v for k, v in dados.items() if k != "op"}
    registrar_auditoria(request.user, modulo, t.acao,
                        {"CONCLUIDA": "SUCESSO", "FALHA": "FALHA"}.get(t.estado, "DESCONHECIDO"),
                        f"alvo={alvo} | {t.mensagem} | duracao={duracao:.1f}s", correlacao_id=t.id)
    return JsonResponse({**resp, "tarefa_id": str(t.id), "tarefa_estado": t.estado}, status=code)
 
 
def api_dns(request):
    return _api_modulo(request, "dns")
 
 
def api_dhcp(request):
    return _api_modulo(request, "dhcp")
