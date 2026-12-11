import uuid
from django.db import models
from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.dispatch import receiver

class AuditoriaEvento(models.Model):
    correlacao_id = models.CharField(max_length=36, default=uuid.uuid4, db_index=True)
    usuario = models.CharField(max_length=150)
    perfil = models.CharField(max_length=30)
    recurso = models.CharField(max_length=100)
    acao = models.CharField(max_length=100)
    resultado = models.CharField(max_length=30)
    detalhes = models.TextField(blank=True, default="")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-criado_em"]

    # Seção 7.3: a trilha só recebe inserções. Alterar ou apagar um evento pelo Django
    # levanta erro; no banco, os gatilhos da migração 0003 recusam UPDATE e DELETE.
    # Não é inviolável para quem administra o SQLite ou o sistema operacional.
    def save(self, *args, **kwargs):
        if self.pk is not None and AuditoriaEvento.objects.filter(pk=self.pk).exists():
            raise PermissionError("Eventos de auditoria não podem ser alterados.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Eventos de auditoria não podem ser excluídos.")

class TarefaOperacao(models.Model):
    ESTADOS = [
        ("SOLICITADA", "Solicitada"),
        ("EM_EXECUCAO", "Em execução"),
        ("CONCLUIDA", "Concluída"),
        ("FALHA", "Falha"),
        ("DESCONHECIDO", "Resultado desconhecido"),
    ]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    usuario = models.CharField(max_length=150)
    servidor = models.CharField(max_length=100, default="192.168.100.10")
    recurso = models.CharField(max_length=100)
    acao = models.CharField(max_length=100)
    estado = models.CharField(max_length=20, choices=ESTADOS, default="SOLICITADA")
    mensagem = models.TextField(blank=True, default="")
    criada_em = models.DateTimeField(auto_now_add=True)
    atualizada_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-criada_em"]


def criar_tarefa_idempotente(tarefa_id, **campos):
    """Cria a tarefa com o tarefa_id do navegador.

    Devolve (tarefa, False) quando criou, ou (existente, True) quando outro
    envio com o mesmo tarefa_id chegou antes, inclusive ao mesmo tempo: a
    violação de unicidade da chave primária vira "repetida" em vez de erro 500.
    """
    from django.db import IntegrityError, transaction
    try:
        with transaction.atomic():
            return TarefaOperacao.objects.create(id=tarefa_id, **campos), False
    except IntegrityError:
        existente = TarefaOperacao.objects.filter(id=tarefa_id).first()
        if existente is None:
            raise
        return existente, True


def resposta_repetida(tarefa):
    """Corpo JSON padrão para um envio repetido (mesmo tarefa_id)."""
    return {"sucesso": tarefa.estado == "CONCLUIDA", "repetida": True,
            "tarefa_id": str(tarefa.id), "tarefa_estado": tarefa.estado,
            "mensagem": tarefa.mensagem or ("Operação já em execução com este tarefa_id."
                                            if tarefa.estado == "EM_EXECUCAO" else "")}

def _perfil_user(user):
    if not user or not user.is_authenticated:
        return "ANONIMO"
    if user.is_superuser or user.groups.filter(name="ADMIN").exists():
        return "ADMIN"
    if user.groups.filter(name="OPERADOR").exists():
        return "OPERADOR"
    return "LEITOR"

def registrar_auditoria(user, recurso, acao, resultado, detalhes="", correlacao_id=None):
    if user is None:                      # ação do próprio sistema (reconciliação, expurgo)
        nome, perfil = "sistema", "SISTEMA"
    else:
        nome = user.username if user.is_authenticated else "anonimo"
        perfil = _perfil_user(user)
    AuditoriaEvento.objects.create(
        correlacao_id=str(correlacao_id or uuid.uuid4()),
        usuario=nome,
        perfil=perfil,
        recurso=recurso,
        acao=acao,
        resultado=resultado,
        detalhes=detalhes[:1000]
    )

@receiver(user_logged_in)
def auditar_login(sender, request, user, **kwargs):
    registrar_auditoria(user, "autenticacao", "LOGIN", "SUCESSO", f"IP: {request.META.get('REMOTE_ADDR', '-')}")

@receiver(user_logged_out)
def auditar_logout(sender, request, user, **kwargs):
    if user:
        registrar_auditoria(user, "autenticacao", "LOGOUT", "SUCESSO", "Sessão encerrada")


# Sprint 3 - Laboratório virtual
from .models_lab import LabControle, LabInstancia  # noqa: E402,F401
