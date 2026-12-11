# Testes automatizados do console (python manage.py test console.tests).
# Não falam com o agente, o BIND, o Postfix nem o Dovecot: esses pontos são
# substituídos por mocks, então rodam em qualquer máquina com o Django.
import imaplib
import json
import uuid
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase

from console import views, views_redes
from console.models import TarefaOperacao, criar_tarefa_idempotente


def _imap_cls(instancia):
    # o mock da classe precisa manter IMAP4.error, que a view captura
    cls = mock.MagicMock(return_value=instancia)
    cls.error = imaplib.IMAP4.error
    return cls


def _admin():
    return get_user_model().objects.create_superuser("admin_teste", "a@empresa.test", "x")


class IdempotenciaTarefaTests(TestCase):
    """RF-TAR-01: o mesmo tarefa_id não gera erro de banco nem reaplica a operação."""

    def setUp(self):
        self.rf = RequestFactory()
        self.user = _admin()

    def _post_dns(self, tid):
        req = self.rf.post("/api/dns/", {"op": "criar", "nome": "idem", "tipo": "A",
                                         "valor": "192.168.100.51", "ttl": "3600", "tarefa_id": tid})
        req.user = self.user
        return views_redes.api_dns(req)

    def test_criar_tarefa_idempotente_segunda_vez_e_repetida(self):
        tid = uuid.uuid4()
        t1, rep1 = criar_tarefa_idempotente(tid, usuario="u", recurso="dns", acao="DNS_CRIAR", estado="EM_EXECUCAO")
        t2, rep2 = criar_tarefa_idempotente(tid, usuario="u", recurso="dns", acao="DNS_CRIAR", estado="EM_EXECUCAO")
        self.assertFalse(rep1)
        self.assertTrue(rep2)
        self.assertEqual(t1.id, t2.id)
        self.assertEqual(TarefaOperacao.objects.filter(id=tid).count(), 1)

    def test_envio_simultaneo_responde_repetida_sem_chamar_agente(self):
        # Simula a corrida: o segundo envio passou pela checagem prévia antes de
        # o primeiro gravar a tarefa; quem decide é a chave primária.
        tid = str(uuid.uuid4())
        TarefaOperacao.objects.create(id=tid, usuario="admin_teste", recurso="dns",
                                      acao="DNS_CRIAR", estado="EM_EXECUCAO")
        checagem_vazia = mock.MagicMock()
        checagem_vazia.objects.filter.return_value.first.return_value = None
        checagem_vazia.objects.filter.return_value.exists.return_value = False
        with mock.patch.object(views_redes, "TarefaOperacao", checagem_vazia), \
             mock.patch.object(views_redes, "chamar_agente") as agente:
            resp = self._post_dns(tid)
        self.assertEqual(resp.status_code, 200)
        corpo = json.loads(resp.content)
        self.assertTrue(corpo["repetida"])
        self.assertEqual(corpo["tarefa_estado"], "EM_EXECUCAO")
        agente.assert_not_called()

    def test_reenvio_apos_concluida(self):
        tid = str(uuid.uuid4())
        with mock.patch.object(views_redes, "chamar_agente",
                               return_value=(200, {"sucesso": True, "mensagem": "Zona recarregada."})) as agente:
            r1 = self._post_dns(tid)
            r2 = self._post_dns(tid)
        self.assertEqual(r1.status_code, 200)
        self.assertTrue(json.loads(r2.content)["repetida"])
        self.assertEqual(agente.call_count, 1)


