import os
import io
import time
import ftplib
import smtplib
import imaplib
import hashlib
import subprocess
import urllib.request
from django.shortcuts import render
from django.http import JsonResponse, HttpResponse

def obter_perfil_usuario(user):
    if not user.is_authenticated:
        return "ANONIMO"
    if user.is_superuser or user.groups.filter(name="ADMIN").exists():
        return "ADMIN"
    if user.groups.filter(name="OPERADOR").exists():
        return "OPERADOR"
    return "LEITOR"

def pode_escrever(user):
    return obter_perfil_usuario(user) in ["ADMIN", "OPERADOR"]

def pode_alterar_hostname(user):
    return obter_perfil_usuario(user) == "ADMIN"

def _ctx(request):
    return {
        "usuario": request.user,
        "perfil": obter_perfil_usuario(request.user),
        "pode_escrever": pode_escrever(request.user),
        "pode_alterar_hostname": pode_alterar_hostname(request.user),
    }

def index(request):
    return render(request, "console/dashboard.html", _ctx(request))

def pagina_arquivos(request):
    return render(request, "console/arquivos.html", _ctx(request))

def pagina_email(request):
    return render(request, "console/email.html", _ctx(request))

def pagina_ssh(request):
    return render(request, "console/ssh.html", _ctx(request))

def pagina_usuarios(request):
    return render(request, "console/usuarios.html", _ctx(request))

def _ler_cpu():
    def s():
        v = [int(x) for x in open("/proc/stat").readline().split()[1:8]]
        return sum(v), v[3] + v[4]
    t1, i1 = s()
    time.sleep(0.15)
    t2, i2 = s()
    return round((1 - (i2 - i1) / max(t2 - t1, 1)) * 100, 1)

def _ler_ram():
    m = {l.split(":")[0]: int(l.split()[1]) for l in open("/proc/meminfo")}
    tot = round(m["MemTotal"] / 1048576, 1)
    uso = round((m["MemTotal"] - m.get("MemAvailable", m["MemFree"])) / 1048576, 1)
    return uso, tot

def api_metricas(request):
    cpu_uso = _ler_cpu()
    ram_usada, ram_total = _ler_ram()
    caminho_disc = "/srv/portal/arquivos" if os.path.exists("/srv/portal/arquivos") else "/"
    st = os.statvfs(caminho_disc)
    disco_total = round((st.f_blocks * st.f_frsize) / (1024**3), 1)
    disco_usado = round(((st.f_blocks - st.f_bfree) * st.f_frsize) / (1024**3), 1)
    seg = int(float(open("/proc/uptime").read().split()[0]))
    uptime = f"{seg // 3600} h {(seg % 3600) // 60} m"
    lat = 0.0
    for url in ["http://site.empresa.test/", "http://192.168.100.10/"]:
        try:
            t0 = time.time()
            urllib.request.urlopen(url, timeout=2)
            lat = round((time.time() - t0) * 1000, 1)
            break
        except Exception:
            pass

    mapa = [
        ("Apache • HTTP", "apache2", 80),
        ("vsftpd • FTP", "vsftpd", 21),
        ("Postfix • SMTP", "postfix", 25),
        ("Dovecot • IMAP", "dovecot", 143),
        ("OpenSSH • SSH", "ssh", 22)
    ]
    servicos = []
    for nome, unit, porta in mapa:
        r = subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True)
        servicos.append({
            "nome": nome,
            "estado": "Ativo" if r.stdout.strip() == "active" else "Inativo",
            "porta": porta,
            "ultimo_teste": "agora"
        })
    logs = []
    out = subprocess.run(
        ["journalctl", "-u", "apache2", "-u", "vsftpd", "-u", "postfix", "-u", "dovecot", "-u", "ssh", "-n", "6", "--no-pager", "-o", "short"],
        capture_output=True, text=True
    ).stdout
    for l in out.strip().splitlines()[-6:]:
        p = l.split()
        if len(p) >= 5:
            logs.append({"hora": p[2], "servico": p[4].rstrip(":"), "msg": " ".join(p[5:])})

    return JsonResponse({
        "sucesso": True,
        "cpu_uso": cpu_uso,
        "ram_usada": ram_usada,
        "ram_total": ram_total,
        "disco_usado": disco_usado,
        "disco_total": disco_total,
        "uptime": uptime,
        "latencia_http": lat,
        "servicos": servicos,
        "logs": logs
    })

