# 03 · Infraestrutura, máquinas virtuais e topologia

> Valores copiados do ambiente real. Comandos de conferência no fim de cada tabela.

## 1. Hipervisor e host físico

| Item | Valor |
|---|---|
| Host físico | Windows 11 Home Single Language (10.0.26300) · CPU AMD Ryzen 3 7320U, 4 núcleos/8 threads · RAM 5,7 GiB · disco C: 42 GB livres (2026-12-04) |
| Hipervisor | Oracle VirtualBox 7.2.16r174877 sobre Hyper-V (Guest Additions 7.2.16 no Ubuntu) |
| Usuário que administra as VMs | `alexs` (Windows) |

Conferir no host (PowerShell): `& "C:\Program Files\Oracle\VirtualBox\VBoxManage.exe" --version`, `list vms`, `list dhcpservers`, `list hostonlyifs`.

## 2. Máquinas virtuais

| VM | Sistema | vCPU | RAM | Disco | Adaptadores | Função |
|---|---|---|---|---|---|---|
| `servidor-n2-teste` | Debian 13 (trixie) | 2 | 1,5 GiB (era 2 GiB até a Sprint 3) | VDI dinâmico de 15 GiB | 1: NAT (`enp0s3`, 10.0.2.15, só atualizações) · 2: Rede interna `lab` (`enp0s8`, 192.168.100.10/24 estático) · (sem placa host-only: o agente do laboratório é alcançado pela NAT em `10.0.2.2:9101`) | Console, agente, serviços da N1, BIND, Kea, HAProxy |
| `virtual-ubuntu` | Ubuntu 26.04 LTS | 1 | 1,5 GiB (era 2,5 GiB) | VDI dinâmico de 20 GiB | 1: Rede interna (`enp0s3`, MAC `08:00:27:2a:65:0c`, 192.168.100.20 por reserva DHCP) | Cliente de teste: navegador, `dig`, cliente RDP |
| `BASE-LINUX-v1` | Alpine Linux 3.25 virt + xrdp 0.10 + openbox | 1 | 384 MiB (só na preparação) | VDI dinâmico de 2 GiB, snapshot `v1` | Rede interna `lab` (MAC regenerado nos clones) | Imagem-base desligada do laboratório virtual (grupo `/N2-Laboratorio`) |
| `LAB-<usuario>-<n>` | clone da base | perfil (P1 1 / P2 2) | perfil (P1 192 / P2 384 MiB) | clone vinculado (diferencial sobre `v1`, poucos MB) | Rede interna `lab`, IP da faixa dinâmica do Kea | Desktops criados pelo console |

Conferir: no Debian `ip -br addr; ip -br link`; no Ubuntu `ip -br addr; ip link show enp0s3`.

## 3. Endereçamento

| Endereço | Nome DNS | Uso | Origem |
|---|---|---|---|
| 192.168.100.10 | `servidor`, `ns1`, `site`, `mail`, `console` `.empresa.test` | Debian | Estático (preservado da N1) |
| 192.168.100.20 | `ubuntu.empresa.test` | Ubuntu | Reserva DHCP por MAC |
| 192.168.100.21–99 | — | Reservas futuras e testes (`intranet` = .30 no T-DNS-01) | Fora da faixa dinâmica |
| 192.168.100.100–150 | — | Clientes sem reserva e desktops do laboratório | Faixa dinâmica do Kea |
| 10.0.2.2:9101 | — | Agente VirtualBox do host visto pela NAT do Debian (Sprint 3) | Loopback do Windows `127.0.0.1:9101` (sem rede host-only) |
| 10.0.2.15 | — | NAT do Debian (só atualizações) | DHCP do VirtualBox NAT |

Sub-rede interna: `192.168.100.0/24`, **sem gateway** (o Debian não roteia; o Kea não anuncia `routers`). DNS entregue pelo DHCP: `192.168.100.10`; domínio e busca: `empresa.test`.

## 4. Topologia, fluxos e portas

