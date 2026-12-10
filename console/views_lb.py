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
from .models import (TarefaOperacao, _perfil_user, criar_tarefa_idempotente, registrar_auditoria,
                     resposta_repetida)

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
        code, resp = chamar_agente("/lb", _payload(fonte, op), user=request.user)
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
        return JsonResponse(resposta_repetida(existente), status=200)

    # ---- impede operações concorrentes no módulo
    recente = timezone.now() - timedelta(seconds=60)
    if TarefaOperacao.objects.filter(recurso=RECURSO, estado="EM_EXECUCAO", criada_em__gte=recente).exists():
        return JsonResponse({"sucesso": False, "erro": "Já existe uma operação em execução neste módulo."}, status=409)

    dados = _payload(request.POST, op)
    t, repetida = criar_tarefa_idempotente(tarefa_id, usuario=request.user.username, recurso=RECURSO,
                                           acao=f"LB_{op.upper()}", estado="EM_EXECUCAO")
    if repetida:
        return JsonResponse(resposta_repetida(t), status=200)
    inicio = timezone.now()
    code, resp = chamar_agente("/lb", dados, timeout=30, user=request.user)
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