class EnvioEmailTests(TestCase):
    """RF-MAIL-01: senha errada não pode aparecer como sucesso."""

    def setUp(self):
        self.rf = RequestFactory()
        self.user = _admin()

    def _post(self, senha="certa"):
        req = self.rf.post("/api/email/enviar/", {"remetente": "aluno@empresa.test", "senha": senha,
                                                  "destinatario": "suporte@empresa.test",
                                                  "assunto": "Teste", "corpo": "Oi"})
        req.user = self.user
        return views.api_enviar_email(req)

    def test_senha_errada_avisa_e_nao_envia(self):
        imap = mock.MagicMock()
        imap.login.side_effect = imaplib.IMAP4.error("AUTHENTICATIONFAILED")
        with mock.patch.object(views.imaplib, "IMAP4", _imap_cls(imap)), \
             mock.patch.object(views.smtplib, "SMTP") as smtp:
            resp = self._post("errada")
        corpo = json.loads(resp.content)
        self.assertEqual(resp.status_code, 401)
        self.assertFalse(corpo["sucesso"])
        self.assertIn("Nada foi enviado", corpo["erro"])
        smtp.assert_not_called()

    def test_sem_senha_recusa(self):
        with mock.patch.object(views.smtplib, "SMTP") as smtp:
            resp = self._post("")
        self.assertEqual(resp.status_code, 400)
        smtp.assert_not_called()

    def test_envio_ok_grava_em_enviados(self):
        imap = mock.MagicMock()
        imap.append.return_value = ("OK", [b""])
        with mock.patch.object(views.imaplib, "IMAP4", _imap_cls(imap)), \
             mock.patch.object(views.smtplib, "SMTP") as smtp:
            resp = self._post()
        corpo = json.loads(resp.content)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(corpo["sucesso"])
        self.assertNotIn("aviso", corpo)
        smtp.return_value.sendmail.assert_called_once()
        self.assertEqual(imap.append.call_args[0][0], "Sent")

    def test_falha_ao_gravar_enviados_gera_aviso(self):
        imap = mock.MagicMock()
        imap.append.return_value = ("NO", [b"quota"])
        with mock.patch.object(views.imaplib, "IMAP4", _imap_cls(imap)), \
             mock.patch.object(views.smtplib, "SMTP"):
            resp = self._post()
        corpo = json.loads(resp.content)
        self.assertTrue(corpo["sucesso"])
        self.assertIn("NÃO foi gravada em Enviados", corpo["aviso"])


# ---------------------------------------------------------------------------
# Correções da revisão de 2026-12-10 (seções 5, 6, 7 e 7.3 do enunciado)
# ---------------------------------------------------------------------------
import importlib.util
import os
import subprocess
from datetime import timedelta

from django.contrib.auth.models import Group
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import Client
from django.utils import timezone

from console.models import AuditoriaEvento

HOST = {"HTTP_HOST": "127.0.0.1"}


def _usuario(nome, perfil):
    u = get_user_model().objects.create_user(nome, f"{nome}@empresa.test", "Senha-Teste-123")
    g, _ = Group.objects.get_or_create(name=perfil)
    u.groups.add(g)
    return u


def _carregar_autorizacao():
    caminho = os.path.join(os.path.dirname(__file__), "..", "infra", "console-agent", "autorizacao.py")
    spec = importlib.util.spec_from_file_location("autorizacao_agente", caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class UsuariosTests(TestCase):
    """Seção 7: só ADMIN cria usuários e atribui perfis; a recusa é auditada."""

    def setUp(self):
        self.c = Client(**HOST)
        self.admin = _admin()

    def test_leitor_e_operador_recebem_403(self):
        for nome, perfil in (("leit", "LEITOR"), ("oper", "OPERADOR")):
            self.c.force_login(_usuario(nome, perfil))
            self.assertEqual(self.c.get("/usuarios/").status_code, 403)
            r = self.c.post("/usuarios/", {"acao": "criar", "username": "intruso", "senha": "Senha-Forte-987",
                                           "perfil": "ADMIN"})
            self.assertEqual(r.status_code, 403)
        self.assertFalse(get_user_model().objects.filter(username="intruso").exists())
        self.assertEqual(AuditoriaEvento.objects.filter(recurso="usuarios", resultado="NEGADO").count(), 4)

    def test_admin_lista_e_cria_com_perfil(self):
        _usuario("existente", "OPERADOR")
        self.c.force_login(self.admin)
        r = self.c.get("/usuarios/")
        self.assertContains(r, "existente")
        r = self.c.post("/usuarios/", {"acao": "criar", "username": "novo.op", "senha": "Senha-Forte-987",
                                       "perfil": "OPERADOR"})
        self.assertEqual(r.status_code, 302)
        novo = get_user_model().objects.get(username="novo.op")
        self.assertTrue(novo.groups.filter(name="OPERADOR").exists())
        self.assertNotEqual(novo.password, "Senha-Forte-987")          # guardada como hash
        ev = AuditoriaEvento.objects.get(acao="USUARIO_CRIAR")
        self.assertNotIn("Senha-Forte-987", ev.detalhes)

    def test_admin_troca_perfil_e_nao_altera_o_proprio(self):
        alvo = _usuario("alvo", "LEITOR")
        self.c.force_login(self.admin)
        self.c.post("/usuarios/", {"acao": "perfil", "id": alvo.pk, "perfil": "OPERADOR"})
        self.assertTrue(alvo.groups.filter(name="OPERADOR").exists())
        self.assertFalse(alvo.groups.filter(name="LEITOR").exists())
        self.c.post("/usuarios/", {"acao": "desativar", "id": self.admin.pk})
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)

    def test_senha_fraca_e_perfil_invalido_recusados(self):
        self.c.force_login(self.admin)
        self.c.post("/usuarios/", {"acao": "criar", "username": "fraco", "senha": "123", "perfil": "LEITOR"})
        self.c.post("/usuarios/", {"acao": "criar", "username": "estranho", "senha": "Senha-Forte-987",
                                   "perfil": "ROOT"})
        self.assertFalse(get_user_model().objects.filter(username__in=["fraco", "estranho"]).exists())


