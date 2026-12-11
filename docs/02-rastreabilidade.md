# 02 · Matriz de rastreabilidade

Formato exigido (seção 9.1): **requisito → componente → teste → evidência → versão**.
A coluna *Versão* indica a sprint em que o teste passou (`sprint-2`, `sprint-3` etc. são rótulos, não tags do Git). No GitHub, o histórico de desenvolvimento até 2026-12-08 ficou no repositório local e entrou no GitHub consolidado no commit `360f135` ("importar baseline"); a partir daí cada mudança tem commit próprio. A versão avaliada de todos os itens é a tag `entrega-final-n2`; o hash correspondente está no README.

## Matriz

| Requisito | Componente | Teste | Evidência | Versão |
|---|---|---|---|---|
| RF-AUT-01 | `django.contrib.auth` (LoginView/LogoutView), `models.auditar_login/auditar_logout` | T-AUD | `evidencias/sprint2/T-SEG-auditoria-1.png` (eventos LOGIN/LOGOUT) | `sprint-2` |
| RF-AUT-02 | `console/decorators.py` (`api_write_required`), `views_redes._api_modulo`, `models._perfil_user` | T-SEG | `evidencias/sprint2/T-SEG-auditoria-1.png` (dns e dhcp CRIAR NEGADO perfil=LEITOR) | `sprint-2` |
| RF-AUT-03 | `decorators.api_login_required` (401) | T-SEG | `sprint2/evidencias/T-BASE-painel-ssh-vsftpd-401.log` e `sprint2/evidencias/T-SEG-terminal-https-401-dns-versoes.log` (`/api/metricas/` sem sessão → 401 pelo Apache) | `sprint-2.5` |
| RF-AUT-04 | `views.pagina_usuarios` | T-SEG | Parte 1 | `parte-1` |
| RF-MON-01 | `views.api_metricas`, JS de polling | T-BASE | Parte 1 | `parte-1` |
| RF-SVC-01 | `views.api_controlar_servico` → agente `/service` | T-BASE | `evidencias/sprint2/debian-corrigir2.png` (`/service` apache2 active) | `sprint-1` |
| RF-SVC-02 | `views.api_configurar_servico` → agente `/config` | T-BASE | `sprint2/evidencias/T-BASE-painel-ssh-vsftpd-401.log` (`MaxAuthTries` 6 → 4 → 6 pelo painel, tarefas CONCLUIDA, sshd ativo) | `sprint-1` |
| RF-FTP-01 | `views.api_upload_ftp/api_listar_arquivos/api_baixar_ftp` (ftplib) | T-BASE | Parte 1 (hash SHA-256 igual); `T-BASE-ftp-upload.png` e `T-BASE-ftp-sha256.png` (2026-12-04) | `parte-1` |
| RF-MAIL-01 | `views.api_enviar_email/api_ler_emails` (smtplib/imaplib) | T-BASE | `evidencias/email/T-BASE-email-1-envio-aluno-para-suporte.png`, `T-BASE-email-2-caixa-entrada-suporte.png`, `T-BASE-email-3-enviados-aluno.png` (2026-12-06, aluno → suporte); senha errada agora avisa e não envia (correção de 2026-12-06; reteste no Debian: HTTP 401 "Nada foi enviado", Enviados inalterado, `T-BASE-email-4-reteste-senha-errada-401.png` e `T-BASE-email-4-reteste.log`) | `parte-1` |
| RF-SSH-01 | agente `/config` (`MaxAuthTries`, `sshd -t`), `views.api_ssh_hostname` | T-BASE | Parte 1 | `sprint-1` |
| RF-AUD-01 | `models.AuditoriaEvento`, `registrar_auditoria` | T-AUD | `T-SEG-auditoria-1.png` | `sprint-2` |
| RF-AUD-02 | `views.pagina_auditoria` | T-SEG | `T-SEG-auditoria-1.png` (auditoria ACESSO_PAGINA NEGADO para leitor) | `sprint-2` |
| RF-TAR-01 | `models.TarefaOperacao`, `models.criar_tarefa_idempotente`, `views_redes._api_modulo` (idempotência e 409) | T-DNS-04 | `evidencias/sprint2/T-DNS-04-idempotencia-mesmo-tarefa_id.png` (reenvio → `repetida=True`, 1 tarefa, 1 registro na zona); envio simultâneo corrigido no correção de 2026-12-06; reteste no Debian após implantar: os dois envios simultâneos → HTTP 200, um `repetida=True` (`T-DNS-04-reteste-apos-correcao.png` e `.log`) | `sprint-2` |
| RF-DNS-01 | `views_redes.api_dns` → agente `/dns` → `redes.tratar_dns/_dns_aplicar` → BIND 9 | T-DNS-01 | `T-DNS-01-console-intranet.png`, `T-DNS-01-ubuntu-dig.png` (A, `getent`, PTR, serial 2026120301), `T-SEG-auditoria-2.png` (DNS_CRIAR SUCESSO com duração 0,3 s) | `sprint-2` |
| RF-DNS-02 | `redes.tratar_dns` (remover) | T-DNS-02 | `T-DNS-02-ubuntu-dig.png` | `sprint-2` |
| RF-DNS-03 | `redes._dns_validar_registro` | T-DNS-02 | `T-DNS-02-ubuntu-dig.png` ("teste (8.8.8.8 recusado)" → NXDOMAIN); `T-DNS-03-registro-duplicado.png` ("Registro duplicado: já existe com mesmo nome, tipo e valor", tarefa FALHA) | `sprint-2` |
| RF-DNS-04 | `redes._dns_versoes`, op `restaurar` | T-DNS-02 | `T-DNS-02-site-restaurado.png` (tarefa ff4a8d86 CONCLUIDA, serial 2026120303, `site` de volta) | `sprint-2` |
| RF-DNS-05 | `redes._dns_status/_dns_consultar/_logs`, `templates/dns.html` | T-DNS-01 | `T-DNS-02-ubuntu-dig.png` (painel: saúde TCP 127.0.0.1:53 0,3 ms) | `sprint-2` |
| RF-DNS-06 | `redes._dns_render` (PTR automático), `infra/bind/registros.json` | T-DNS-01 | `T-DNS-ubuntu-consultas.png` (A, MX, TCP, SOA, NXDOMAIN, getent, curl 200) | `sprint-2` |
| RF-DNS-07 | `infra/bind/named.conf.options` (ACL `lab`) | T-DNS-02 | `sprint2/evidencias/T-SEG-terminal-https-401-dns-versoes.log` (10.0.2.15:53 → connection refused; `ss` mostra só 127.0.0.1 e 192.168.100.10) | `sprint-2` |
| RF-DHCP-01 | `infra/kea/kea-dhcp4.conf.example` | T-DHCP-01 | `T-DHCP-01-tcpdump-debian.png` (respostas de 192.168.100.10.67 para 08:00:27:2a:65:0c), `ubuntu-migracao-dhcp.png` | `sprint-2` |
| RF-DHCP-02 | `redes._kea_leases` (memfile CSV) | T-DHCP-01 | `T-DHCP-01-concessao-ubuntu-console.png` (tela DHCP: 192.168.100.20, 08:00:27:2a:65:0c, `virtual-ubuntu`, ativa, concessão de 600 s) | `sprint-2` |
| RF-DHCP-03 | `views_redes.api_dhcp` → `redes.tratar_dhcp` | T-DHCP-02 | `T-DHCP-02-renovacao.png` (192.168.100.20 "DHCPv4 via 192.168.100.10" após `networkctl renew`) | `sprint-2` |
| RF-DHCP-04 | `redes._kea_validar_reserva` | T-DHCP-02 | `T-SEG-auditoria-2.png` (DHCP_CRIAR FALHA "IPv4 inválido"); `T-DHCP-02-recusa-ip-reservado.png`, `T-DHCP-02-recusa-faixa-dinamica.png`, `T-DHCP-02-recusa-ip-infraestrutura.png` | `sprint-2` |
| RF-DHCP-05 | `redes._kea_testar/_kea_aplicar` | T-DHCP-02 | `debian-corrigir2.png` ("config valida e aplicada") | `sprint-2` |
| RF-DHCP-06 | `interfaces-config: enp0s8`, sem `routers` | T-DHCP-01 | `debian-corrigir2.png` (`UNCONN 192.168.100.10:67 kea-dhcp4`) | `sprint-2` |
| RF-DHCP-07 | Aviso em `tratar_dhcp` (remover) | T-DHCP-02 | `T-DHCP-02-reserva-removida-aviso.png` | `sprint-2` |
| RF-VDI-01, 03, 04, 08 | `infra/lab-agent/agente.js` (host Windows), `console/views_lab.py`, `console/models_lab.py`, `templates/lab.html` | T-VDI-01 | `evidencias/sprint3/e2e.log` (catálogo, perfis, criação, UUID/MAC, RDP pronto em 34 s); `T-VDI-01-rdp-lab-admin-1.png` (pelo Debian) e reteste de 2026-12-10 pelo Ubuntu com P2 (`nproc` = 2) em `evidencias/sprint3/T-VDI-01-*` | `sprint-3` |
| RF-VDI-02, 06 | `views_lab._solicitar` (transação, cota, `tarefa_id`) | T-VDI-02 | `e2e.log`: mesmo `tarefa_id` → `repetida=True`; 2ª instância → 409 | `sprint-3` |
| RF-VDI-06 | `views_lab.reconciliar`, `_limpar_parcial` | T-VDI-03 | Agente fechado durante a clonagem: 1ª rodada achou clone órfão (corrigido nos PRs 3 e 4); reteste em 2026-12-10 adotou e removeu o clone, FALHA, reserva liberada (`evidencias/sprint3/T-VDI-03-*`) | `sprint-3` |
| RF-VDI-05, 07 | `views_lab.api_acao`, `agente.js /excluir` (dono, marca, UUID) | T-VDI-04 | `e2e.log`: LEITOR → 403 e não vê a instância; exclusão remove VM e disco. `T-VDI-04-vms-antes.txt` e `-depois.txt` (2026-12-10): só a `LAB-*` sumiu | `sprint-3` |
| RF-EXT-01..05 | HAProxy + adaptador no agente + módulo `balanceador` | T-EXT-01, T-EXT-02 | `sprint4/evidencias/RESULTADOS_SPRINT4.md`, `resultados-tabela.png`, `rodada-A.png`, `rodada-E.png`; T-EXT-02: 16 prints em `evidencias/sprint4/T-EXT-02/` (alfa 7 recusado, web3 DOWN/UP, Restaurar, logs e auditoria) | `sprint-4` |
| RNF-SEG-01/02 | Apache (proxy reverso TLS), gunicorn, `settings.py` | T-SEG | `sprint25/evidencias/T-SEG-instalar-seguranca.log` (certificado, 301, cookies, limite de login 429) e `sprint2/evidencias/T-SEG-terminal-https-401-dns-versoes.log` | `sprint-2.5` |
| RNF-SEG-03 | `.gitignore`, `.env.example` | T-DEP | `git ls-files` sem `.env`, banco, `*.key` ou tokens; histórico sem senha literal (conferido em 2026-12-07) | `entrega-final-n2` |
| RNF-SEG-04 | `agent.py`, `redes.py` (listas e `subprocess` com lista) | T-SEG | Revisão de código; `/service` com serviço fora da lista → 400 | `sprint-2` |
| RNF-SEG-06 | `agent.py` (`hmac.compare_digest`, bind 127.0.0.1) | T-SEG | `curl` com token errado → 401 no console-agent e no agente do laboratório (`sprint2/evidencias/T-SEG-terminal-https-401-dns-versoes.log`) | `sprint-2` |
| RNF-CONF-01/02 | `_dns_aplicar`, `_kea_aplicar`, `tratar_service`, `tratar_config` | T-DNS-02, T-DHCP-02 | ver linhas acima | `sprint-2` |
| RNF-REP-01 | `docs/08`, `requirements.txt`, scripts `infra/` | T-DEP | Clone limpo com dependências, migrações, testes automatizados e saúde da aplicação (2026-12-07, ver [08 §5](08-implantacao-e-operacao.md)) | `entrega-final-n2` |

