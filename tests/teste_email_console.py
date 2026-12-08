# T-BASE e-mail após a correção 5b7c65a: senha errada não envia; senha certa entrega e grava Enviados.
# Rodado no Debian como aleks, com a senha do aluno lida sem eco (read -rs S; export S):
#   cd ~/console-n2 && CONSOLE_HTTPS=1 venv/bin/python manage.py shell < ~/teste_email_console.py
# Nenhuma senha é impressa; o admin entra por force_login.
import imaplib, json, os, time, uuid
from django.test import Client
from django.contrib.auth import get_user_model

SENHA = os.environ.get("S", "")
ADMIN = get_user_model().objects.get(username="admin")
c = Client(HTTP_HOST="console.empresa.test", secure=True, raise_request_exception=False)
c.force_login(ADMIN)

def enviados_aluno():
    m = imaplib.IMAP4("192.168.100.10", 143)
    m.login("aluno", SENHA)
    res, _ = m.select("Sent", readonly=True)
    total, assuntos = 0, []
    if res == "OK":
        _, d = m.search(None, "ALL")
        ids = d[0].split()
        total = len(ids)
        for i in ids[-3:]:
            _, h = m.fetch(i, "(BODY[HEADER.FIELDS (SUBJECT)])")
            assuntos.append(h[0][1].decode(errors="ignore").strip())
    m.logout()
    return total, assuntos

def enviar(senha, assunto):
    r = c.post("/api/email/enviar/", {"remetente": "aluno@empresa.test", "senha": senha,
                                      "destinatario": "suporte@empresa.test", "assunto": assunto,
                                      "corpo": "Reteste do console N2 apos a correcao 5b7c65a."})
    try:
        return r.status_code, json.loads(r.content)
    except ValueError:
        return r.status_code, {"erro": "resposta não JSON"}

print("=" * 70)
print("T-BASE e-mail (aluno -> suporte) apos a correcao 5b7c65a")
antes, _ = enviados_aluno()
print("Enviados do aluno antes:", antes)

tag = uuid.uuid4().hex[:6]
st, d = enviar("senha-errada-de-teste", f"Reteste senha errada {tag}")
print(f"1) senha errada: HTTP {st} sucesso={d.get('sucesso')} msg={d.get('erro') or d.get('mensagem')!r}")
depois1, _ = enviados_aluno()
print("   Enviados do aluno depois:", depois1, "(esperado igual)")

time.sleep(1)
st, d = enviar(SENHA, f"Reteste N2 Console {tag}")
print(f"2) senha certa:  HTTP {st} sucesso={d.get('sucesso')} aviso={d.get('aviso')!r} msg={d.get('mensagem') or d.get('erro')!r}")
time.sleep(2)
depois2, ultimos = enviados_aluno()
print("   Enviados do aluno depois:", depois2, "(esperado +1)")
print("   ultimos assuntos em Enviados:", ultimos)

ok = depois1 == antes and depois2 == antes + 1 and any(tag in a for a in ultimos)
print("RESULTADO:", "OK - senha errada recusada sem envio; senha certa entregue e gravada em Enviados" if ok else "VERIFICAR")
print("=" * 70)
