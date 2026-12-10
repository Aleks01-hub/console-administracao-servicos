# Projeto Final N2 · Sprint 3: Incremento 3 (Laboratório virtual sob demanda)

O console cria desktops Linux de verdade no VirtualBox do Windows, a partir de uma imagem base versionada, com cota por usuário, reserva de capacidade, idempotência, reconciliação e acesso por RDP a partir do Ubuntu.

## 0. Peças e onde ficam

| Peça | Onde | Arquivo |
|---|---|---|
| Imagem base `BASE-LINUX-v1` | VirtualBox do Windows, grupo `/N2-Laboratorio`, snapshot `v1` | `base/provisionar_base.sh` (como foi feita) |
| Agente do laboratório | Windows, `127.0.0.1:9101` | `agente-vbox/agente.js`, `catalogo.json`, `iniciar-agente.ps1` |
| Módulo do console | Debian, `~/console-n2/console/` | `instalar_sprint3.sh` (gerado por `montar_instalador.js`) |

```
Ubuntu 192.168.100.20 ──RDP 3389──────────────────────────────┐
navegador ──HTTPS──> Apache ─> gunicorn (Django, views_lab.py)│
                                │ perfil, cota, reserva em transação, tarefa, auditoria
                                │ JSON + X-Agent-Token        │
                                ▼ http://10.0.2.2:9101 (NAT)   │
Windows: agente-vbox (Node, 127.0.0.1:9101) ── VBoxManage ─────┤
                                │ clonevm --options link       │
                                ▼                               ▼
              LAB-<usuario>-<n>  (Alpine + xrdp, rede interna "lab", IP do Kea)
```

Por que estas escolhas (detalhes no ADR-005):
- **Agente na NAT, não na host-only:** o Debian já alcança o Windows em `10.0.2.2`; o agente escuta só no loopback do Windows, então não fica exposto na rede física e a VM do Debian não precisou de placa nova.
- **Alpine mínimo + openbox:** o PC tem 5,7 GB de RAM. Os perfis são P1 = 1 vCPU/192 MiB e P2 = 2 vCPU/384 MiB; o pool do laboratório é 512 MiB, cada usuário tem cota de 1 instância e o console só liga uma VM se o Windows tiver pelo menos 150 MiB livres. Para caber, o Debian passou de 2048 para 1536 MB (voltar: com ele desligado, `VBoxManage modifyvm virtual-debian --memory 2048`).
- **Clone linkado:** cada VM ocupa poucos MB de disco (diferencial sobre o snapshot `v1`).
- **Hostname e senha pelo BIOS (DMI):** o agente grava `DmiSystemSerial` (hostname) e `DmiBoardSerial` (senha do usuário `aluno`); o serviço `n2lab-identidade` da base aplica no boot. Não precisa de Guest Additions.
- **Prontidão de verdade:** o console só mostra os dados de conexão depois de um handshake RDP (X.224 Connection Confirm) na porta 3389 do IP que o Kea entregou ao MAC da VM.

## 1. Ordem para aplicar

| # | Onde | O que fazer |
|---|---|---|
| 1 | Windows | Fechar Steam, Brave, CurseForge e outros programas pesados; deixar o Debian aberto em modo separado (não em janela normal). Iniciar o agente: `.\iniciar-agente.ps1 -NaInicializacao` na pasta `agente-vbox` |
| 2 | Windows → Debian | Copiar `instalar_sprint3.sh` para o Debian |
| 3 | Debian | `sudo bash instalar_sprint3.sh` e conferir o RESUMO |
| 4 | Ubuntu (navegador) | Abrir `https://192.168.100.10/lab/`, solicitar um P1 e esperar "Disponível" |
| 5 | Ubuntu ou Debian | Ubuntu: Remmina → RDP. Debian: app Conexões (`gnome-connections`) → RDP. IP mostrado, usuário `aluno` e a senha mostrada; no xterm: `hostname ; nproc ; free -m` |
| 6 | Ubuntu (navegador) | Desligar, iniciar de novo, excluir. Testes T-VDI abaixo |

## 2. Testes (evidências)

| ID | Teste | Esperado |
|---|---|---|
| T-VDI-01 | Abrir /lab/ | Catálogo com `BASE-LINUX-v1`, SHA-256 do disco, perfis P1 e P2 |
| T-VDI-02 | Solicitar P1 | 202; estados Solicitada → Em criação → Iniciando → Disponível; VM `LAB-<usuario>-1` com UUID próprio no VirtualBox |
| T-VDI-03 | Conferir perfil no desktop | `hostname` = `lab-<usuario>-1`, `nproc` = 1, `free -m` ≈ 192 MiB no total |
| T-VDI-04 | Dados de conexão | Só aparecem depois do teste RDP; outro usuário não vê |
| T-VDI-05 | Segunda solicitação do mesmo usuário | 409 "Cota atingida" e evento na auditoria |
| T-VDI-06 | Repetir o mesmo `tarefa_id` | Resposta "repetida", nenhum clone novo |
| T-VDI-07 | RAM livre do Windows abaixo de 150 MiB | 429 "Memória insuficiente no host" (nada é reservado) |
| T-VDI-08 | Outro usuário chama `/api/lab/instancias/<id>/acao/` | 403 e evento NEGADO |
| T-VDI-09 | Parar o agente no meio de uma criação, religar e "Reconciliar" | Estado corrigido pela VM real do host (adotada pela `operacao_id` ou falha com reserva liberada) |
| T-VDI-10 | Excluir | VM e disco diferencial somem; a base e as VMs Debian/Ubuntu ficam intactas (o agente recusa VMs sem prefixo `LAB-` e marca `N2LAB`) |

## 3. Se algo der errado

- **Console diz "agente do host não respondeu":** no Windows, `.\iniciar-agente.ps1` (log em `agente-vbox\agente.log`).
- **Fica em "Iniciando" muito tempo:** a VM não pegou IP do Kea (Debian ligado?) ou o xrdp não subiu. O console continua testando a cada 5 s.
- **Voltar o console ao estado anterior:** `sudo bash /root/backup-sprint3-*/reverter.sh` (as VMs do Windows não são tocadas).
- **Apagar uma VM do laboratório à mão:** VirtualBox → botão direito em `LAB-...` → Remover → Apagar todos os arquivos. Nunca apague `BASE-LINUX-v1`.

## 4. Resultado do teste (2026-12-04)

Roteiro automático `testes/teste_lab_e2e.py` rodado no Debian contra o VirtualBox real: **21 de 21 verificações OK** (log em `evidencias/e2e.log`). Um P1 ficou pronto em 34 s, desligou em 6 s, religou em 25 s e foi excluído em 3 s; cota, idempotência, 403 para outro usuário, reconciliação e auditoria conferidos. Sessão RDP conferida pelo Debian (app Conexões) em `LAB-admin-1`: `hostname` = `lab-admin-1`, `nproc` = 1, `free -m` = 151 MiB (captura em `evidencias/T-VDI-01-rdp-lab-admin-1.png`). Métricas por VM conferidas depois da correção do agente (CPU 3,8%, 228 MiB medidos no host).

Limpeza feita junto: os arquivos antigos com a senha do FTP (`console/views-backup-ftp.py` e `backups-seguranca/`) saíram de `~/console-n2` para `~/arquivo-ftp-antigo` (pasta privada, fora do repositório).
