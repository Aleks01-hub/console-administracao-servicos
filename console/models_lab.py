# ~/console-n2/console/models_lab.py
# Sprint 3 - Incremento 3: Laboratório virtual sob demanda (modelos).
# Importado no fim de console/models.py ("from .models_lab import *").
import uuid

from django.db import models


class LabControle(models.Model):
    """Linha única usada como trava da admissão: a transação que reserva capacidade
    começa atualizando esta linha, o que serializa as reservas concorrentes (SQLite
    trava o banco para escrita; em PostgreSQL seria um SELECT ... FOR UPDATE)."""
    seq = models.BigIntegerField(default=0)

    class Meta:
        verbose_name = "controle do laboratório"


class LabInstancia(models.Model):
    ESTADOS = [
        ("SOLICITADA", "Solicitada"),
        ("EM_CRIACAO", "Em criação"),
        ("INICIANDO", "Iniciando"),
        ("DISPONIVEL", "Disponível"),
        ("DESLIGANDO", "Desligando"),
        ("DESLIGADA", "Desligada"),
        ("EM_EXCLUSAO", "Em exclusão"),
        ("EXCLUIDA", "Excluída"),
        ("FALHA", "Falha"),
        ("DESCONHECIDO", "Desconhecido"),
    ]
    TRANSITORIOS = ("SOLICITADA", "EM_CRIACAO", "INICIANDO", "DESLIGANDO", "EM_EXCLUSAO")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    operacao_id = models.UUIDField(unique=True)          # = tarefa_id da criação (idempotência)
    nome = models.CharField(max_length=40, unique=True)   # LAB-<usuario>-<n>, também o nome da VM
    hostname = models.CharField(max_length=40)
    proprietario = models.CharField(max_length=150, db_index=True)
    imagem = models.CharField(max_length=40)
    perfil = models.CharField(max_length=8)
    vcpu = models.PositiveSmallIntegerField()
    ram_mib = models.PositiveIntegerField()
    senha = models.CharField(max_length=24)               # senha do usuário "aluno" desta instância
    vm_uuid = models.CharField(max_length=36, blank=True, default="")
    mac = models.CharField(max_length=17, blank=True, default="")
    ip = models.GenericIPAddressField(null=True, blank=True)
    estado = models.CharField(max_length=14, choices=ESTADOS, default="SOLICITADA", db_index=True)
    reserva_ativa = models.BooleanField(default=False)    # segura RAM do pool enquanto ligada/ligando
    mensagem = models.CharField(max_length=500, blank=True, default="")
    criada_em = models.DateTimeField(auto_now_add=True)
    atualizada_em = models.DateTimeField(auto_now=True)
    disponivel_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-criada_em"]
        verbose_name = "instância do laboratório"

    def __str__(self):
        return f"{self.nome} ({self.estado})"
