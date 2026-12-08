# 02 · Matriz de rastreabilidade

Formato exigido (seção 9.1): **requisito → componente → teste → evidência → versão**.
A coluna *Versão* indica a sprint em que o teste passou (`sprint-2`, `sprint-3` etc. são rótulos, não tags do Git). O histórico Git deste repositório começa no commit `f8071c9` (2026-12-05), que consolidou o código até a Sprint 4; a versão avaliada de todos os itens é a tag `entrega-final-n2`.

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
| RF-MAIL-01 | `views.api_enviar_email/api_ler_emails` (smtplib/imaplib) | T-BASE | `evidencias/email/T-BASE-email-1-envio-aluno-para-suporte.png`, `T-BASE-email-2-caixa-entrada-suporte.png`, `T-BASE-email-3-enviados-aluno.png` (2026-12-06, aluno → suporte); senha errada agora avisa e não envia (commit `5b7c65a`; reteste no Debian: HTTP 401 "Nada foi enviado", Enviados inalterado, `T-BASE-email-4-reteste-senha-errada-401.png` e `T-BASE-email-4-reteste.log`) | `parte-1` |
| RF-SSH-01 | agente `/config` (`MaxAuthTries`, `sshd -t`), `views.api_ssh_hostname` | T-BASE | Parte 1 | `sprint-1` |
| RF-AUD-01 | `models.AuditoriaEvento`, `registrar_auditoria` | T-AUD | `T-SEG-auditoria-1.png` | `sprint-2` |
| RF-AUD-02 | `views.pagina_auditoria` | T-SEG | `T-SEG-auditoria-1.png` (auditoria ACESSO_PAGINA NEGADO para leitor) | `sprint-2` |
| RF-TAR-01 | `models.TarefaOperacao`, `models.criar_tarefa_idempotente`, `views_redes._api_modulo` (idempotência e 409) | T-DNS-04 | `evidencias/sprint2/T-DNS-04-idempotencia-mesmo-tarefa_id.png` (reenvio → `repetida=True`, 1 tarefa, 1 registro na zona); envio simultâneo corrigido no commit `2c4b07e`; reteste no Debian após implantar: os dois envios simultâneos → HTTP 200, um `repetida=True` (`T-DNS-04-reteste-apos-correcao.png` e `.log`) | `sprint-2` |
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
| RF-VDI-01..08 | `sprint3/agente-vbox/agente.js` (host Windows), `console/views_lab.py`, `console/models_lab.py`, `templates/lab.html`, migração `0002_labcontrole_labinstancia` | T-VDI-01..04 | `sprint3/testes/teste_lab_e2e.py`: 21/21 OK em 2026-12-04 (log `e2e.log`); auditoria LAB_* com IDs de correlação | `sprint-3` |
| RF-EXT-01..05 | HAProxy + adaptador no agente + módulo `balanceador` | T-EXT-01, T-EXT-02 | `sprint4/evidencias/RESULTADOS_SPRINT4.md`, `resultados-tabela.png`, `rodada-A.png`, `rodada-E.png`; T-EXT-02: 16 prints em `evidencias/sprint4/T-EXT-02/` (alfa 7 recusado, web3 DOWN/UP, Restaurar, logs e auditoria) | `sprint-4` |
| RNF-SEG-01/02 | Apache (proxy reverso TLS), gunicorn, `settings.py` | T-SEG | `sprint25/evidencias/T-SEG-instalar-seguranca.log` (certificado, 301, cookies, limite de login 429) e `sprint2/evidencias/T-SEG-terminal-https-401-dns-versoes.log` | `sprint-2.5` |
| RNF-SEG-03 | `.gitignore`, `.env.example` | T-DEP | `git ls-files` sem `.env`, banco, `*.key` ou tokens; histórico sem senha literal (conferido em 2026-12-07) | `entrega-final-n2` |
| RNF-SEG-04 | `agent.py`, `redes.py` (listas e `subprocess` com lista) | T-SEG | Revisão de código; `/service` com serviço fora da lista → 400 | `sprint-2` |
| RNF-SEG-06 | `agent.py` (`hmac.compare_digest`, bind 127.0.0.1) | T-SEG | `curl` com token errado → 401 no console-agent e no agente do laboratório (`sprint2/evidencias/T-SEG-terminal-https-401-dns-versoes.log`) | `sprint-2` |
| RNF-CONF-01/02 | `_dns_aplicar`, `_kea_aplicar`, `tratar_service`, `tratar_config` | T-DNS-02, T-DHCP-02 | ver linhas acima | `sprint-2` |
| RNF-REP-01 | `docs/08`, `requirements.txt`, scripts `infra/` | T-DEP | Clone limpo com dependências, migrações, 7 testes e saúde do `runserver` (2026-12-07, ver [08 §5](08-implantacao-e-operacao.md)) | `entrega-final-n2` |

## Pendências e limitações

| # | Item | Impacto | Plano |
|---|---|---|---|
| P-01 | Painel ainda em HTTP :8080 (`runserver`) | Viola 7.1 até a Sprint 2.5 | Sprint 2.5: Apache TLS + gunicorn como serviço systemd |
| P-02 | Sem limite de tentativas de login e sem expiração absoluta/inatividade configurada | 7.1 | Sprint 2.5: `django-axes` ou contador próprio; `SESSION_COOKIE_AGE` e expiração por inatividade |
| P-03 | Credencial FTP de teste fixa no código (`views.py`) | 7.1 (segredo no Git) | Mover para `.env` antes do primeiro push; trocar a senha de teste |
| P-04 | Usuário `OPERADOR` (maiúsculo) é superusuário sem grupo | Confunde perfis na demonstração | Remover ou rebaixar; manter só `admin`, `operador`, `leitor` |
| P-05 | `api_configurar_servico` reutiliza `pode_alterar_hostname` para checar ADMIN | Funciona, nome enganoso | Renomear para `eh_admin` |
| P-06 | Alteração de hostname usa `sudo hostnamectl` direto na view | 7.1 (app web com sudo) | Mover para uma rota do agente com validação de nome |
| P-07 | Consulta DNS pela NAT (resolvedor não aberto) sem captura | Evidência faltante | Executar do host e registrar |
| P-08 | Testes automatizados ainda parciais: `console/tests.py` cobre idempotência do `tarefa_id` e envio de e-mail (7 testes) | Seção 11 (optativo no S4) | Acrescentar casos de 401/403/400 |
| P-09 | Laboratório virtual | Incremento 3 | Sprint 3 · concluído em 2026-12-04 |
| P-10 | Serviço exclusivo e registro validado pelo professor | Incremento 4 | Sprint 4; registro em [ADR-006](adr/ADR-006-servico-exclusivo-balanceamento.md); validação pelo comentário na postagem do Projeto Final no Google Classroom; comentário em 2026-11-26 |
| P-11 | Correções de 2026-12-06 implantadas no Debian às 18:26 (−03; `evidencias/sprint2/implantacao-correcoes-2026-12-06.log`). T-DNS-04 retestado e aprovado; e-mail com senha errada retestado e aprovado. Falta o caminho de senha certa com o código novo: no reteste o Postfix não subiu no boot (start-pre em timeout, vários processos presos em estado D, o mesmo travamento de RCU já visto no ambiente) e o console respondeu "Erro SMTP: Connection refused" | Envio com senha certa coberto só por `console/tests.py` | Reiniciar o Debian, conferir `systemctl is-active postfix` e rodar `tests/teste_email_console.py` |