def api_listar_arquivos(request):
    base = "/srv/portal/arquivos"
    arqs = []
    if os.path.exists(base):
        for n in sorted(os.listdir(base)):
            c = os.path.join(base, n)
            if os.path.isfile(c):
                arqs.append({
                    "nome": n,
                    "tamanho": f"{os.path.getsize(c)/1024:.1f} KB",
                    "sha256": hashlib.sha256(open(c, "rb").read()).hexdigest(),
                    "url_http": f"http://site.empresa.test/arquivos/{n}"
                })
    return JsonResponse({"sucesso": True, "arquivos": arqs})

def api_upload_ftp(request):
    if request.method != "POST":
        return JsonResponse({"sucesso": False, "erro": "Método inválido"}, status=405)
    if not pode_escrever(request.user):
        return JsonResponse({"sucesso": False, "erro": "Acesso negado: Perfil LEITOR não possui permissão para upload."}, status=403)
    arq = request.FILES.get("arquivoInput") or request.FILES.get("arquivo")
    if not arq:
        return JsonResponse({"sucesso": False, "erro": "Nenhum arquivo enviado."}, status=400)
    try:
        ftp = ftplib.FTP("192.168.100.10", timeout=10)
        ftp.login(os.environ.get("CONSOLE_FTP_USUARIO", ""), os.environ.get("CONSOLE_FTP_SENHA", ""))
        try:
            ftp.cwd("arquivos")
        except Exception:
            pass
        ftp.storbinary(f"STOR {arq.name}", arq)
        ftp.quit()
        return JsonResponse({"sucesso": True, "mensagem": "Upload realizado com sucesso!", "arquivo": arq.name})
    except Exception as e:
        return JsonResponse({"sucesso": False, "erro": str(e)}, status=500)

def api_baixar_ftp(request):
    nome = request.GET.get("nome")
    if not nome:
        return JsonResponse({"sucesso": False, "erro": "Nome não informado."}, status=400)
    try:
        buf = io.BytesIO()
        ftp = ftplib.FTP("192.168.100.10", timeout=10)
        ftp.login(os.environ.get("CONSOLE_FTP_USUARIO", ""), os.environ.get("CONSOLE_FTP_SENHA", ""))
        try:
            ftp.cwd("arquivos")
        except Exception:
            pass
        ftp.retrbinary(f"RETR {nome}", buf.write)
        ftp.quit()
        resp = HttpResponse(buf.getvalue(), content_type="application/octet-stream")
        resp["Content-Disposition"] = f'attachment; filename="{nome}"'
        return resp
    except Exception as e:
        return JsonResponse({"sucesso": False, "erro": str(e)}, status=404)

