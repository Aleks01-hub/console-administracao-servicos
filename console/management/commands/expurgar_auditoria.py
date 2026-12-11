# Retenção da auditoria (doc 04 §4.4): apaga eventos com mais de 180 dias.
# Roda no Debian, pelo usuário da aplicação:  python manage.py expurgar_auditoria [--simular]
# O gatilho do banco recusa apagar qualquer evento mais novo que isso.
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from console.models import AuditoriaEvento, TarefaOperacao

RETENCAO_DIAS = 180


class Command(BaseCommand):
    help = f"Apaga eventos de auditoria e tarefas com mais de {RETENCAO_DIAS} dias."

    def add_arguments(self, parser):
        parser.add_argument("--simular", action="store_true", help="Só conta, não apaga.")

    def handle(self, *args, **opts):
        # margem de 1 dia em relação ao gatilho para não esbarrar na borda do horário
        limite = timezone.now() - timedelta(days=RETENCAO_DIAS + 1)
        eventos = AuditoriaEvento.objects.filter(criado_em__lt=limite)
        tarefas = TarefaOperacao.objects.filter(criada_em__lt=limite)
        n_ev, n_ta = eventos.count(), tarefas.count()
        if not opts["simular"]:
            eventos._raw_delete(eventos.db)       # não passa pelo delete() do modelo, que sempre recusa
            tarefas.delete()
            AuditoriaEvento.objects.create(usuario="sistema", perfil="SISTEMA", recurso="auditoria",
                                           acao="EXPURGO", resultado="SUCESSO",
                                           detalhes=f"{n_ev} evento(s) e {n_ta} tarefa(s) anteriores a {limite:%Y-%m-%d}")
        self.stdout.write(f"{'Simulação: ' if opts['simular'] else ''}{n_ev} evento(s) e {n_ta} tarefa(s) "
                          f"anteriores a {limite:%Y-%m-%d}.")
