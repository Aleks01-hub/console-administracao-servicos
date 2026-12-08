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