```mermaid
flowchart TB
  subgraph HOST["Host físico Windows · VirtualBox"]
    AGV["Agente VirtualBox (Node)<br/>127.0.0.1:9101"]
    subgraph INT["Rede interna 192.168.100.0/24 (sem gateway)"]
      DEB["Debian 13 · 192.168.100.10 (enp0s8)<br/>Apache :443 (TLS) → gunicorn 127.0.0.1:8001 (console)<br/>console-agent 127.0.0.1:9001<br/>BIND :53 · Kea :67 · HAProxy (Sprint 4)<br/>apache2 :80 · vsftpd :21 · postfix :25 · dovecot :143 · ssh :22"]
      UBU["Ubuntu 26.04 · 192.168.100.20 (enp0s3)"]
      LAB["LAB-* · 192.168.100.100–150<br/>xrdp :3389"]
    end
  end
  NAT(("NAT VirtualBox<br/>Internet só p/ apt"))
  UBU -- "HTTPS 443 (console)" --> DEB
  UBU -- "DNS 53/udp,tcp" --> DEB
  UBU -- "DHCP 67/68 udp" --> DEB
  UBU -- "RDP 3389" --> LAB
  LAB -- "DHCP / DNS" --> DEB
  DEB -- "HTTP + X-Agent-Token via NAT 10.0.2.2:9101" --> AGV
  DEB -- enp0s3 --> NAT
```

| Origem | Destino | Porta/proto | Finalidade | Restrição |
|---|---|---|---|---|
| Ubuntu | Debian | 443/tcp (HTTPS; `http://console.empresa.test` redireciona) | Console web | Somente rede interna; gunicorn só em 127.0.0.1:8001 |
| Ubuntu, LAB-* | Debian | 53/udp+tcp | DNS | ACL `lab` (127.0.0.0/8, 192.168.100.0/24) |
| Ubuntu, LAB-* | Debian | 67/udp ↔ 68/udp | DHCP | Kea escuta só em `enp0s8` |
| Ubuntu | Debian | 21, 22, 25, 80, 143/tcp | Serviços da N1 (fluxos legados sem TLS, isolados) | Somente rede interna |
| Django | console-agent | 9001/tcp em 127.0.0.1 | Execução privilegiada | Token `X-Agent-Token`; loopback |
| Django | Agente VirtualBox | 9101/tcp, `10.0.2.2` pela NAT do Debian | Provisionamento de VMs | Agente só no loopback do Windows + token `X-Agent-Token` |
| Ubuntu | LAB-* | 3389/tcp | Desktop remoto | Credencial própria da instância |
| Cliente de carga | HAProxy | 8088/tcp em 192.168.100.10 (backends web1–3 em 8081–8083 e estatísticas 8404 só locais) | Balanceamento | Rede interna |
| Debian | Internet | via NAT | `apt` | Nenhum serviço escuta na NAT |

## 5. Dependências entre serviços

| Serviço | Depende de | Observação |
|---|---|---|
| Console (Django) | SQLite, console-agent, protocolos FTP/SMTP/IMAP | Sem o agente, estados aparecem como "desconhecido", não "parado" |
| console-agent | systemd, validadores (`named-checkzone`, `kea-dhcp4`, `sshd`, `postfix`, `doveconf`) | Independe do SSH: é o caminho de recuperação do SSH |
| BIND 9 | `/var/lib/console-agent/dns/registros.json` (fonte da verdade), `/etc/bind/zones/` | Zonas geradas pelo agente |
| Kea | `/etc/kea/kea-dhcp4.conf`, `/var/lib/kea/kea-leases4.csv`, socket `/run/kea/kea4-ctrl-socket` | Opção DNS aponta para o BIND |
| Clientes por nome | BIND + DHCP (DNS entregue) + systemd-resolved no cliente | `/etc/hosts` sem entradas de teste |
| Laboratório virtual | Agente no host (Node), NAT do Debian, base desligada, Kea (endereço da instância) | Console mostra "agente do host não respondeu" e não reserva nada; as VMs existentes continuam |
| HAProxy | Backends de teste, agente (Runtime API) | health check tira o backend do pool; se o `lb-adaptativo` parar, os pesos ficam congelados no último valor |

## 6. Migração do cliente para DHCP e reversão

**Situação anterior (registrada em `~/backup-sprint2/` no Ubuntu):** systemd-networkd via netplan, `enp0s3` com `192.168.100.20/24` estático, `resolv.conf` fixo em `8.8.8.8` (inalcançável, pois não há rota para fora) e `/etc/hosts` com `192.168.100.10 site.empresa.test mail.empresa.test`.

