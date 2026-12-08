# 08 · Implantação, atualização e manual operacional

Cada bloco indica **máquina** e **usuário**. Valores entre `< >` são do ambiente.

## 1. Versões

| Componente | Versão | Como conferir |
|---|---|---|
| Debian | 13 (trixie) | `cat /etc/debian_version` |
| Python | 3.13 | `python3 --version` |
| Django | 6.1.2 (gunicorn 27.0.1, Python 3.13.5) | `pip show django` |
| BIND | 9.20.30-1~deb13u1 | `named -v` |
| Kea | 2.6.3-1+deb13u1 | `kea-dhcp4 -v` |
| Apache / vsftpd / Postfix / Dovecot / OpenSSH | 2.4.68 / 3.0.5 / 3.10.13 / 2.4.1 / OpenSSH 10.0p2 (Debian 13.6) | `apache2 -v`, `vsftpd -v`, `postconf mail_version`, `dovecot --version`, `ssh -V` |
| HAProxy | 3.0.11-1+deb13u5 | `haproxy -v` |
| VirtualBox | 7.2.16 (sobre Hyper-V) | `VBoxManage --version` (host) |
| Ubuntu cliente | 26.04 LTS | `lsb_release -ds` |

## 2. Implantação a partir de clone limpo

Pré-requisito: Debian com IP estático 192.168.100.10 em `enp0s8` e serviços da N1 funcionando (documentação da N1).

### 2.1 Aplicação (Debian, usuário `aleks`)
```bash
sudo apt install -y python3-venv git
git clone <URL_DO_REPOSITORIO> ~/console-n2
cd ~/console-n2
git checkout entrega-final-n2
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env && chmod 600 .env && nano .env      # preencher valores reais (seção 6 do doc 06)
python manage.py migrate
python manage.py createsuperuser                          # admin
python manage.py shell -c "from django.contrib.auth.models import Group; [Group.objects.get_or_create(name=n) for n in ('ADMIN','OPERADOR','LEITOR')]"
# criar operador e leitor pelo painel (Usuários) ou pelo /admin
python manage.py check
```

### 2.2 Agente local (Debian, `root` via `sudo`)
```bash
sudo install -d -m 0755 /opt/console-agent
sudo install -m 0755 infra/console-agent/*.py /opt/console-agent/
openssl rand -hex 32 | sudo tee /opt/console-agent/token.key >/dev/null
sudo chown root:aleks /opt/console-agent/token.key && sudo chmod 0640 /opt/console-agent/token.key
sudo install -m 0644 infra/systemd/console-agent.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now console-agent
systemctl is-active console-agent
```

### 2.3 DNS (Debian, `root`)
```bash
sudo apt install -y bind9 bind9-dnsutils
sudo cp -a /etc/bind /root/backup-bind-$(date +%F)
sudo cp infra/bind/named.conf.options infra/bind/named.conf.local /etc/bind/
sudo install -d -o root -g bind -m 2755 /etc/bind/zones
sudo install -d -m 0700 /var/lib/console-agent /var/lib/console-agent/dns /var/lib/console-agent/dns/versoes /var/lib/console-agent/dhcp /var/lib/console-agent/dhcp/versoes
sudo install -m 0600 infra/bind/registros.json /var/lib/console-agent/dns/registros.json
sudo python3 - <<'EOF'
import sys, json; sys.path.insert(0, "/opt/console-agent"); import redes
e = json.load(open(redes.DNS["estado"])); d, r = redes._dns_render(e)
redes._escrever_como(redes.DNS["arq_direta"], d, grupo="bind")
redes._escrever_como(redes.DNS["arq_reversa"], r, grupo="bind")
EOF
sudo named-checkconf /etc/bind/named.conf
sudo named-checkzone empresa.test /etc/bind/zones/db.empresa.test
sudo named-checkzone 100.168.192.in-addr.arpa /etc/bind/zones/db.192.168.100
sudo systemctl restart named && systemctl is-active named
```

### 2.4 DHCP (Debian, `root`)
Antes: no host, `VBoxManage list dhcpservers` não pode listar servidor ativo para a rede interna.
```bash
sudo apt install -y kea-dhcp4-server
sudo cp -a /etc/kea /root/backup-kea-$(date +%F)
sed -e "s/INTERFACE_INTERNA/enp0s8/" -e "s/MAC_DO_UBUNTU/<mac-do-ubuntu>/" \
    infra/kea/kea-dhcp4.conf.example | sudo tee /etc/kea/kea-dhcp4.conf >/dev/null
sudo runuser -u _kea -- kea-dhcp4 -t /etc/kea/kea-dhcp4.conf && echo CONFIG_OK
sudo systemctl enable --now kea-dhcp4-server
sudo ss -lunp | grep ':67 '          # 192.168.100.10:67
```