def api_ler_emails(request):
    if request.method != "POST":
        return JsonResponse({"sucesso": False, "erro": "Método não permitido."}, status=405)
    
    usuario = request.POST.get("usuario", "").strip()
    senha = request.POST.get("senha", "").strip()
    caixa = request.POST.get("caixa", "INBOX").strip()

    if not usuario or not senha:
        return JsonResponse({"sucesso": False, "erro": "Informe usuário e senha."}, status=400)

    user_imap = usuario.split("@")[0]

    try:
        mail = imaplib.IMAP4("192.168.100.10", 143)
        mail.login(user_imap, senha)

        target_box = caixa
        if caixa.upper() in ["ENVIADOS", "SENT"]:
            target_box = "Sent"

        res, _ = mail.select(target_box)
        if res != "OK" and target_box == "Sent":
            res, _ = mail.select("INBOX.Sent")
        if res != "OK":
            mail.logout()
            return JsonResponse({"sucesso": True, "emails": []})

        res, data = mail.search(None, "ALL")
        emails_lista = []

        if res == "OK" and data[0]:
            msg_ids = data[0].split()
            for msg_id in reversed(msg_ids[-20:]):
                _, msg_data = mail.fetch(msg_id, "(BODY[HEADER.FIELDS (FROM TO SUBJECT DATE)])")
                if msg_data and msg_data[0]:
                    raw_headers = msg_data[0][1].decode("utf-8", errors="ignore")
                    de = "-"
                    para = "-"
                    assunto = "(Sem assunto)"
                    for line in raw_headers.splitlines():
                        l_lower = line.lower()
                        if l_lower.startswith("from:"):
                            de = line[5:].strip()
                        elif l_lower.startswith("to:"):
                            para = line[3:].strip()
                        elif l_lower.startswith("subject:"):
                            assunto = line[8:].strip()
                    emails_lista.append({"de": de, "para": para, "assunto": assunto})

        mail.logout()
        return JsonResponse({"sucesso": True, "emails": emails_lista})
    except Exception as e:
        return JsonResponse({"sucesso": False, "erro": f"Erro IMAP: {str(e)}"}, status=500)

def api_enviar_email(request):
    if request.method != "POST":
        return JsonResponse({"sucesso": False, "erro": "Método não permitido."}, status=405)
    if not pode_escrever(request.user):
        return JsonResponse({"sucesso": False, "erro": "Acesso negado: Perfil LEITOR não pode enviar e-mails."}, status=403)

    remetente = request.POST.get("remetente", "").strip()
    senha = request.POST.get("senha", "").strip()
    destinatario = request.POST.get("destinatario", "").strip()
    assunto = request.POST.get("assunto", "").strip()
    corpo = request.POST.get("corpo", "").strip()

    if not remetente or not destinatario:
        return JsonResponse({"sucesso": False, "erro": "Remetente e destinatário são obrigatórios."}, status=400)
    if not senha:
        return JsonResponse({"sucesso": False, "erro": "Informe a senha do remetente."}, status=400)

    rem_full = remetente if "@" in remetente else f"{remetente}@empresa.test"
    dest_full = destinatario if "@" in destinatario else f"{destinatario}@empresa.test"

    msg = f"From: {rem_full}\r\nTo: {dest_full}\r\nSubject: {assunto}\r\n\r\n{corpo}".encode("utf-8")

    # 1) Autentica o remetente no IMAP ANTES de enviar: com senha errada nada é
    #    enviado e o console avisa, em vez de entregar a mensagem e perder a
    #    cópia em Enviados sem dizer nada.
    try:
        mail = imaplib.IMAP4("192.168.100.10", 143)
    except Exception as e:
        return JsonResponse({"sucesso": False, "erro": f"Erro IMAP: {e}. Nada foi enviado."}, status=502)
    try:
        mail.login(rem_full.split("@")[0], senha)
    except imaplib.IMAP4.error:
        try: mail.logout()
        except Exception: pass
        return JsonResponse({"sucesso": False,
                             "erro": "Usuário ou senha do remetente incorretos. Nada foi enviado."}, status=401)

    try:
        # 2) Entrega pelo SMTP
        try:
            smtp = smtplib.SMTP("192.168.100.10", 25, timeout=15)
            smtp.sendmail(rem_full, [dest_full], msg)
            smtp.quit()
        except Exception as e:
            return JsonResponse({"sucesso": False, "erro": f"Erro SMTP: {e}"}, status=500)

        # 3) Cópia em Enviados; se falhar, a mensagem já foi entregue e o console avisa
        try:
            try: mail.create("Sent")
            except Exception: pass
            res, _ = mail.append("Sent", "\\Seen", imaplib.Time2Internaldate(time.time()), msg)
            if res != "OK":
                raise imaplib.IMAP4.error(f"APPEND respondeu {res}")
        except Exception as e:
            return JsonResponse({"sucesso": True, "mensagem": "E-mail entregue ao destinatário.",
                                 "aviso": f"E-mail entregue, mas a cópia NÃO foi gravada em Enviados ({e})."})

        return JsonResponse({"sucesso": True, "mensagem": "E-mail enviado com sucesso e gravado em Enviados."})
    finally:
        try: mail.logout()
        except Exception: pass