**Passos executados (Ubuntu, usuário `aleks`, com o console da VM aberto):**
1. Backup: `ip -br addr`, `/etc/hosts`, `/etc/resolv.conf`, `/etc/netplan/`, saídas de `nmcli` e `networkctl` em `~/backup-sprint2/`.
2. Remover só a linha de teste do hosts: `sudo sed -i '/site\.empresa\.test/d' /etc/hosts`.
3. Apontar o resolvedor para o systemd-resolved: `sudo ln -sf /run/systemd/resolve/stub-resolv.conf /etc/resolv.conf`.
4. Netplan com `dhcp4: true` em `enp0s3` e `sudo netplan apply`.
5. Conferir: `ip -br addr show enp0s3` → `192.168.100.20/24 metric 100`; `resolvectl status enp0s3` → DNS `192.168.100.10`; `networkctl status enp0s3` → "192.168.100.20 (DHCPv4 via 192.168.100.10)".

Evidência: `evidencias/sprint2/ubuntu-migracao-dhcp.png`, `T-DNS-ubuntu-consultas.png`.

**Antes de ativar o Kea**, conferido que não há outro DHCP no segmento: `VBoxManage list dhcpservers` no host: só o DHCP da rede host-only do VirtualBox (192.168.56.0/24), que nenhuma VM do projeto usa; nenhum servidor na rede interna `lab`. O Kea não escuta na NAT nem em bridge.

**Reversão:**
```bash
sudo cp ~/backup-sprint2/netplan-antes/*.yaml /etc/netplan/
sudo netplan apply
sudo cp ~/backup-sprint2/resolv.conf.antes /etc/resolv.conf   # se precisar do arquivo fixo
sudo cp ~/backup-sprint2/hosts.antes /etc/hosts               # só se quiser as entradas antigas
```
No Debian, parar o DHCP sem perder a configuração: `sudo systemctl stop kea-dhcp4-server`.

## 7. Uso do DNS interno

- Clientes recebem `192.168.100.10` pelo DHCP; `getent hosts site.empresa.test` comprova a integração pelo resolvedor do sistema e `dig @192.168.100.10` comprova o servidor.
- `curl http://site.empresa.test/` respondeu `200` no Ubuntu (aceitação 8.1).
- Cache do cliente: `resolvectl flush-caches` antes de cada teste.

## 8. O que foi preservado, alterado e acrescentado desde a N1

| Tipo | Item |
|---|---|
| Preservado | IP estático do Debian `192.168.100.10`; rede interna `192.168.100.0/24`; Apache, vsftpd, Postfix, Dovecot e OpenSSH e suas portas; site publicado |
| Alterado | Ubuntu passou de IP estático para DHCP com reserva (mesmo `.20`); resolvedor do Ubuntu passou de `8.8.8.8`/hosts para o BIND interno; serviços passaram a ser controlados pelo agente |
| Acrescentado | console-agent (127.0.0.1:9001); BIND 9 (`named`, :53); Kea DHCPv4 (:67); console Django; HTTPS no Apache `[2.5]`; agente VirtualBox no Windows (127.0.0.1:9101, via NAT) e VMs `LAB-*` na rede interna `[3]`; HAProxy `[4]` |

## 9. Recriação das VMs

1. **Debian:** instalar Debian 13 mínimo com SSH; adaptador 1 NAT, adaptador 2 rede interna; configurar `enp0s8` estático `192.168.100.10/24` sem gateway em `/etc/network/interfaces`; reinstalar os serviços da N1 conforme a documentação da N1; seguir [08 · Implantação](08-implantacao-e-operacao.md) para console, agente, BIND e Kea.
2. **Ubuntu:** instalar Ubuntu 26.04 Desktop; um adaptador na rede interna; netplan com `dhcp4: true`; instalar `bind9-dnsutils curl` e o cliente RDP (`freerdp3-x11` ou `remmina`; no Debian a sessão RDP de teste usou o app Conexões, `gnome-connections`); criar reserva do novo MAC pelo console.
3. **BASE-LINUX-v1:** Alpine 3.25 virt + xrdp + openbox, receita em `sprint3/base/provisionar_base.sh` (usuário `aluno`, root bloqueado, `machine-id` removido, identidade por DMI); SHA-256 do disco em `catalogo.json`; snapshot `v1`.