class EstadoServicoTests(TestCase):
    """Seção 5: ativo, inativo, falha e desconhecido são estados distintos."""

    def _estado(self, saida=None, erro=None):
        r = subprocess.CompletedProcess([], 0, saida or "", "")
        with mock.patch.object(views.subprocess, "run", side_effect=erro, return_value=r):
            return views.estado_servico("vsftpd")[1]

    def test_mapeamento(self):
        self.assertEqual(self._estado("active\n"), "Ativo")
        self.assertEqual(self._estado("inactive\n"), "Inativo")
        self.assertEqual(self._estado("failed\n"), "Falha")
        self.assertEqual(self._estado("activating\n"), "Iniciando")
        self.assertEqual(self._estado(""), "Desconhecido")
        self.assertEqual(self._estado(erro=subprocess.TimeoutExpired("systemctl", 5)), "Desconhecido")


class ControleServicoTests(TestCase):
    """Seções 5 e 6: Apache não para pelo painel, concorrência e usuário enviado ao agente."""

    def setUp(self):
        self.c = Client(**HOST)
        self.c.force_login(_admin())

    def test_parar_apache_recusado_sem_chamar_agente(self):
        with mock.patch.object(views, "chamar_agente") as agente:
            r = self.c.post("/api/servico/controlar/", {"servico": "apache2", "acao": "stop"})
        self.assertEqual(r.status_code, 409)
        agente.assert_not_called()
        self.assertTrue(AuditoriaEvento.objects.filter(recurso="apache2", acao="SERVICE_STOP",
                                                       resultado="NEGADO").exists())

    def test_servico_fora_da_lista_recusado(self):
        with mock.patch.object(views, "chamar_agente") as agente:
            r = self.c.post("/api/servico/controlar/", {"servico": "cron", "acao": "stop"})
        self.assertEqual(r.status_code, 400)
        agente.assert_not_called()

    def test_operacao_concorrente_recusada(self):
        TarefaOperacao.objects.create(usuario="x", recurso="vsftpd", acao="SERVICE_RESTART", estado="EM_EXECUCAO")
        with mock.patch.object(views, "chamar_agente") as agente:
            r = self.c.post("/api/servico/controlar/", {"servico": "vsftpd", "acao": "stop"})
        self.assertEqual(r.status_code, 409)
        agente.assert_not_called()

    def test_reinicio_envia_usuario_ao_agente_e_timeout_vira_desconhecido(self):
        with mock.patch.object(views, "chamar_agente",
                               return_value=(504, {"sucesso": False, "timeout": True, "erro": "Timeout"})) as agente:
            r = self.c.post("/api/servico/controlar/", {"servico": "vsftpd", "acao": "restart"})
        self.assertEqual(json.loads(r.content)["tarefa_estado"], "DESCONHECIDO")
        self.assertEqual(agente.call_args.kwargs["user"].username, "admin_teste")

    def test_leitor_nao_controla(self):
        c = Client(**HOST)
        c.force_login(_usuario("leit2", "LEITOR"))
        with mock.patch.object(views, "chamar_agente") as agente:
            r = c.post("/api/servico/controlar/", {"servico": "vsftpd", "acao": "stop"})
        self.assertEqual(r.status_code, 403)
        agente.assert_not_called()