_HOSTNAME_ORIGINAL = "servidor-n2-teste"

def api_ssh_hostname(request):
    if request.method == "POST":
        if not pode_alterar_hostname(request.user):
            return JsonResponse({"sucesso": False, "erro": "Acesso negado: Perfil OPERADOR/LEITOR não possui permissão para alterar o hostname."}, status=403)

        acao = request.POST.get("acao", "")
        if acao == "restaurar":
            novo = _HOSTNAME_ORIGINAL
        else:
            novo = (request.POST.get("novo_nome") or request.POST.get("hostname") or "").strip()

        if not novo:
            return JsonResponse({"sucesso": False, "erro": "Hostname não informado."}, status=400)

        try:
            _hostname_via_agente(novo, "run", texto=False)
            return JsonResponse({"sucesso": True, "mensagem": f"Hostname alterado com sucesso para: {novo}"})
        except Exception as e:
            return JsonResponse({"sucesso": False, "erro": str(e)}, status=500)

    try:
        res = subprocess.run(["hostnamectl", "--static"], capture_output=True, text=True)
        atual = res.stdout.strip()
    except Exception:
        atual = _HOSTNAME_ORIGINAL

    return JsonResponse({"sucesso": True, "hostname_atual": atual})


def api_remover_ftp(request):
    if request.method != "POST":
        return JsonResponse({"sucesso": False, "erro": "Método inválido."}, status=405)
    if not pode_escrever(request.user):
        return JsonResponse({"sucesso": False, "erro": "Acesso negado: Perfil LEITOR não pode remover arquivos."}, status=403)
    nome = os.path.basename((request.POST.get("nome") or "").strip())
    if not nome:
        return JsonResponse({"sucesso": False, "erro": "Arquivo não informado."}, status=400)
    try:
        ftp = ftplib.FTP("192.168.100.10", timeout=10)
        ftp.login(os.environ.get("CONSOLE_FTP_USUARIO", ""), os.environ.get("CONSOLE_FTP_SENHA", ""))
        ftp.cwd("arquivos")
        ftp.delete(nome)
        ftp.quit()
        return JsonResponse({"sucesso": True, "mensagem": f"Arquivo {nome} removido!"})
    except Exception as e:
        return JsonResponse({"sucesso": False, "erro": str(e)}, status=500)

from django.shortcuts import render
from .models import AuditoriaEvento, TarefaOperacao, registrar_auditoria, _perfil_user
from .agent_client import chamar_agente

def pagina_auditoria(request):
    perfil = _perfil_user(request.user)
    if perfil == "LEITOR":
        registrar_auditoria(request.user, "auditoria", "ACESSO_PAGINA", "NEGADO", "Perfil LEITOR bloqueado")
        return render(request, "console/auditoria.html", {"negado": True, "perfil": perfil}, status=403)
    eventos = AuditoriaEvento.objects.all() if perfil == "ADMIN" else AuditoriaEvento.objects.filter(usuario=request.user.username)
    return render(request, "console/auditoria.html", {"eventos": eventos[:100], "perfil": perfil, "negado": False})

