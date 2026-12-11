# Console N2 · Console integrado de serviços de rede

> Projeto Final N2 · Engenharia de Software · IFCE Campus Acopiara · Prof. Matias
> Responsável: **Alex** (`Aleks01-hub`) · Repositório: https://github.com/Aleks01-hub/console-administracao-servicos
> Versão avaliada: tag **`entrega-final-n2`** · Commit demonstrado: `git rev-parse entrega-final-n2^{commit}` (o hash também vai no pacote de entrega)

## Problema

A empresa fictícia `empresa.test` mantém serviços de arquivos (FTP), correio (Postfix/Dovecot), site (Apache) e acesso remoto (OpenSSH) operados por comandos manuais e por conhecimento concentrado em poucas pessoas. Este projeto entrega um **console web** em que usuários autorizados operam esses serviços, acompanham a saúde do servidor, consultam evidências e rastreiam cada alteração, reduzindo erros e tornando as ações reproduzíveis e auditáveis.

## Funcionalidades

| Módulo | O que faz | Situação |
|---|---|---|
| Login, sessão e perfis | ADMIN, OPERADOR e LEITOR; autorização no backend a cada requisição e de novo no agente (`autorizacao.py`); tela Usuários (só ADMIN) cria contas e atribui perfis | Concluído |
| Visão geral | CPU, memória, disco, uptime e latência de um GET HTTP ao site, com origem e horário da coleta; polling de 5 s e marcação de dado desatualizado após 3 falhas; estados ativo, inativo, falha e desconhecido | Concluído |
| Serviços da base | Estado, start/stop/restart com verificação posterior, configuração validada com cópia e restauração (vsftpd, Postfix, Dovecot, OpenSSH); o Apache só inicia e reinicia pelo painel porque hospeda o console | Concluído |
| FTP | Upload, listagem, download e remoção pelo backend via protocolo FTP, com hash e nomes restritos ao diretório permitido | Concluído |
| E-mail | Envio SMTP, leitura IMAP, cópia em Enviados | Concluído (Parte 1) |
| SSH | Hostname, `MaxAuthTries` validado com `sshd -t` | Concluído (Parte 1 / Sprint 1) |
| Auditoria e tarefas | Eventos persistentes com correlação, só inserção (gatilhos no SQLite), retenção de 180 dias; tarefas com estados SOLICITADA, EM_EXECUCAO, CONCLUIDA, FALHA, DESCONHECIDO | Concluído |
| **DNS** (incremento 1) | BIND 9, zona `empresa.test` + reversa, CRUD de registros validado, versões, restauração, consulta e logs | Concluído (Sprint 2) |
| **DHCP** (incremento 2) | Kea DHCPv4 só na rede interna, concessões reais, CRUD de reservas validado, versões e restauração | Concluído (Sprint 2) |
| **HTTPS no painel** | Apache como proxy reverso + gunicorn, cookies seguros, expiração de sessão, limite de login | Concluído (Sprint 2.5) |
| **Laboratório virtual** (incremento 3) | Agente VBoxManage no host, catálogo, perfis, cotas, clonagem de `BASE-LINUX-v1`, RDP | Concluído (Sprint 3, 2026-12-04): teste 21/21 e sessão RDP conferida; T-VDI-01 a 04 repetidos em 2026-12-10 com RDP pelo Ubuntu, P2 e queda do agente (T-VDI-03) |
| **Balanceamento adaptativo** (incremento 4, opção 11) | HAProxy com pesos ajustados por latência/falha + experimento de carga | Concluído (Sprint 4): p95 415 → 120 ms com backend lento; erros 8,83 → 0,87 % |

## Arquitetura resumida

```mermaid
flowchart LR
  U[Navegador<br/>Ubuntu 192.168.100.20] -- "HTTPS :443 (Apache)" --> D[Django/gunicorn<br/>127.0.0.1:8001]
  D -- ORM --> DB[(SQLite<br/>usuários, auditoria, tarefas)]
  D -- "JSON + X-Agent-Token<br/>127.0.0.1:9001" --> A[console-agent<br/>listas permitidas]
  A -- systemctl / validadores --> S[apache2 · vsftpd · postfix · dovecot · ssh]
  A -- named-checkzone / rndc --> B[BIND 9 :53]
  A -- "kea-dhcp4 -t / socket de controle" --> K[Kea DHCPv4 :67]
  D -. "FTP/SMTP/IMAP (protocolo)" .-> S
  D -- "JSON + token via NAT 10.0.2.2:9101" --> V[Agente VirtualBox<br/>host Windows]
  V -- VBoxManage --> L[VMs LAB-*<br/>xrdp :3389]
  A -- "Runtime API" --> H[HAProxy :8088<br/>web1–3]
```