class FtpTests(TestCase):
    """Seção 5.1: nada fora do diretório permitido; operações auditadas."""

    def test_nome_seguro(self):
        for ruim in ("../etc/passwd", "a/b.txt", "..", "", "x\\y", ".oculto", "a\nb"):
            self.assertIsNone(views.nome_arquivo_seguro(ruim), ruim)
        self.assertEqual(views.nome_arquivo_seguro("relatorio-1.txt"), "relatorio-1.txt")

    def test_download_com_travessia_recusado_e_auditado(self):
        c = Client(**HOST)
        c.force_login(_admin())
        with mock.patch.object(views.ftplib, "FTP") as ftp:
            r = c.get("/api/ftp/baixar/", {"nome": "../../etc/passwd"})
        self.assertEqual(r.status_code, 400)
        ftp.assert_not_called()
        self.assertTrue(AuditoriaEvento.objects.filter(acao="FTP_DOWNLOAD", resultado="NEGADO").exists())

    def test_listagem_usa_o_protocolo_ftp(self):
        c = Client(**HOST)
        c.force_login(_admin())
        ftp = mock.MagicMock()
        ftp.mlsd.return_value = [("a.txt", {"type": "file", "size": "3"}), ("sub", {"type": "dir"})]
        ftp.retrbinary.side_effect = lambda cmd, cb: cb(b"abc")
        with mock.patch.object(views.ftplib, "FTP", return_value=ftp):
            corpo = json.loads(c.get("/api/ftp/listar/").content)
        self.assertEqual([a["nome"] for a in corpo["arquivos"]], ["a.txt"])
        self.assertEqual(corpo["arquivos"][0]["sha256"],
                         "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
        ftp.cwd.assert_called_with("arquivos")


class AuditoriaImutavelTests(TestCase):
    """Seção 7.3: a trilha só aceita inserções; expurgo só depois da retenção."""

    def setUp(self):
        self.ev = AuditoriaEvento.objects.create(usuario="u", perfil="ADMIN", recurso="dns", acao="DNS_CRIAR",
                                                 resultado="SUCESSO")

    def test_modelo_recusa_alterar_e_excluir(self):
        self.ev.resultado = "FALHA"
        with self.assertRaises(PermissionError):
            self.ev.save()
        with self.assertRaises(PermissionError):
            self.ev.delete()

    def test_banco_recusa_update_e_delete_diretos(self):
        if connection.vendor != "sqlite":
            self.skipTest("gatilhos só no SQLite")
        with self.assertRaises(DatabaseError), transaction.atomic():
            AuditoriaEvento.objects.filter(pk=self.ev.pk).update(resultado="FALHA")
        with self.assertRaises(DatabaseError), transaction.atomic():
            AuditoriaEvento.objects.filter(pk=self.ev.pk)._raw_delete(connection.alias)
        self.assertEqual(AuditoriaEvento.objects.get(pk=self.ev.pk).resultado, "SUCESSO")

    def test_expurgo_remove_so_o_que_passou_da_retencao(self):
        antigo = (timezone.now() - timedelta(days=200)).strftime("%Y-%m-%d %H:%M:%S")
        with connection.cursor() as cur:
            cur.execute("INSERT INTO console_auditoriaevento (correlacao_id, usuario, perfil, recurso, acao, "
                        "resultado, detalhes, criado_em) VALUES ('x', 'u', 'ADMIN', 'dns', 'ANTIGO', 'SUCESSO', '', %s)",
                        [antigo])
        call_command("expurgar_auditoria", stdout=open(os.devnull, "w"))
        self.assertFalse(AuditoriaEvento.objects.filter(acao="ANTIGO").exists())
        self.assertTrue(AuditoriaEvento.objects.filter(pk=self.ev.pk).exists())
        self.assertTrue(AuditoriaEvento.objects.filter(acao="EXPURGO").exists())


class AutorizacaoAgenteTests(TestCase):
    """Seção 2: o executor reaplica a matriz de permissões."""

    def setUp(self):
        self.a = _carregar_autorizacao().autorizar

    def test_matriz(self):
        self.assertIsNone(self.a("/service", {"servico": "ssh", "acao": "status"}, "LEITOR"))
        self.assertIsNotNone(self.a("/service", {"servico": "ssh", "acao": "stop"}, "LEITOR"))
        self.assertIsNotNone(self.a("/service", {"servico": "ssh", "acao": "stop"}, ""))   # sem cabeçalho
        self.assertIsNone(self.a("/service", {"servico": "ssh", "acao": "stop"}, "OPERADOR"))
        self.assertIsNone(self.a("/config", {"servico": "ssh"}, "LEITOR"))                 # modo ler
        self.assertIsNotNone(self.a("/config", {"servico": "ssh", "modo": "aplicar"}, "OPERADOR"))
        self.assertIsNone(self.a("/config", {"servico": "ssh", "modo": "aplicar"}, "ADMIN"))
        self.assertIsNone(self.a("/dns", {"op": "criar"}, "OPERADOR"))
        self.assertIsNotNone(self.a("/dns", {"op": "restaurar"}, "OPERADOR"))
        self.assertIsNotNone(self.a("/lb", {"op": "configurar"}, "OPERADOR"))
        self.assertIsNone(self.a("/lb", {"op": "backend"}, "OPERADOR"))
        self.assertIsNotNone(self.a("/hostname", {"op": "alterar"}, "OPERADOR"))


class ReconciliacaoLabTests(TestCase):
    """T-VDI-03: clone que terminou com o agente fora do ar é adotado e removido; reserva liberada."""

    def _inst(self, estado):
        from console.models_lab import LabInstancia
        return LabInstancia.objects.create(operacao_id=uuid.uuid4(), nome="LAB-admin-2", hostname="lab-admin-2",
                                           proprietario="admin", imagem="BASE-LINUX-v1", perfil="P1", vcpu=1,
                                           ram_mib=192, senha="abcd1234", estado=estado, reserva_ativa=True)

    def _inventario(self, inst):
        vm = {"nome": inst.nome, "uuid": "11111111-2222-3333-4444-555555555555", "estado": "poweroff",
              "mac": "08:00:27:00:00:01", "marca": {"projeto": "N2LAB", "operacao_id": str(inst.operacao_id),
                                                    "proprietario": "admin"}}
        return {"sucesso": True, "instancias": [vm], "host": {}}

    def test_clone_de_criacao_interrompida_e_removido(self):
        from console import views_lab
        from console.models_lab import LabInstancia
        for estado in ("DESCONHECIDO", "FALHA"):
            LabInstancia.objects.all().delete()
            inst = self._inst(estado)
            chamadas = []
            with mock.patch.object(views_lab, "inventario", return_value=self._inventario(inst)), \
                 mock.patch.object(views_lab, "_em_segundo_plano", side_effect=lambda fn, *a: fn(*a)), \
                 mock.patch.object(views_lab, "chamar_agente_vbox",
                                   side_effect=lambda rota, dados=None, timeout=60: chamadas.append((rota, dados))
                                   or (200, {"sucesso": True})):
                r = views_lab.reconciliar(forcar=True)
            inst.refresh_from_db()
            self.assertEqual(inst.estado, "FALHA", estado)
            self.assertFalse(inst.reserva_ativa)
            self.assertEqual(inst.vm_uuid, "11111111-2222-3333-4444-555555555555")
            self.assertEqual(chamadas[0][0], "/excluir")
            self.assertEqual(chamadas[0][1]["nome"], "LAB-admin-2")
            self.assertTrue(any("adotado" in a for a in r["ajustes"]))
            self.assertEqual(r["orfas"], [])
            self.assertTrue(AuditoriaEvento.objects.filter(acao="LAB_LIMPAR_PARCIAL", usuario="sistema").exists())