def api_configurar_servico(request):
    servico = (request.GET.get("servico") or request.POST.get("servico") or "").strip()
    if request.method == "GET":
        code, resp = chamar_agente("/config", {"servico": servico, "modo": "ler"})
        return JsonResponse(resp, status=code)
    if not pode_alterar_hostname(request.user):
        registrar_auditoria(request.user, servico, "CONFIG_ALTERAR", "NEGADO", "Somente ADMIN altera configurações")
        return JsonResponse({"sucesso": False, "erro": "Apenas ADMIN pode alterar configurações."}, status=403)
    modo = (request.POST.get("modo") or "aplicar").strip()
    valor = request.POST.get("valor")
    tarefa = TarefaOperacao.objects.create(
        usuario=request.user.username, recurso=servico, acao=f"CONFIG_{modo.upper()}", estado="EM_EXECUCAO"
    )
    code, resp = chamar_agente("/config", {"servico": servico, "modo": modo, "valor": valor})
    tarefa.estado = "CONCLUIDA" if resp.get("sucesso") else "FALHA"
    tarefa.mensagem = resp.get("mensagem") or resp.get("erro") or ""
    tarefa.save()
    registrar_auditoria(
        request.user, servico, f"CONFIG_{modo.upper()}",
        "SUCESSO" if resp.get("sucesso") else "FALHA",
        f"valor={valor} | {tarefa.mensagem}", correlacao_id=tarefa.id
    )
    return JsonResponse({**resp, "tarefa_id": str(tarefa.id)}, status=code)

def api_controlar_servico(request):
    if request.method != "POST":
        return JsonResponse({"sucesso": False, "erro": "Método inválido."}, status=405)
    svc = (request.POST.get("servico") or "").strip()
    acao = (request.POST.get("acao") or "").strip()
    t = TarefaOperacao.objects.create(usuario=request.user.username, recurso=svc, acao=f"SERVICE_{acao.upper()}", estado="EM_EXECUCAO")
    code, resp = chamar_agente("/service", {"servico": svc, "acao": acao})
    t.estado = "DESCONHECIDO" if resp.get("timeout") else ("CONCLUIDA" if resp.get("sucesso") else "FALHA")
    t.mensagem = resp.get("erro") or f"Estado: {resp.get('estado', '-')}"
    t.save()
    registrar_auditoria(request.user, svc, t.acao, "SUCESSO" if resp.get("sucesso") else "FALHA", t.mensagem, correlacao_id=t.id)
    return JsonResponse({**resp, "tarefa_id": str(t.id), "tarefa_estado": t.estado}, status=code)

# P-03: credencial fora do código: valores em /etc/console-n2/console-n2.env e no .env do projeto (fora do Git).


# ==== P-06: hostname pelo agente local (sem sudo na aplicação web) ====
# A view não chama mais o hostnamectl com sudo: pede ao console-agent (root, 127.0.0.1:9001),
# que valida o nome (RFC 1123) e confere o resultado. Devolve o mesmo tipo que o subprocess
# devolvia, para o restante da view continuar igual.
def _hostname_via_agente(nome, variante="run", texto=True):
    import subprocess as _sp
    from .agent_client import chamar_agente as _chamar
    try:
        code, resp = _chamar("/hostname", {"op": "alterar", "hostname": str(nome)}, timeout=30)
    except Exception as e:  # agente fora do ar: falha controlada, sem traceback
        code, resp = 502, {"sucesso": False, "erro": f"Agente indisponível ({type(e).__name__})."}
    resp = resp if isinstance(resp, dict) else {}
    rc = 0 if (code == 200 and resp.get("sucesso")) else 1
    out = str(resp.get("mensagem", "")) if rc == 0 else ""
    err = "" if rc == 0 else str(resp.get("erro", "Falha no agente."))
    if not texto:
        out, err = out.encode(), err.encode()
    args = ["console-agent", "/hostname", str(nome)]
    if variante == "call":
        return rc
    if variante in ("check_call", "check_output"):
        if rc:
            raise _sp.CalledProcessError(rc, args, out, err)
        return 0 if variante == "check_call" else out
    return _sp.CompletedProcess(args, rc, out, err)
