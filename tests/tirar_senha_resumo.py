# Troca a senha do FTP no RESUMO_PROJETO_N2.md por uma referência ao arquivo de ambiente.
# Lê a senha do próprio arquivo de ambiente (não aparece em lugar nenhum). Backup em ~/arquivo-ftp-antigo/.
import os, re, shutil, sys, glob
home = os.path.expanduser("~")
alvos = [p for p in glob.glob(home + "/**/RESUMO_PROJETO_N2.md", recursive=True) if "/arquivo-ftp-antigo/" not in p]
print("arquivos:", alvos)
senha = None
for env in ("/etc/console-n2/console-n2.env", home + "/console-n2/.env"):
    try:
        for l in open(env):
            m = re.match(r"\s*(CONSOLE_FTP_SENHA|FTP_PASSWORD)\s*=\s*['\"]?(.*?)['\"]?\s*$", l)
            if m and m.group(2): senha = m.group(2); print("senha lida de", env, f"({len(senha)} caracteres)")
        if senha: break
    except Exception as e: print("não li", env, type(e).__name__)
if not senha: sys.exit("sem senha para procurar")
os.makedirs(home + "/arquivo-ftp-antigo", mode=0o700, exist_ok=True)
for p in alvos:
    s = open(p, encoding="utf-8").read(); n = s.count(senha)
    if n:
        shutil.copy2(p, home + "/arquivo-ftp-antigo/RESUMO_PROJETO_N2.md.com-senha")
        open(p, "w", encoding="utf-8").write(s.replace(senha, "<senha em /etc/console-n2/console-n2.env>"))
    print(p, "-> ocorrências trocadas:", n)
# confere o projeto inteiro
achou = []
for raiz, dirs, arqs in os.walk(home + "/console-n2"):
    dirs[:] = [d for d in dirs if d not in ("venv", ".git", "node_modules", "__pycache__")]
    for a in arqs:
        f = os.path.join(raiz, a)
        try:
            if senha in open(f, encoding="utf-8", errors="ignore").read(): achou.append(f)
        except Exception: pass
print("arquivos de ~/console-n2 que ainda contêm a senha:", achou or "nenhum")