### 2.5 Servir o console
Até a Sprint 2.5 (Debian, `aleks`):
```bash
cd ~/console-n2 && source venv/bin/activate && python manage.py runserver 0.0.0.0:8080
```
Desde a Sprint 2.5: unidade `console-n2.service` (gunicorn em 127.0.0.1:8001, 3 workers, usuário `aleks`, `EnvironmentFile=/etc/console-n2/console-n2.env`) e Apache com `mod_ssl` + `mod_proxy` em 443; `http://console.empresa.test` redireciona para HTTPS (a porta 80 por IP mantém o site da N1); instalador `sprint25/instalar_seguranca.sh` com backup e `reverter.sh` em `/root/backup-seguranca-*`; `collectstatic`; `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, `SECURE_PROXY_SSL_HEADER`.

### 2.6 Teste de saúde
```bash
# Debian
TOKEN=$(sudo cat /opt/console-agent/token.key)
for r in dns dhcp; do curl -s -H "X-Agent-Token: $TOKEN" -d '{"op":"status"}' http://127.0.0.1:9001/$r; echo; done
curl -s -o /dev/null -w '%{http_code}\n' -H "X-Agent-Token: errado" -d '{}' http://127.0.0.1:9001/service   # 401
unset TOKEN
# Ubuntu
dig @192.168.100.10 site.empresa.test A +noall +answer
curl -s -o /dev/null -w '%{http_code}\n' http://192.168.100.10:8080/login/      # 200
```

### 2.7 Laboratório virtual e balanceador
Laboratório (Sprint 3), passo a passo em `sprint3/GUIA_SPRINT3.md`: (1) no Windows, `.iniciar-agente.ps1 -NaInicializacao` em `agente-vbox`; (2) a base `BASE-LINUX-v1` já existe com snapshot `v1` (receita em `base/provisionar_base.sh`); (3) no Debian, `sudo bash instalar_sprint3.sh` (faz backup em `/root/backup-sprint3-*`, grava o token em `/etc/console-lab/agente.key`, migra o banco, liga o menu e testa o agente); retorno: `sudo bash /root/backup-sprint3-*/reverter.sh`.
Balanceador (Sprint 4): `sudo bash instalar_sprint4.sh` (extrai em `/root/sprint4-arquivos/`, faz backup em `/root/backup-sprint4-*`, instala HAProxy :8088, `lb-backend@web1..3` e `lb-adaptativo`); passo a passo e reversão em `sprint4/GUIA_SPRINT4.md`.

## 3. Versão, atualização, backup e retorno

**Identificar a versão implantada:** `git -C ~/console-n2 describe --tags --always` e `git rev-parse HEAD`. Registrar no README.

**Backup antes de atualizar (Debian):**
```bash
TS=$(date +%Y%m%d-%H%M%S); mkdir -p ~/backups/$TS
cp ~/console-n2/db.sqlite3 ~/console-n2/.env ~/backups/$TS/
sudo tar czf ~/backups/$TS/sistema.tgz /opt/console-agent /var/lib/console-agent /etc/bind /etc/kea /etc/systemd/system/console-agent.service
```

**Atualizar:**
```bash
cd ~/console-n2 && git fetch --tags && git checkout <nova-tag>
source venv/bin/activate && pip install -r requirements.txt && python manage.py migrate
sudo install -m 0755 infra/console-agent/*.py /opt/console-agent/ && sudo systemctl restart console-agent
```

**Retornar à versão anterior:**
```bash
cd ~/console-n2 && git checkout <tag-anterior>
cp ~/backups/<TS>/db.sqlite3 ./db.sqlite3          # garante esquema compatível
sudo install -m 0755 infra/console-agent/*.py /opt/console-agent/ && sudo systemctl restart console-agent
```
Compatibilidade do banco: as migrações deste projeto só acrescentam tabelas; mesmo sem restaurar o banco, a versão anterior funciona ignorando as tabelas novas. Restaurar a cópia é o caminho seguro.

## 4. Manual operacional

### 4.1 Iniciar e parar
| Componente | Comando (Debian, sudo) | Pelo painel |
|---|---|---|
| Agente | `systemctl start|stop|restart console-agent` | — (é o executor) |
| Console | `runserver` em terminal (até 2.5) · `systemctl restart console-web` (após 2.5) | — |
| DNS | `systemctl restart named` · `rndc reload` | Visão geral → named |
| DHCP | `systemctl restart kea-dhcp4-server` | Visão geral → kea-dhcp4-server |
| Base da N1 | `systemctl start|stop|restart apache2 vsftpd postfix dovecot ssh` | Visão geral |

### 4.2 Consultar logs
```bash
journalctl -u console-agent -n 50 --no-pager
journalctl -u named -n 50 --no-pager
journalctl -u kea-dhcp4-server -n 50 --no-pager
```
No painel: aba Logs de DNS e DHCP (até 200 linhas) e página Auditoria.

### 4.3 Diagnóstico
| Sintoma | Causa provável | Ação |
|---|---|---|
| Painel mostra "desconhecido" em tudo | Agente parado ou token divergente | `systemctl status console-agent`; conferir `token.key` legível pelo Django |
| 502 nas operações | Agente não escuta em 9001 | `ss -lntp | grep 9001`; reiniciar agente |
| Ubuntu não abre `:8080` | `runserver` parado ou ouvindo só em 127.0.0.1 | `ss -lntp | grep 8080`; subir com `0.0.0.0:8080` |
| DNS: "Validação do BIND recusou" | Registro gerou zona inválida | Ver campo `validacao`; versão anterior já está ativa |
| DNS: "Recarga não confirmada" | `rndc` falhou ou serial não publicou | `rndc status`, `named-checkconf`; rollback já aplicado |
| Ubuntu resolve valor antigo | Cache do cliente | `resolvectl flush-caches` |
| Kea: "kea-dhcp4 -t" negado ao root | AppArmor | O agente já valida como `_kea`; manual: `sudo runuser -u _kea -- kea-dhcp4 -t …` |
| Cliente sem IP | Kea parado, interface errada, outro DHCP no segmento | `ss -lunp | grep :67`, `tcpdump -ni enp0s8 port 67 or port 68`, `VBoxManage list dhcpservers` |
| 409 em escrita | Outra operação no mesmo módulo há menos de 60 s | Aguardar; se a tarefa ficou presa, conferir o estado real e marcar como FALHA pelo admin |

### 4.4 Restaurar configurações
- **DNS/DHCP:** tela do módulo → Versões → Restaurar (ADMIN). Manual: copiar `/var/lib/console-agent/{dns,dhcp}/versoes/<id>/…` de volta e recarregar.
- **vsftpd/Postfix/Dovecot/SSH:** botão Restaurar na configuração (ADMIN). Manual: `cp <arquivo>.console-n2.bak <arquivo>` e reiniciar.
- **Estado original antes da Sprint 2:** `/root/backup-sprint2/`.

### 4.5 Recuperar acesso
- **SSH parado:** painel → SSH → Iniciar (canal é o agente, não o SSH).
- **Agente parado:** console da VM no VirtualBox → `sudo systemctl start console-agent`.
- **Senha do admin perdida:** Debian, `aleks`: `cd ~/console-n2 && source venv/bin/activate && python manage.py changepassword admin`.
- **Cliente sem rede após migração DHCP:** reverter o netplan (ver [03 §6](03-infraestrutura-e-topologia.md#6-migração-do-cliente-para-dhcp-e-reversão)).

### 4.6 Repetir os testes
Seguir [07 · Testes](07-testes.md); scripts de evidência: `tests/teste_lab_e2e.py`, `tests/evidencias_painel.py` e `tests/evidencias_terminal.sh` (rodam no Debian sem senha; saídas em `evidencias/`).

## 5. Evidência de reprodução (T-DEP, 2026-12-07)
| Item | Validado em diretório limpo? | Observação |
|---|---|---|
| Clone, venv, dependências, migrate | Sim | Clone limpo, Python 3.13, `pip install -r requirements.txt`, `.env` do exemplo, 2 migrações, grupos, `check` sem erros, 7/7 testes, `/login/` 200, `/` 302, API sem sessão 401 |
| Agente e unidade systemd | Não | Arquivos em `infra/console-agent/` e `infra/systemd/`; em uso no Debian desde a Sprint 1 |
| BIND e Kea a partir de `infra/` | Não | Modelos em `infra/bind/` e `infra/kea/` (acrescentados em `12ffd8c` depois que o T-DEP achou os caminhos faltando); aplicados no Debian na Sprint 2 |
| HTTPS | Não | Instalador `infra/instaladores/instalar_seguranca.sh`, aplicado na Sprint 2.5 (log em `evidencias/sprint25/`) |
| Laboratório virtual | Não | Agente `infra/lab-agent/`; teste e2e 21/21 em 2026-12-04 |
| Balanceador | Não | `infra/instaladores/instalar_sprint4.sh`; experimento em 2026-12-04 |
| Continua manual | — | Instalação do Debian e do Ubuntu, serviços da N1, criação da base `BASE-LINUX-v1`, tokens e senhas locais |
