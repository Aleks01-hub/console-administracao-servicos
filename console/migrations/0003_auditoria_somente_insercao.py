# Seção 7.3 - auditoria só aceita inserção. Gatilhos no SQLite recusam UPDATE e DELETE
# em console_auditoriaevento, inclusive por QuerySet.update()/delete(), que não passam
# pelo save()/delete() do modelo. A única exclusão aceita é a de eventos com mais de
# 180 dias (retenção do doc 04 §4.4), feita por `manage.py expurgar_auditoria`. Quem administra o arquivo do banco ainda pode
# remover os gatilhos: a proteção vale para o painel e para a aplicação, não contra root.
from django.db import migrations

GATILHOS = [
    """CREATE TRIGGER IF NOT EXISTS auditoria_sem_update
       BEFORE UPDATE ON console_auditoriaevento
       BEGIN SELECT RAISE(ABORT, 'auditoria: eventos nao podem ser alterados'); END;""",
    """CREATE TRIGGER IF NOT EXISTS auditoria_sem_delete
       BEFORE DELETE ON console_auditoriaevento
       WHEN OLD.criado_em >= datetime('now', '-180 days')
       BEGIN SELECT RAISE(ABORT, 'auditoria: eventos com menos de 180 dias nao podem ser excluidos'); END;""",
]
REMOVER = ["DROP TRIGGER IF EXISTS auditoria_sem_update;", "DROP TRIGGER IF EXISTS auditoria_sem_delete;"]


def _executar(comandos):
    def aplicar(apps, schema_editor):
        if schema_editor.connection.vendor != "sqlite":
            return
        for sql in comandos:
            schema_editor.execute(sql)
    return aplicar


class Migration(migrations.Migration):
    dependencies = [("console", "0002_labcontrole_labinstancia")]
    operations = [migrations.RunPython(_executar(GATILHOS), _executar(REMOVER))]