Detalhes em [docs/04-arquitetura-e-dados.md](docs/04-arquitetura-e-dados.md).

## Execução rápida

No Debian (`192.168.100.10`), usuário `aleks`, com os serviços da N1 já instalados:

```bash
git clone --branch entrega-final-n2 https://github.com/Aleks01-hub/console-administracao-servicos ~/console-n2 && cd ~/console-n2
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # preencher DJANGO_SECRET_KEY e a conta de teste do FTP
python manage.py migrate
python manage.py createsuperuser
python manage.py collectstatic
sudo systemctl start console-n2            # gunicorn em 127.0.0.1:8001 atrás do Apache HTTPS (unidades em infra/systemd/)
curl -sk -o /dev/null -w '%{http_code}\n' https://console.empresa.test/login/   # teste de saúde: 200
```

O agente, o BIND e o Kea têm instalação própria descrita em [docs/08-implantacao-e-operacao.md](docs/08-implantacao-e-operacao.md). No Ubuntu, abrir `https://console.empresa.test/` (ou `https://192.168.100.10/`). Instaladores das sprints em `infra/instaladores/`; o agente do laboratório fica em `infra/lab-agent/` e roda no Windows (`.iniciar-agente.ps1 -NaInicializacao`).

## Testes

```bash
DJANGO_SECRET_KEY=teste python manage.py test console              # 25 testes automatizados, sem as VMs
CONSOLE_HTTPS=1 python manage.py shell < tests/teste_lab_e2e.py   # no Debian: laboratório ponta a ponta (21 verificações)
```

Plano, resultados e evidências: [docs/07-testes.md](docs/07-testes.md) e pasta [evidencias/](evidencias/).

## Documentação

> **Documento final (PDF):** [Documentação Final · Inicialização e Operação dos Servidores](docs/documentacao-final/DOCUMENTACAO_FINAL_SERVIDORES.pdf), com todas as etapas de início dos servidores, da N1 à Sprint 4 (fonte em Markdown na mesma pasta).

| Documento | Conteúdo |
|---|---|
| [01 · Visão e requisitos](docs/01-visao-e-requisitos.md) | Problema, escopo, restrições, RF/RNF com critério de aceitação, casos de uso |
| [02 · Rastreabilidade](docs/02-rastreabilidade.md) | Requisito → componente → teste → evidência → versão |
| [03 · Infraestrutura e topologia](docs/03-infraestrutura-e-topologia.md) | VMs, redes, endereçamento, portas, migração DHCP e reversão |
| [04 · Arquitetura e dados](docs/04-arquitetura-e-dados.md) | Componentes, implantação, fronteiras de confiança, modelo de dados, permissões, auditoria, segredos |
| [05 · Contrato da API](docs/05-api.md) | API do console e do agente: parâmetros, códigos, timeout, idempotência |
| [06 · Implementação e configuração](docs/06-implementacao-e-configuracao.md) | Organização do código, arquivos de configuração, usuários técnicos, unidades |
| [07 · Testes](docs/07-testes.md) | Plano e resultados |
| [08 · Implantação e operação](docs/08-implantacao-e-operacao.md) | Clone limpo, atualização, backup, rollback, manual operacional |
| [09 · Roteiro da apresentação](docs/09-roteiro-apresentacao.md) | Demonstração de 10 minutos |
| [ADRs](docs/adr/) | Decisões arquiteturais 001 a 006 |

## Limitações conhecidas

- A porta 80 por IP ainda serve o site da N1 (proposital); o painel só responde por HTTPS.
- O Apache hospeda o console, por isso o painel não o para (só inicia e reinicia); pará-lo é feito pelo console da VM.
- Um único servidor gerenciado (192.168.100.10): não há atribuição de servidores por operador.
- Banco SQLite: adequado a um único servidor e baixa concorrência; ver [ADR-004](docs/adr/ADR-004-django-sqlite.md).
- A proteção da auditoria impede edição pelo painel, mas não por quem administra o banco ou o sistema operacional.
- Um único host físico comprova provisionamento e acesso remoto, não alta disponibilidade nem capacidade para uma turma inteira. Sessões de VM testadas: uma por vez; perfis pequenos (192/384 MiB) pela RAM do host ([ADR-005](docs/adr/ADR-005-provisionamento-vms.md)).
- O histórico de desenvolvimento até 2026-12-08 está consolidado no commit `360f135`; a partir daí cada mudança tem commit próprio.
- Lista completa de pendências em [docs/02-rastreabilidade.md](docs/02-rastreabilidade.md#pendências-e-limitações).
