# 06 · Implementação e configuração

## 1. Organização do repositório

```text
console-n2/
├── README.md
├── manage.py
├── requirements.txt            # pip freeze do venv (Django 6.1.2, gunicorn 27.0.1, psutil 7.2.2, paramiko 5.1.0…)
├── .env.example                # valores fictícios
├── .gitignore
├── core/                       # projeto Django: settings.py, urls.py, wsgi.py, asgi.py
├── console/                    # app principal
│   ├── models.py               # AuditoriaEvento, TarefaOperacao, registrar_auditoria, _perfil_user, sinais de login/logout
│   ├── decorators.py           # api_login_required (401), api_write_required (403)
│   ├── agent_client.py         # chamar_agente(rota, payload, timeout) → (status, json); 502/504 tratados
│   ├── views.py                # páginas, métricas, FTP, e-mail, SSH, serviços, configuração, auditoria
│   ├── views_redes.py          # DNS e DHCP: perfil, idempotência, 409, tarefa e auditoria
│   ├── urls.py
│   ├── migrations/0001_initial.py
│   ├── templates/console/      # login, index, arquivos, email, ssh, usuarios, auditoria, _redes_base, dns, dhcp
│   └── static/console/         # css/, js/ (n2_controls.js: confirmação e chamadas de serviço/config)
├── infra/
│   ├── agente/                 # agent.py, redes.py, console-agent.service
│   ├── bind/                   # named.conf.options, named.conf.local, registros.json (estado inicial)
│   ├── kea/                    # kea-dhcp4.conf.example (INTERFACE_INTERNA, MAC_DO_UBUNTU)
│   ├── instaladores/           # instalar_seguranca.sh (2.5), instalador do lab (3), instalar_sprint4.sh (4), corrigir_seguranca.sh
│   ├── lab-agent/              # agente VirtualBox do host (agente.js, catalogo.json, iniciar-agente.ps1; token.key fora do Git)
│   ├── console-agent/          # agent.py, redes.py, balanceador.py, hostname_agente.py (/opt/console-agent)
│   └── systemd/                # unidades reais (systemctl cat)
├── docs/                       # esta documentação, docs/adr/
├── tests/                      # teste_lab_e2e.py e scripts de evidência (manage.py shell, sem senha)
└── evidencias/                 # sprint2/…, sprint3/…, sprint4/… (sanitizadas)
```

## 2. Responsabilidades dos módulos

| Módulo | Responsabilidade | Bibliotecas |
|---|---|---|
| `console/models.py` | Persistência de auditoria e tarefas; perfil derivado; auditoria de login/logout por sinais | Django ORM |
| `console/decorators.py` | Barreira de autenticação e de escrita em respostas JSON | Django |
| `console/agent_client.py` | Cliente HTTP do agente, leitura do token, tradução de falhas (504 timeout, 502 indisponível) | `urllib.request` |
| `console/views.py` | Parte 1 e Sprint 1 | `ftplib`, `smtplib`, `imaplib`, `hashlib`, `urllib` (agente); `psutil` e `paramiko` estão no `requirements.txt`; hostname pelo agente (rota `/hostname`) |
| `console/views_redes.py` | Sprint 2: separação leitura/escrita/admin, filtro de campos, idempotência, concorrência, auditoria com duração | Django |
| `infra/console-agent/agent.py` | Servidor do agente, rotas `/service` e `/config`, autenticação, limites | `http.server`, `hmac`, `subprocess` |
| `infra/console-agent/redes.py` | Adaptadores BIND e Kea: validação, renderização, versionamento, recarga, conferência, rollback, leitura de concessões | `ipaddress`, `csv`, `json`, `socket` (unix), `subprocess` |

## 3. Arquivos de configuração e diretórios (Debian)

| Caminho | Conteúdo | Dono / modo |
|---|---|---|
| `~/console-n2/.env` | `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`, credenciais de teste FTP/IMAP | aleks, 0600 |
| `~/console-n2/db.sqlite3` | Banco da aplicação | aleks, 0600 |
| `/opt/console-agent/agent.py`, `redes.py` | Código do agente | root, 0755 |
| `/opt/console-agent/token.key` | Token compartilhado | `root:aleks 640` (conferido em 2026-12-04) |
| `/etc/systemd/system/console-agent.service` | Unidade do agente | root, 0644 |
| `/var/lib/console-agent/` | `dns/registros.json`, `dns/versoes/`, `dhcp/versoes/` | root, 0700 |
| `/etc/bind/named.conf.options`, `named.conf.local` | Opções e zonas | root:bind |
| `/etc/bind/zones/` | Zonas geradas | root:bind, 2755 |
| `/etc/kea/kea-dhcp4.conf` | Configuração do Kea | conforme pacote |
| `/var/lib/kea/kea-leases4.csv` | Concessões (memfile) | `_kea` |
| `/run/kea/kea4-ctrl-socket` | Socket de controle | `_kea` |
| `/root/backup-sprint2/` | Cópias originais de `/etc/bind`, `/etc/kea`, `agent.py` antes da Sprint 2 | root |

## 4. Usuários técnicos e privilégios

| Conta | Onde | Executa | Privilégio |
|---|---|---|---|
| `aleks` | Debian | Django via gunicorn (`console-n2.service`, 127.0.0.1:8001) atrás do Apache | Sem root; lê o token |
| `root` | Debian | `console-agent` | Necessário para systemctl e arquivos de `/etc`; restrito a 127.0.0.1 e listas |
| `bind` | Debian | `named` | Do pacote |
| `_kea` | Debian | `kea-dhcp4`; também o `kea-dhcp4 -t` chamado pelo agente (`runuser -u _kea`) | Do pacote |
| `www-data` | Debian | Apache (proxy reverso na 2.5) | Do pacote |
| `alexs` | Host Windows | Agente VirtualBox `[Sprint 3]` | Dono das VMs do projeto |