## Pendências e limitações

Situação em 2026-12-10. Itens resolvidos ficam na tabela para mostrar quando e como foram fechados.

| # | Item | Situação | Como foi resolvido / o que falta |
|---|---|---|---|
| P-01 | Painel em HTTP :8080 (`runserver`) | Resolvido (Sprint 2.5) | Apache TLS :443 + gunicorn `console-n2.service`; `evidencias/sprint25/T-SEG-instalar-seguranca.log` |
| P-02 | Limite de login e expiração de sessão | Resolvido (Sprint 2.5) | `console/seguranca.py`: 5 falhas → 429 por 15 min; inatividade 30 min e absoluta 8 h |
| P-03 | Credencial FTP no código | Resolvido (2026-12-04) | Variáveis `CONSOLE_FTP_*` no arquivo de ambiente; nenhuma senha no histórico do GitHub |
| P-04 | Usuário `OPERADOR` superusuário sem grupo | Resolvido | Perfis só por grupo; tela Usuários (ADMIN) cria e troca perfis |
| P-05 | Nome enganoso `pode_alterar_hostname` para checar ADMIN | Aceito | Só nome interno; comportamento coberto pelos testes |
| P-06 | `sudo hostnamectl` na view | Resolvido | Rota `/hostname` do agente; `console-n2.service` com `NoNewPrivileges=true` |
| P-07 | Prova de que o DNS não é resolvedor aberto | Resolvido | Consulta pela NAT → `connection refused` (`evidencias/sprint2/T-SEG-terminal-https-401-dns-versoes.log`) |
| P-08 | Testes automatizados | Resolvido em parte | `console/tests.py`: 25 testes (idempotência, e-mail, usuários, estados, Apache, FTP, auditoria, matriz do agente). Seção 11 é optativa no S4 |
| P-09 | Laboratório virtual | **Resolvido em 2026-12-10** | T-VDI-01 pelo Ubuntu com P2, T-VDI-03 (com correção e reteste) e T-VDI-04 com `VBoxManage list vms` antes e depois (ver [07](07-testes.md#t-vdi-01-a-t-vdi-04-sprint-3)) |
| P-10 | Registro do serviço exclusivo validado pelo professor | **Pendente: anexar a validação** | Registro feito em 2026-11-26 (comentário no Classroom). Falta anexar em `evidencias/` o aceite do professor ([ADR-006](adr/ADR-006-servico-exclusivo-balanceamento.md)) |
| P-11 | Reteste do e-mail com senha certa | Resolvido (2026-12-08) | `evidencias/email/T-BASE-email-5-reteste-senha-certa.png` e `.log` |
| P-12 | Parar o Apache pelo painel derrubava o console | Resolvido (2026-12-10) | Parar o apache2 é recusado no backend e no agente; iniciar e reiniciar continuam |
| P-13 | Tag `entrega-final-n2` e hash no README | **Pendente** | Criar depois de integrar as correções de 2026-12-10 |

**Limitações que permanecem (aceitas):** um único servidor gerenciado (não há atribuição de servidor por operador); SQLite com um servidor e baixa concorrência ([ADR-004](adr/ADR-004-django-sqlite.md)); a auditoria é protegida contra o painel e a aplicação, não contra quem administra o banco ou o sistema; um único host físico comprova provisionamento e acesso, não alta disponibilidade; perfis do laboratório pequenos (192/384 MiB) pela RAM do host ([ADR-005](adr/ADR-005-provisionamento-vms.md)).
