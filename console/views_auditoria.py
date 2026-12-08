# ~/console-n2/console/views_auditoria.py
# Sprint 2.5 - Auditoria com filtros, paginação e exportação CSV (seções 4, 7 e 7.3).
# ADMIN consulta tudo; OPERADOR só as próprias ações; LEITOR é recusado (e a recusa é auditada).
# Somente leitura: nenhuma rota edita ou exclui eventos. O modelo é localizado pelos campos
# (recurso/acao/resultado) para não depender do nome da classe.

import csv
import datetime as dt
from urllib.parse import urlencode

from django.apps import apps
from django.core.paginator import Paginator
from django.db import models as m
from django.http import HttpResponse
from django.shortcuts import render

from .models import _perfil_user, registrar_auditoria

POR_PAGINA = 25
LIMITE_CSV = 5000


def _modelo():
    for mod in apps.get_app_config("console").get_models():
        nomes = {f.name for f in mod._meta.fields}
        if {"recurso", "acao", "resultado"} <= nomes:
            return mod
    raise LookupError("Modelo de auditoria não encontrado")


def _campo(mod, *candidatos, tipo=None):
    campos = {f.name: f for f in mod._meta.fields}
    for c in candidatos:
        if c in campos:
            return campos[c]
    if tipo:
        return next((f for f in mod._meta.fields if isinstance(f, tipo)), None)
    return None


def _mapa(mod):
    return {
        "data": _campo(mod, "data_hora", "instante", "criado_em", "data", "timestamp", "momento",
                       tipo=m.DateTimeField),
        "usuario": _campo(mod, "usuario", "user", "username", "autor"),
        "perfil": _campo(mod, "perfil", "papel"),
        "recurso": _campo(mod, "recurso"),
        "acao": _campo(mod, "acao"),
        "resultado": _campo(mod, "resultado"),
        "detalhes": _campo(mod, "detalhes", "detalhe", "descricao", "mensagem", "diferencas"),
        "correlacao": _campo(mod, "correlacao_id", "correlacao", "tarefa_id"),
    }


def _valor(obj, campo):
    if campo is None:
        return ""
    v = getattr(obj, campo.name, "")
    if isinstance(campo, m.ForeignKey):
        return getattr(v, "username", None) or str(v or "")
    if isinstance(v, dt.datetime):
        from django.utils import timezone
        return timezone.localtime(v).strftime("%d/%m/%Y %H:%M:%S") if timezone.is_aware(v) else v.strftime(
            "%d/%m/%Y %H:%M:%S")
    return "" if v is None else str(v)


def _filtro_usuario(campo, valor, exato=False):
    if isinstance(campo, m.ForeignKey):
        return {f"{campo.name}__username" + ("" if exato else "__icontains"): valor}
    return {campo.name + ("" if exato else "__icontains"): valor}


def _consulta(request, perfil):
    mod = _modelo()
    mp = _mapa(mod)
    qs = mod.objects.all()
    g = request.GET
    filtros = {k: (g.get(k) or "").strip()[:80] for k in ("usuario", "recurso", "acao", "resultado", "de", "ate", "q")}

    if perfil == "OPERADOR" and mp["usuario"] is not None:   # próprias ações, decidido no backend
        qs = qs.filter(**_filtro_usuario(mp["usuario"], request.user.username, exato=True))
        filtros["usuario"] = ""
    elif filtros["usuario"] and mp["usuario"] is not None:
        qs = qs.filter(**_filtro_usuario(mp["usuario"], filtros["usuario"]))

    for chave in ("recurso", "resultado"):
        if filtros[chave] and mp[chave] is not None:
            qs = qs.filter(**{mp[chave].name: filtros[chave]})
    if filtros["acao"] and mp["acao"] is not None:
        qs = qs.filter(**{mp["acao"].name + "__icontains": filtros["acao"]})
    if filtros["q"] and mp["detalhes"] is not None:
        qs = qs.filter(**{mp["detalhes"].name + "__icontains": filtros["q"]})
    for chave, op in (("de", "gte"), ("ate", "lte")):
        if filtros[chave] and mp["data"] is not None:
            try:
                dia = dt.date.fromisoformat(filtros[chave])
                qs = qs.filter(**{f"{mp['data'].name}__date__{op}": dia})
            except ValueError:
                filtros[chave] = ""
    ordem = "-" + (mp["data"].name if mp["data"] is not None else "pk")
    return mod, mp, qs.order_by(ordem, "-pk"), filtros


def _linhas(objs, mp):
    return [{k: _valor(o, c) for k, c in mp.items()} for o in objs]


def pagina_auditoria(request):
    perfil = _perfil_user(request.user)
    if perfil not in ("ADMIN", "OPERADOR"):
        registrar_auditoria(request.user, "auditoria", "ACESSO_PAGINA", "NEGADO", f"Perfil {perfil} bloqueado")
        return render(request, "console/auditoria_filtros.html", {"perfil": perfil, "negado": True}, status=403)

    mod, mp, qs, filtros = _consulta(request, perfil)
    ativos = {k: v for k, v in filtros.items() if v}

    if request.GET.get("formato") == "csv":
        registrar_auditoria(request.user, "auditoria", "EXPORTAR", "SUCESSO",
                            f"CSV filtros={ativos or 'nenhum'} (máx. {LIMITE_CSV})")
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="auditoria-{dt.datetime.now():%Y%m%d-%H%M%S}.csv"'
        resp.write("\ufeff")
        w = csv.writer(resp, delimiter=";")
        cab = ["data", "usuario", "perfil", "recurso", "acao", "resultado", "detalhes", "correlacao"]
        w.writerow(cab)
        for linha in _linhas(qs[:LIMITE_CSV], mp):
            # evita injeção de fórmula ao abrir no Excel/LibreOffice
            w.writerow([("'" + v) if v[:1] in ("=", "+", "-", "@") else v for v in (linha[c] for c in cab)])
        return resp

    if ativos:
        registrar_auditoria(request.user, "auditoria", "CONSULTA", "SUCESSO", f"filtros={ativos}")

    pagina = Paginator(qs, POR_PAGINA).get_page(request.GET.get("pagina"))
    base = mod.objects.all()
    opcoes = {}
    for chave in ("recurso", "resultado"):
        c = mp[chave]
        opcoes[chave] = list(base.order_by(c.name).values_list(c.name, flat=True).distinct()[:60]) if c else []
    return render(request, "console/auditoria_filtros.html", {
        "perfil": perfil, "negado": False, "pagina": pagina, "linhas": _linhas(pagina.object_list, mp),
        "filtros": filtros, "opcoes": opcoes, "qs": urlencode(ativos), "total": pagina.paginator.count,
        "escopo": "global" if perfil == "ADMIN" else "somente as suas ações",
    })