## 5. Unidade do agente

```ini
# /etc/systemd/system/console-agent.service
[Unit]
Description=Console N2 - agente local de execucao
After=network.target

[Service]
ExecStart=/usr/bin/python3 /opt/console-agent/agent.py
Restart=on-failure
RestartSec=2
User=root
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
```
Unidade real (`systemctl cat`, 2026-12-04): `User=root`, `ExecStart=/usr/bin/python3 /opt/console-agent/agent.py`, `Restart=always`. Todas as unidades do projeto estão em `infra/systemd/unidades-systemctl-cat.txt` (console-agent, console-n2, lb-adaptativo, lb-backend@).

## 6. Parâmetros por ambiente (`.env`)

| Variável | Exemplo fictício | Como preencher |
|---|---|---|
| `DJANGO_SECRET_KEY` | `troque-por-50-caracteres-aleatorios` | `python3 -c "import secrets; print(secrets.token_urlsafe(50))"` |
| `DJANGO_DEBUG` | `False` | `True` só em desenvolvimento |
| `DJANGO_ALLOWED_HOSTS` | `192.168.100.10,console.empresa.test` | IP e nome do servidor |
| `AGENT_URL` | `http://127.0.0.1:9001` | fixo |
| `AGENT_TOKEN_PATH` | `/opt/console-agent/token.key` | fixo |
| `FTP_HOST` / `FTP_USER` / `FTP_PASSWORD` | `192.168.100.10` / `ftpuser` / `senha-de-teste` | conta de teste do vsftpd |
| `MAIL_HOST` | `192.168.100.10` | |
| `LAB_AGENTE_URL` / `LAB_AGENTE_TOKEN_ARQ` (settings, opcionais) | `http://10.0.2.2:9101` / `/etc/console-lab/agente.key` | padrões do `views_lab.py`; também `LAB_POOL_RAM_MIB` (512), `LAB_COTA_INSTANCIAS` (1), `LAB_FOLGA_HOST_MIB` (150) |

> A credencial FTP saiu do `views.py` para o arquivo de ambiente do serviço em 2026-12-04 (pendência P-03 resolvida).

## 7. Laboratório virtual (Sprint 3)

| Tópico | Como ficou |
|---|---|
| Agente do host | Node.js (`agente-vbox/agente.js`), `127.0.0.1:9101`, conta `alexs` (dona das VMs); iniciado por `iniciar-agente.ps1` (`-NaInicializacao` põe um atalho na pasta Inicializar do usuário). Não há Python no Windows, por isso Node |
| Catálogo | `BASE-LINUX-v1`: Alpine Linux 3.25 virt x86_64, xrdp 0.10.6 + xorgxrdp, openbox, xterm; usuário `aluno`, root bloqueado. SHA-256 do disco `0a3ed21a…3467e` e da ISO de origem `185c413a…83360` em `catalogo.json`. Receita em `sprint3/base/provisionar_base.sh` |
| Perfis | P1 1 vCPU/192 MiB, P2 2 vCPU/384 MiB. O host tem 5,7 GB e o Debian usa 1,5 GB; Alpine com openbox cabe em 192 MiB |
| Cotas | 1 instância por usuário; pool de 512 MiB para instâncias ligadas; o host precisa ter 150 MiB livres medidos para aceitar uma criação ou um iniciar |
| Estados | SOLICITADA → EM_CRIACAO → INICIANDO → DISPONIVEL → DESLIGANDO → DESLIGADA → EM_EXCLUSAO → EXCLUIDA; FALHA; DESCONHECIDO |
| Identidade dos clones | MAC novo (`--macaddress1 auto`), hostname `lab-<usuario>-<n>` e senha própria via DMI; o serviço `n2lab-identidade` aplica no boot e regenera o `machine-id` (a base não tem SSH) |
| Política de dados | Desktop persistente: o disco diferencial fica até a exclusão; desligar não apaga nada; excluir apaga a VM e o diferencial |
| Recuperação | Falha durante a criação remove o clone parcial e libera a reserva; Reconciliar (ADMIN) compara banco × inventário, adota clones pela `operacao_id` e lista órfãs sem apagar nada |

## 8. Balanceador (Sprint 4)
- **Arquivos:** `/etc/haproxy/haproxy.cfg` (frontend 192.168.100.10:8088, backend `be_app` com web1–3 em 8081–8083, health check, estatísticas 8404 local); socket `/run/haproxy/admin.sock` (`root:haproxy 660`, `level admin`); controlador `/opt/lb-adaptativo/controlador.py` (usuário `lbctl`, grupo `haproxy`); backends `lb-backend@webN` (`/opt/lb-lab/backend.py`, `DynamicUser`).
- **Laço adaptativo (ciclo de 2 s):** `latência_efetiva = sonda (ou timeout) + taxa_5xx × timeout`; `EWMA = 0,5 × efetiva + 0,5 × anterior`; `peso = 100 × (ref / max(EWMA, 50 ms))²`, limitado a 1–100; só reaplica se mudar mais de 10 % (histerese). Peso mínimo 1 mantém a sonda medindo o lento.
- **Conferência:** `sudo haproxy -c -f /etc/haproxy/haproxy.cfg`; `echo "show stat" | sudo socat - /run/haproxy/admin.sock | cut -d, -f1,2,18,19`; `sudo journalctl -u lb-adaptativo -n 20`. Detalhes em `guias/GUIA_SPRINT4.md`.
