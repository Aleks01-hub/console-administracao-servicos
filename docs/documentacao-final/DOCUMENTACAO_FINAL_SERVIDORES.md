<div class="capa">

<p class="instituicao">IFCE Campus Acopiara · Projeto Final N2 · Prof. Matias</p>

# Documentação Final

## Inicialização e Operação dos Servidores

<p class="sub">Console N2 · Console integrado de serviços de rede da empresa fictícia <code>empresa.test</code></p>

<p class="sub">Todas as etapas de início dos servidores, do começo do semestre (ambiente base e serviços da N1) até a parte final (DNS, DHCP, HTTPS, laboratório virtual, balanceamento adaptativo, testes e resultados).</p>

| | |
|---|---|
| Responsável | Alex (`Aleks01-hub`) |
| Repositório | `github.com/Aleks01-hub/console-administracao-servicos` |
| Versão avaliada | tag `entrega-final-n2` |
| Data deste documento | 10/12/2026 |

</div>

<div class="quebra"></div>

## Sumário

1. Como ler este documento
2. Linha do tempo do semestre
3. Etapa 0 · Ambiente base: hospedeiro, VMs e rede
4. Etapa 1 · N1: laboratório de infraestrutura e serviços (Partes 1 e 2)
5. Etapa 2 · N2 Parte 1: console web integrado
6. Etapa 3 · N2 Parte 2: agente local, auditoria e operação dos serviços (Sprint 1)
7. Etapa 4 · DNS com BIND 9 (Sprint 2, incremento 1)
8. Etapa 5 · DHCP com Kea DHCPv4 (Sprint 2, incremento 2)
9. Etapa 6 · Integração do agente e do console com DNS/DHCP e migração do Ubuntu (Sprint 2)
10. Etapa 7 · HTTPS e endurecimento do console (Sprint 2.5)
11. Etapa 8 · Laboratório virtual sob demanda (Sprint 3, incremento 3)
12. Etapa 9 · Balanceamento adaptativo com HAProxy (Sprint 4, incremento 4)
13. Ordem de inicialização do ambiente completo (dia a dia)
14. Testes e resultados
15. Backup, atualização, reversão e diagnóstico
16. Referências no repositório

<div class="quebra"></div>

## 1. Como ler este documento

Cada etapa segue a ordem real em que o ambiente foi montado durante o semestre. Em cada uma há:

- **Objetivo:** o que a etapa entrega.
- **Onde e como quem:** máquina (Windows hospedeiro, Debian ou Ubuntu) e usuário.
- **Passo a passo:** os comandos usados para instalar, configurar e **iniciar** o serviço.
- **Conferência:** como provar que o serviço subiu.
- **Reversão:** como voltar ao estado anterior, quando existe.

Convenções: valores entre `< >` dependem do ambiente; `sudo` indica execução como `root`. Os comandos da N1 e da N2 Parte 1 seguem os enunciados da disciplina; os demais foram tirados da documentação técnica do repositório (`docs/03`, `docs/06`, `docs/08`, guias das sprints e ADRs), que continua sendo a referência detalhada.

## 2. Linha do tempo do semestre

| Fase | O que foi iniciado | Serviços / processos novos |
|---|---|---|
| N1 Parte 1 | Laboratório VirtualBox (Debian multihomed + Ubuntu, rede `lab`), IP, ARP, Apache, vsftpd, Samba, diagnóstico e experimentos de falha | `apache2` :80, `vsftpd` :21, `smbd` :445 |
| N1 Parte 2 | Serviços da empresa: site e portal de arquivos, correio e acesso remoto | `postfix` :25, `dovecot` :143, `ssh` :22 |
| N2 Parte 1 | Console web em Django com login, perfis, mockup, métricas, FTP, e-mail, SSH e logs, demonstrado em aula | `runserver` :8080 |
| N2 Parte 2 · Sprint 1 | Agente local privilegiado, ciclo de vida dos serviços, configuração validada, auditoria e tarefas | `console-agent` 127.0.0.1:9001 |
| Sprint 2 | Incremento 1 (DNS) e incremento 2 (DHCP); Ubuntu migrado para DHCP e DNS interno | `named` :53, `kea-dhcp4-server` :67 |
| Sprint 2.5 | HTTPS no painel, gunicorn como serviço, cookies seguros, limite de login | `console-n2` (gunicorn 127.0.0.1:8001), Apache :443 |
| Sprint 3 | Incremento 3: laboratório virtual (clones de `BASE-LINUX-v1` com RDP) | Agente VirtualBox no Windows 127.0.0.1:9101, VMs `LAB-*` |
| Sprint 4 | Incremento 4 (opção 11): balanceamento adaptativo e experimento de carga | `haproxy` :8088, `lb-backend@web1..3`, `lb-adaptativo` |
| Entrega | README, documentação, ADRs, testes, evidências, tag e este documento | — |

```text
   Início do semestre                                                    Parte final
   ───────────────────────────────────────────────────────────────────────────────────►
   N1 P1 ──► N1 P2 ──► N2 P1 ──► Sprint 1 ──► Sprint 2 ──► Sprint 2.5 ──► Sprint 3 ──► Sprint 4 ──► Entrega
   base     Django     agente      DNS+DHCP     HTTPS          laboratório   HAProxy       docs+tag
```

## 3. Etapa 0 · Ambiente base: hospedeiro, VMs e rede

**Objetivo:** ter as máquinas virtuais e a rede interna onde todos os serviços rodam.

### 3.1 Hospedeiro e hipervisor

| Item | Valor |
|---|---|
| Host físico | Windows 11 · AMD Ryzen 3 7320U (4 núcleos/8 threads) · 5,7 GiB de RAM |
| Hipervisor | Oracle VirtualBox 7.2.16 sobre Hyper-V |
| Usuário que administra as VMs | `alexs` (Windows) |

Conferência no Windows (PowerShell):

```powershell
& "C:\Program Files\Oracle\VirtualBox\VBoxManage.exe" --version
& "C:\Program Files\Oracle\VirtualBox\VBoxManage.exe" list vms
& "C:\Program Files\Oracle\VirtualBox\VBoxManage.exe" list dhcpservers
```

### 3.2 Máquinas virtuais

| VM | Sistema | vCPU / RAM | Rede | Função |
|---|---|---|---|---|
| `servidor-n2-teste` | Debian 13 (trixie) | 2 / 1,5 GiB (2 GiB até a Sprint 3) | NAT (`enp0s3`, só `apt`) + rede interna `lab` (`enp0s8`, 192.168.100.10/24 estático) | Console, agente, serviços da N1, BIND, Kea, HAProxy |
| `virtual-ubuntu` | Ubuntu 26.04 LTS | 1 / 1,5 GiB | Rede interna (`enp0s3`, 192.168.100.20 por reserva DHCP) | Cliente de teste: navegador, `dig`, RDP, carga |
| `BASE-LINUX-v1` | Alpine 3.25 + xrdp + openbox | 1 / 384 MiB (só na preparação) | Rede interna `lab` | Imagem-base desligada do laboratório (snapshot `v1`) |
| `LAB-<usuario>-<n>` | clone vinculado da base | P1 1/192 MiB · P2 2/384 MiB | Rede interna, IP da faixa dinâmica | Desktops criados pelo console |

### 3.3 Endereçamento

| Endereço | Nome DNS | Uso |
|---|---|---|
| 192.168.100.10 | `servidor`, `ns1`, `site`, `mail`, `console` `.empresa.test` | Debian (estático, preservado da N1) |
| 192.168.100.20 | `ubuntu.empresa.test` | Ubuntu (reserva DHCP por MAC) |
| 192.168.100.21–99 | — | Reservas futuras e testes |
| 192.168.100.100–150 | — | Faixa dinâmica do Kea (clientes sem reserva e desktops `LAB-*`) |
| 10.0.2.2:9101 | — | Agente VirtualBox do Windows visto pela NAT do Debian |

Sub-rede interna `192.168.100.0/24` **sem gateway**: o Debian não roteia e o Kea não anuncia `routers`.

### 3.4 Passo a passo de preparação do Debian

1. Instalar o Debian 13 mínimo com SSH. Adaptador 1 em NAT; adaptador 2 em **Rede interna** `lab`.
2. Configurar o IP estático da interface interna, sem gateway (Debian, `root`):

```bash
ip -br addr                        # descobrir a interface interna (enp0s8) e a NAT (enp0s3)
sudo nano /etc/network/interfaces
#   auto enp0s8
#   iface enp0s8 inet static
#       address 192.168.100.10/24
sudo systemctl restart networking
ip -br addr show enp0s8            # 192.168.100.10/24
```

3. Ubuntu: instalar o Ubuntu 26.04 Desktop com um adaptador na rede interna. Até a Sprint 2 ele usou IP estático 192.168.100.20; a partir da Sprint 2 passou a usar DHCP com reserva (Etapa 6).

**Topologia final:**

```text
 Host físico Windows · VirtualBox
 ├─ Agente VirtualBox (Node) 127.0.0.1:9101  ◄── HTTP + X-Agent-Token via NAT 10.0.2.2:9101 ──┐
 └─ Rede interna 192.168.100.0/24 (sem gateway)                                               │
    ├─ Debian 192.168.100.10 (enp0s8) ────────────────────────────────────────────────────────┘
    │    Apache :80/:443 → gunicorn :8001 (Django) · console-agent 127.0.0.1:9001
    │    BIND :53 · Kea :67 · HAProxy :8088 · vsftpd :21 · postfix :25 · dovecot :143 · ssh :22
    ├─ Ubuntu 192.168.100.20 (enp0s3) — navegador, dig, RDP, carga.py
    └─ LAB-* 192.168.100.100–150 — xrdp :3389
 NAT do VirtualBox — Internet só para apt (nenhum serviço escuta nela)
```

## 4. Etapa 1 · N1: laboratório de infraestrutura e serviços (início do semestre)

**Objetivo:** construir e entender o laboratório de servidores da empresa fictícia `empresa.test`. Tudo o que vem depois foi construído sobre esta base, que foi **preservada** até o fim do semestre: mesmas VMs, mesma rede, mesmos IPs, nomes e portas.

> **Como esta etapa foi avaliada:** na N1, o professor não pediu prints nem relatório. Cada passo foi executado seguindo o documento de laboratório da disciplina e **demonstrado ao vivo** em aula. Por isso esta seção registra o que foi feito, com os comandos do roteiro, e os comandos de conferência que comprovam o estado do ambiente.

### 4.1 N1 Parte 1 · Laboratório de infraestrutura de redes virtualizadas

**a) Rede no VirtualBox (VMs desligadas)**

| VM | Adaptador 1 | Adaptador 2 |
|---|---|---|
| Debian 13 (servidor *multihomed*) | NAT (`enp0s3`, IP dinâmico, acesso externo e `apt`) | Rede Interna `lab` (`enp0s8`), cabo conectado |
| Ubuntu (cliente) | Rede Interna `lab` (`enp0s3`), cabo conectado | — |

Plano de endereçamento: rede `192.168.100.0/24` (máscara 255.255.255.0, broadcast 192.168.100.255). Debian `192.168.100.10`, Ubuntu `192.168.100.20`, sem roteador entre eles (mesmo segmento de camada 2).

**b) Endereçamento IP e rotas**

```bash
# Debian: inspecionar e configurar a interface experimental
ip link; ip -br link; ip -br addr
sudo ip link set enp0s8 up
sudo ip addr add 192.168.100.10/24 dev enp0s8
ip addr show enp0s8; ip route        # rota conectada 192.168.100.0/24 dev enp0s8 proto kernel
# Debian: interface NAT e rota default
sudo dhclient enp0s3
ip addr show enp0s3; ip route        # default via 10.0.2.2 dev enp0s3
ping -c 3 8.8.8.8; ping -c 3 deb.debian.org; cat /etc/resolv.conf; resolvectl status

# Ubuntu: cliente na rede interna (sem gateway)
sudo ip link set enp0s3 up
sudo ip addr add 192.168.100.20/24 dev enp0s3
ip addr show enp0s3; ip route
```

O endereço `192.168.100.10/24` do Debian foi depois gravado de forma permanente (`/etc/network/interfaces`, Etapa 0), e o do Ubuntu foi fixado no netplan até a Sprint 2, quando passou para DHCP com reserva.

**c) ARP, vizinhança e ICMP**

```bash
ip neigh                                   # Ubuntu, antes
ping -c 1 192.168.100.10
ip neigh                                   # 192.168.100.10 dev enp0s3 lladdr … REACHABLE
sudo tcpdump -ni enp0s8 arp                # Debian: ARP Request/Reply e ICMP Echo
sudo ip neigh flush dev enp0s3             # Ubuntu: força nova resolução
```

**d) Servidor HTTP com Apache**

```bash
sudo apt update && sudo apt install -y apache2
systemctl status apache2
ss -lntp | grep ':80'                      # 0.0.0.0:80
sudo nano /var/www/html/index.html         # página "Infraestrutura cliente-servidor operacional"
curl -v http://localhost/                  # Debian
curl -v http://192.168.100.10/             # Ubuntu
sudo tcpdump -ni enp0s8 tcp port 80        # SYN, SYN-ACK, ACK
nc -vz 192.168.100.10 80                   # Ubuntu: teste da camada de transporte
```

**e) Serviço FTP com vsftpd**

```bash
sudo apt install -y vsftpd
sudo systemctl enable --now vsftpd
ss -lntp | grep ':21'
sudo adduser ftpuser
sudo mkdir -p /srv/ftp/ftpuser
sudo chown ftpuser:ftpuser /srv/ftp/ftpuser && sudo chmod 750 /srv/ftp/ftpuser
sudo nano /etc/vsftpd.conf
#   listen=YES  listen_ipv6=NO  anonymous_enable=NO  local_enable=YES  write_enable=YES
#   chroot_local_user=YES  allow_writeable_chroot=YES  local_root=/srv/ftp/$USER  xferlog_enable=YES
sudo systemctl restart vsftpd
# Ubuntu: ftp 192.168.100.10 → put arquivo.txt · ls · get arquivo.txt arquivo_baixado.txt · quit
```

**f) Compartilhamento SMB com Samba**

```bash
sudo apt install -y samba
sudo systemctl enable --now smbd nmbd
ss -lntp | egrep ':(139|445)\b'
sudo mkdir -p /srv/samba/compartilhado
sudo groupadd sambagrp || true
sudo chgrp -R sambagrp /srv/samba/compartilhado && sudo chmod 2775 /srv/samba/compartilhado
sudo adduser smbuser && sudo usermod -aG sambagrp smbuser
sudo smbpasswd -a smbuser && sudo smbpasswd -e smbuser
sudo nano /etc/samba/smb.conf
#   [compartilhado]  path = /srv/samba/compartilhado  browseable = yes  read only = no
#   valid users = smbuser  force group = sambagrp  create mask = 0664  directory mask = 2775
testparm
sudo systemctl restart smbd nmbd
# Ubuntu:
sudo apt install -y smbclient cifs-utils
smbclient -L 192.168.100.10 -U smbuser
mkdir -p ~/mnt/compartilhado
sudo mount -t cifs //192.168.100.10/compartilhado ~/mnt/compartilhado -o username=smbuser
echo "teste samba" > ~/mnt/compartilhado/teste.txt; ls -l ~/mnt/compartilhado
sudo umount ~/mnt/compartilhado
```

O Samba fez parte só do laboratório da N1; o console da N2 trabalha com os cinco serviços listados no enunciado da N2 (Apache, vsftpd, Postfix, Dovecot e OpenSSH).

**g) Observabilidade, diagnóstico em camadas e experimentos de falha**

- Fontes de evidência usadas: `ps aux`, `systemctl status`, `ss -lntp`, `journalctl -u <serviço>`, `ip -s link`, `ip route`, `ip neigh` e `tcpdump -ni enp0s8`.
- Diagnóstico em 12 perguntas, da VM ligada até a permissão do arquivo, separando L2, L3, L4 e L7.
- Experimentos obrigatórios: **A** rede interna trocada de `lab` para `lab2` (falha de camada 2); **B** máscara incorreta; **C** `systemctl stop apache2` comparando ping, curl e captura em `laboratorio.pcap`; **D** permissão Unix removida no diretório do FTP/Samba; **E** falha de resolução de nomes.
- Capturas analisadas: ARP + ICMP, HTTP e FTP/SMB (MAC, IP, portas, handshake, requisição/resposta e encerramento).

### 4.2 N1 Parte 2 · Serviços da empresa

Sobre a mesma rede, o servidor passou a oferecer os serviços da empresa que a N2 reaproveitou:

| Item | Configuração final da N1 |
|---|---|
| Nomes | `site.empresa.test` e `mail.empresa.test` → 192.168.100.10 (no `/etc/hosts` do Ubuntu; na Sprint 2 passaram para o DNS próprio) |
| Site (HTTP) | **Apache** com o site da empresa e o diretório `/srv/portal/arquivos` publicado em `http://site.empresa.test/arquivos/`; o `www-data` só **lê** esse diretório |
| Arquivos (FTP) | **vsftpd** escutando em `192.168.100.10:21`, conta `ftpuser` gravando em `/srv/portal/arquivos` |
| Correio | **Postfix** (SMTP :25) e **Dovecot** (IMAP :143) com caixas **Maildir**, contas `aluno@empresa.test` e `suporte@empresa.test` |
| Acesso remoto | **OpenSSH** com chave (`~/.ssh/id_ed25519_redes_n1` no Ubuntu, usuário `administrador`) e `AllowUsers` limitando quem entra |

Inicialização (Debian, `root`):

```bash
sudo apt install -y postfix dovecot-imapd openssh-server
sudo systemctl enable --now apache2 vsftpd postfix dovecot ssh
```

### 4.3 Conferência da N1 (comandos de referência)

**Serviços e portas (Debian):**

```bash
ip -br addr
systemctl status apache2 vsftpd postfix dovecot ssh --no-pager
sudo ss -lntp | grep -E ':(21|22|25|80|143) '
for servico in apache2 vsftpd postfix dovecot ssh; do
  systemctl show "$servico" -p Id -p LoadState -p ActiveState -p SubState
done
```

**Nomes e site (Ubuntu):**

```bash
getent hosts site.empresa.test mail.empresa.test
curl --fail --max-time 5 http://site.empresa.test/
```

**FTP e publicação HTTP com integridade (Ubuntu):** os três hashes precisam ser iguais.

```bash
curl --user ftpuser --ftp-pasv --max-time 30 -T relatorio.pdf ftp://192.168.100.10/arquivos/relatorio.pdf
curl --user ftpuser --ftp-pasv -o copia-ftp.pdf ftp://192.168.100.10/arquivos/relatorio.pdf
curl --fail -o copia-http.pdf http://site.empresa.test/arquivos/relatorio.pdf
sha256sum relatorio.pdf copia-ftp.pdf copia-http.pdf
```

**Permissões do diretório publicado (Debian):** leitura deve dar `0` e escrita deve dar valor diferente de zero.

```bash
sudo -u www-data test -r /srv/portal/arquivos/relatorio.pdf; echo $?
sudo -u www-data test -w /srv/portal/arquivos; echo $?
```

**Correio (Debian):** entrega na caixa do destinatário e cópia em Enviados do remetente.

```bash
sudo doveadm mailbox list -u aluno
sudo doveadm search -u suporte mailbox INBOX HEADER Subject "Teste N2"
sudo doveadm search -u aluno mailbox Sent HEADER Subject "Teste N2"
```

**SSH e logs:**

```bash
ssh -i ~/.ssh/id_ed25519_redes_n1 administrador@192.168.100.10      # Ubuntu
sudo journalctl -u ssh -u vsftpd -u dovecot --since "10 minutes ago" -n 100 --no-pager
sudo tail -n 30 /var/log/apache2/access.log
```

| Serviço | Pacote / unidade | Porta | Versão final |
|---|---|---|---|
| Site | `apache2` | 80/tcp | 2.4.68 |
| Arquivos | `vsftpd` | 21/tcp | 3.0.5 |
| Correio (envio) | `postfix` | 25/tcp | 3.10.13 |
| Correio (leitura) | `dovecot` | 143/tcp | 2.4.1 |
| Acesso remoto | `ssh` (OpenSSH) | 22/tcp | 10.0p2 |

## 5. Etapa 2 · N2 Parte 1: console web integrado

**Objetivo:** transformar o laboratório em um produto de software. Um **console web** acessado pelo navegador do Ubuntu passou a operar os cinco serviços da N1 com os dados vindos do Debian. Não é uma página de links: o backend fala os protocolos de verdade.

> **Como esta etapa foi avaliada:** assim como na N1, a Parte 1 foi **demonstrada ao vivo** ao professor, sem exigência de prints. As figuras desta seção foram tiradas depois, no reteste do projeto final, com as mesmas telas.

### 5.1 O que o console entregou

| Requisito do enunciado | Como foi implementado |
|---|---|
| Login, sessão, saída e perfis ADMIN, OPERADOR e LEITOR | Autenticação do Django; grupos ADMIN/OPERADOR/LEITOR; permissão conferida no **backend** a cada rota (o leitor recebe 403 mesmo chamando a rota direto) |
| Mockup avançado | Telas de login, visão geral, FTP, e-mail, SSH e logs, com os recursos da Parte 2 marcados como previstos |
| HTTP | Estado do Apache, teste HTTP com código, duração em ms e horário, e acesso ao site e aos arquivos publicados |
| FTP | Envio pelo formulário e transferência ao vsftpd com `ftplib` em `192.168.100.10`, listagem, download e comparação SHA-256 entre o enviado e o recuperado |
| E-mail | Envio por SMTP (`smtplib`), leitura por IMAP (`imaplib`), cópia gravada em **Enviados**, com falha de envio separada de falha ao salvar a cópia |
| SSH | Identificação do usuário e do servidor; troca **reversível** do hostname estático (valor original `servidor-n2-teste`), com campo validado e botão de restaurar |
| Acompanhamento | CPU, memória, disco e uptime do Debian (`psutil`), gráfico com amostras reais, **polling de 5 s**, horário da última coleta e aviso de dado desatualizado; falha de consulta aparece como **desconhecido** |
| Logs técnicos | Seleção do serviço e quantidade limitada de linhas, lidos no servidor |
| Segredos | `SECRET_KEY` e senhas de teste fora do código, em `.env` (modelo `.env.example` sem segredos) |

### 5.2 Passo a passo de inicialização (Debian, usuário `aleks`)

```bash
sudo apt install -y python3-venv git
git clone https://github.com/Aleks01-hub/console-administracao-servicos ~/console-n2
cd ~/console-n2
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt                  # Django 6.1.2, gunicorn, psutil, paramiko…
cp .env.example .env && chmod 600 .env && nano .env
#   DJANGO_SECRET_KEY=<python3 -c "import secrets; print(secrets.token_urlsafe(50))">
#   DJANGO_DEBUG=False
#   DJANGO_ALLOWED_HOSTS=192.168.100.10,console.empresa.test
#   FTP_HOST=192.168.100.10 · FTP_USER=ftpuser · FTP_PASSWORD=<senha de teste> · MAIL_HOST=192.168.100.10
python manage.py migrate
python manage.py createsuperuser
python manage.py shell -c "from django.contrib.auth.models import Group; [Group.objects.get_or_create(name=n) for n in ('ADMIN','OPERADOR','LEITOR')]"
python manage.py check
```

**Iniciar o console** (forma usada na Parte 1, até a Sprint 2.5):

```bash
cd ~/console-n2 && source venv/bin/activate
python manage.py runserver 0.0.0.0:8080
```

**Conferência:** `sudo ss -lntp | grep 8080` deve mostrar `0.0.0.0:8080`; no Ubuntu, `http://192.168.100.10:8080/login/` responde 200. Se o Ubuntu recusar a porta, o `runserver` parou ou ficou ouvindo só em `127.0.0.1` (problema resolvido de vez na Sprint 2.5, com o gunicorn como serviço).

### 5.3 Verificações de aceitação da Parte 1

| # | Verificação (enunciado 8.2) | Como foi mostrada |
|---|---|---|
| 1 | Entrar, consultar o servidor e ver as métricas reais atualizando | Visão geral com cartões e gráfico em polling de 5 s |
| 2 | Comparar o teste HTTP do console com o cliente | Teste HTTP do console × `curl -w '%{time_total}'` no Ubuntu |
| 3 | Enviar arquivo, listar, baixar e achar na publicação HTTP | Aba Arquivos FTP + link `http://site.empresa.test/arquivos/…` + hash igual |
| 4 | Enviar, ler, responder e ver Enviados após nova sessão | Aba E-mail com `aluno` e `suporte` |
| 5 | Alterar e restaurar o nome do Debian | Aba SSH: troca e botão Restaurar (`servidor-n2-teste`) |
| 6 | Consultar logs e tratar erro sem expor credenciais | Aba Logs; erros mostrados sem senha |
| 7 | Leitor não executa escrita nem pela rota direta | Resposta 403 do backend |

<figure><img src="../../evidencias/sprint2/T-BASE-ftp-upload.png"><figcaption>Figura 1 · Aba Arquivos FTP do console: envio via vsftpd, listagem e link na publicação HTTP.</figcaption></figure>

<figure><img src="../../evidencias/email/T-BASE-email-1-envio-aluno-para-suporte.png"><figcaption>Figura 2 · Aba E-mail: envio SMTP de aluno para suporte, com leitura IMAP e cópia em Enviados.</figcaption></figure>

## 6. Etapa 3 · N2 Parte 2: agente local, auditoria e operação dos serviços (Sprint 1)

**Objetivo:** a N2 Parte 2 evolui o mesmo console com **auditoria persistente** (modelos `AuditoriaEvento` e `TarefaOperacao`: usuário, ação, recurso, resultado, instante e correlação), **administração ampliada** (iniciar, parar e reiniciar os serviços e alterar uma configuração básica validada de vsftpd, Postfix, Dovecot e OpenSSH, com cópia e restauração) e permissões por perfil aplicadas no backend e de novo no executor. Os novos serviços desta parte foram o DNS e o DHCP (Etapas 4 a 6).

Para isso, o Django (sem root) foi separado de quem executa ações privilegiadas. O agente escuta só em `127.0.0.1:9001`, exige o cabeçalho `X-Agent-Token`, trabalha com listas permitidas de serviços e confirma o resultado (`systemctl is-active`, `sshd -t`, `postfix check`, `doveconf -n`) antes de responder sucesso. Decisão registrada no **ADR-001**.

Passo a passo (Debian, `root`):

```bash
cd ~/console-n2
sudo install -d -m 0755 /opt/console-agent
sudo install -m 0755 infra/console-agent/*.py /opt/console-agent/
openssl rand -hex 32 | sudo tee /opt/console-agent/token.key >/dev/null
sudo chown root:aleks /opt/console-agent/token.key && sudo chmod 0640 /opt/console-agent/token.key
sudo install -m 0644 infra/systemd/console-agent.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now console-agent
systemctl is-active console-agent
```

Unidade systemd:

```ini
[Unit]
Description=Console N2 - agente local de execucao
After=network.target

[Service]
ExecStart=/usr/bin/python3 /opt/console-agent/agent.py
Restart=always
RestartSec=2
User=root
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
```

**Conferência:**

```bash
sudo ss -lntp | grep 9001                               # 127.0.0.1:9001
curl -s -o /dev/null -w '%{http_code}\n' -H "X-Agent-Token: errado" -d '{}' http://127.0.0.1:9001/service   # 401
journalctl -u console-agent -n 50 --no-pager
```


<figure><img src="../../evidencias/sprint2/debian-corrigir2.png"><figcaption>Figura 3 · Debian: agente ativo respondendo às rotas /service, /config, /dns e /dhcp; Kea validado e ativo em 192.168.100.10:67.</figcaption></figure>

<figure><img src="../../evidencias/sprint2/T-BASE-servicos-apache-parado-pelo-painel.png"><figcaption>Figura 4 · Serviços da N1 controlados pelo painel por meio do agente (estado, iniciar, parar, reiniciar).</figcaption></figure>

O agente não depende do SSH: é o caminho de recuperação quando o SSH é parado pelo painel.

## 7. Etapa 4 · DNS com BIND 9 (Sprint 2, incremento 1)

**Objetivo:** zona `empresa.test` e reversa `100.168.192.in-addr.arpa` geridas pelo console. A **fonte da verdade** é `/var/lib/console-agent/dns/registros.json`; o agente gera as zonas, valida com `named-checkzone` antes de substituir, guarda a versão anterior e só responde sucesso quando o serial novo aparece no `dig` (ADR-002).

### 7.1 Pré-checagem e pacotes (Debian, `root`)

```bash
ip -br addr                                   # confirmar enp0s8 = 192.168.100.10
sudo apt update
sudo apt install -y bind9 bind9-dnsutils kea-dhcp4-server
named -v ; kea-dhcp4 -v                       # BIND 9.20.30 · Kea 2.6.3
sudo systemctl stop kea-dhcp4-server          # o Kea fica parado até a Etapa 5
```

### 7.2 Configuração e geração das zonas

```bash
sudo cp -a /etc/bind /root/backup-bind-$(date +%F)
sudo cp infra/bind/named.conf.options infra/bind/named.conf.local /etc/bind/
sudo install -d -o root -g bind -m 2755 /etc/bind/zones
sudo install -d -m 0700 /var/lib/console-agent /var/lib/console-agent/dns \
     /var/lib/console-agent/dns/versoes /var/lib/console-agent/dhcp /var/lib/console-agent/dhcp/versoes
sudo install -m 0600 infra/bind/registros.json /var/lib/console-agent/dns/registros.json
sudo python3 - <<'EOF'
import sys, json; sys.path.insert(0, "/opt/console-agent"); import redes
e = json.load(open(redes.DNS["estado"])); d, r = redes._dns_render(e)
redes._escrever_como(redes.DNS["arq_direta"], d, grupo="bind")
redes._escrever_como(redes.DNS["arq_reversa"], r, grupo="bind")
EOF
```

Pontos principais de `named.conf.options`: ACL `lab` (127.0.0.0/8 e 192.168.100.0/24), `listen-on` só em `127.0.0.1` e `192.168.100.10` (nunca na NAT), `allow-query` e `allow-recursion` só para `lab`, `allow-transfer { none; }`, versão oculta.

### 7.3 Validar e iniciar

```bash
sudo named-checkconf /etc/bind/named.conf
sudo named-checkzone empresa.test /etc/bind/zones/db.empresa.test
sudo named-checkzone 100.168.192.in-addr.arpa /etc/bind/zones/db.192.168.100
sudo systemctl restart named && systemctl is-active named
sudo ss -lunp | grep ':53 '
```

**Conferência** (Debian e Ubuntu):

```bash
dig @192.168.100.10 site.empresa.test A +noall +answer
dig @192.168.100.10 -x 192.168.100.10 +short          # servidor.empresa.test.
getent hosts site.empresa.test                        # no Ubuntu, pelo resolvedor do sistema
```

<figure><img src="../../evidencias/sprint2/T-DNS-ubuntu-consultas.png"><figcaption>Figura 5 · Ubuntu: consultas do enunciado (A, MX, TCP, SOA, NXDOMAIN, getent e curl) respondidas pelo BIND.</figcaption></figure>

<figure><img src="../../evidencias/sprint2/T-DNS-01-console-intranet.png"><figcaption>Figura 6 · Tela de DNS do console com os registros da zona empresa.test.</figcaption></figure>

<figure><img src="../../evidencias/sprint2/T-DNS-01-ubuntu-dig.png"><figcaption>Figura 7 · T-DNS-01: registro intranet criado pelo console e consultado no Ubuntu (A e PTR).</figcaption></figure>

## 8. Etapa 5 · DHCP com Kea DHCPv4 (Sprint 2, incremento 2)

**Objetivo:** distribuir endereço, DNS e domínio só na rede interna, com reserva para o Ubuntu (ADR-003).

### 8.1 Antes de ligar: nenhum outro DHCP no segmento

No Windows (PowerShell): `VBoxManage list dhcpservers`. No projeto só apareceu o DHCP da rede host-only (192.168.56.0/24), que nenhuma VM usa. Se houvesse um servidor na rede interna: `VBoxManage dhcpserver modify --network=<rede> --disable`.

### 8.2 Configurar, validar e iniciar (Debian, `root`)

```bash
sudo cp -a /etc/kea /root/backup-kea-$(date +%F)
sed -e "s/INTERFACE_INTERNA/enp0s8/" -e "s/MAC_DO_UBUNTU/08:00:27:2a:65:0c/" \
    infra/kea/kea-dhcp4.conf.example | sudo tee /etc/kea/kea-dhcp4.conf >/dev/null
sudo runuser -u _kea -- kea-dhcp4 -t /etc/kea/kea-dhcp4.conf && echo CONFIG_OK
sudo systemctl enable --now kea-dhcp4-server
sudo ss -lunp | grep ':67 '                    # 192.168.100.10:67
```

Parâmetros principais: interface `enp0s8`; sub-rede `192.168.100.0/24`; faixa `192.168.100.100 – 192.168.100.150`; DNS `192.168.100.10`; domínio e busca `empresa.test`; concessão de 600 s (renovação 300 s); concessões em `/var/lib/kea/kea-leases4.csv`; socket de controle `/run/kea/kea4-ctrl-socket`; reserva `08:00:27:2a:65:0c → 192.168.100.20`.

> A validação roda como `_kea` (`runuser`) porque o AppArmor nega `kea-dhcp4 -t` ao `root`.

**Conferência:** `sudo tcpdump -ni enp0s8 port 67 or port 68` mostra DISCOVER/OFFER/REQUEST/ACK quando o Ubuntu renova; `journalctl -u kea-dhcp4-server -n 50 --no-pager`.

<figure><img src="../../evidencias/sprint2/T-DHCP-01-tcpdump-debian.png"><figcaption>Figura 8 · Debian: tcpdump na enp0s8 mostrando a troca DHCP do Ubuntu com o Kea (192.168.100.10:67).</figcaption></figure>

<figure><img src="../../evidencias/sprint2/T-DHCP-01-concessao-ubuntu-console.png"><figcaption>Figura 9 · Tela de DHCP do console: Kea ativo, faixa 100–150 e concessão real do Ubuntu.</figcaption></figure>

## 9. Etapa 6 · Integração com o agente, o console e o Ubuntu (Sprint 2)

### 9.1 Agente

O módulo `redes.py` (adaptadores BIND e Kea) foi instalado em `/opt/console-agent/` e o `agent.py` passou a atender as rotas `POST /dns` e `POST /dhcp`, com `named` e `kea-dhcp4-server` acrescentados à lista de serviços permitidos. Após a alteração:

```bash
sudo python3 -m py_compile /opt/console-agent/agent.py && echo SINTAXE_OK
sudo systemctl restart console-agent && systemctl is-active console-agent
TOKEN=$(sudo cat /opt/console-agent/token.key)
for r in dns dhcp; do curl -s -H "X-Agent-Token: $TOKEN" -d '{"op":"status"}' http://127.0.0.1:9001/$r; echo; done
unset TOKEN
```

### 9.2 Console

`console/views_redes.py` e as telas `dns.html`, `dhcp.html` e `_redes_base.html` foram acrescentadas, com as rotas `/dns/`, `/dhcp/`, `/api/dns/` e `/api/dhcp/`. Regras: LEITOR consulta; OPERADOR e ADMIN criam/alteram/removem; restaurar versão é só ADMIN; cada envio leva um `tarefa_id` (idempotência) e duas escritas simultâneas no mesmo módulo recebem 409. Depois, reiniciar o console (`runserver` na época; `systemctl restart console-n2` desde a Sprint 2.5).

### 9.3 Migração do Ubuntu para DHCP e DNS interno (Ubuntu, `aleks`, com o console da VM aberto)

```bash
mkdir -p ~/backup-sprint2                                     # 1. registrar o estado anterior
ip -br addr > ~/backup-sprint2/ip-antes.txt
cp /etc/hosts ~/backup-sprint2/hosts.antes; cp /etc/resolv.conf ~/backup-sprint2/resolv.conf.antes
cp -r /etc/netplan ~/backup-sprint2/netplan-antes
sudo sed -i '/site\.empresa\.test/d' /etc/hosts               # 2. tirar a entrada de teste
sudo ln -sf /run/systemd/resolve/stub-resolv.conf /etc/resolv.conf   # 3. usar o systemd-resolved
sudo nano /etc/netplan/<arquivo>.yaml                          # 4. enp0s3: dhcp4: true
sudo netplan apply
ip -br addr show enp0s3                                        # 5. 192.168.100.20/24
resolvectl status enp0s3                                       #    DNS 192.168.100.10
networkctl status enp0s3                                       #    "DHCPv4 via 192.168.100.10"
```


<figure><img src="../../evidencias/sprint2/ubuntu-migracao-dhcp.png"><figcaption>Figura 10 · Ubuntu migrado para DHCP: 192.168.100.20 recebido do Kea e DNS 192.168.100.10.</figcaption></figure>

<figure><img src="../../evidencias/sprint2/T-DHCP-02-renovacao.png"><figcaption>Figura 11 · T-DHCP-02: renovação da concessão com a reserva do Ubuntu.</figcaption></figure>


**Reversão:** copiar de volta `~/backup-sprint2/netplan-antes/*.yaml` e rodar `sudo netplan apply`; no Debian, `sudo systemctl stop kea-dhcp4-server` para o DHCP sem perder a configuração.

## 10. Etapa 7 · HTTPS e endurecimento do console (Sprint 2.5)

**Objetivo:** tirar o painel do `runserver` em HTTP e servi-lo por HTTPS, com sessão e login protegidos.

O que o instalador `infra/instaladores/instalar_seguranca.sh` faz:

- cria a unidade `console-n2.service` (gunicorn em `127.0.0.1:8001`, 3 workers, usuário `aleks`, segredos em `/etc/console-n2/console-n2.env`, fora do Git);
- configura o Apache com `mod_ssl` e `mod_proxy` em 443 (certificado próprio, CN `console.empresa.test`); `http://console.empresa.test` redireciona para HTTPS e a porta 80 por IP continua servindo o site da N1;
- confere o registro DNS `console.empresa.test` no BIND (cria pelo agente se faltar);
- ativa cookies `Secure`/`HttpOnly`/`SameSite`, expiração de sessão (8 h absoluta, 30 min por inatividade) e limite de login (5 falhas em 15 min por IP+usuário ou 20 por IP → bloqueio de 15 min);
- acrescenta filtros, paginação e exportação CSV na auditoria;
- faz backup em `/root/backup-seguranca-*` e gera um `reverter.sh`.

Passo a passo (Debian, `root`):

```bash
sudo bash infra/instaladores/instalar_seguranca.sh          # confere o RESUMO no fim
systemctl is-active console-n2 apache2
sudo ss -lntp | grep -E ':(443|8001) '
sudo apache2ctl configtest
```

Unidade criada:

```ini
[Unit]
Description=Console N2 (Django + gunicorn)
After=network.target console-agent.service

[Service]
User=aleks
WorkingDirectory=/home/aleks/console-n2
EnvironmentFile=/etc/console-n2/console-n2.env
ExecStart=/home/aleks/console-n2/venv/bin/gunicorn --workers 3 --bind 127.0.0.1:8001 \
          --timeout 120 --forwarded-allow-ips 127.0.0.1 core.wsgi:application
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

**Conferência** (Ubuntu): `https://console.empresa.test/` (ou `https://192.168.100.10/`) abre o login; `curl -sI http://console.empresa.test/` devolve 301 para HTTPS; após várias senhas erradas o login responde 429. Evidência: `evidencias/sprint25/T-SEG-instalar-seguranca.log`.

**Reversão:** `sudo bash /root/backup-seguranca-*/reverter.sh`.

<figure><img src="../../evidencias/sprint2/T-SEG-auditoria-1.png"><figcaption>Figura 12 · Auditoria persistente: logins, acessos e tentativas de escrita do LEITOR marcadas como NEGADO.</figcaption></figure>

## 11. Etapa 8 · Laboratório virtual sob demanda (Sprint 3, incremento 3)

**Objetivo:** o console cria desktops Linux reais no VirtualBox do Windows a partir de uma imagem-base versionada, com cota por usuário, reserva de capacidade, idempotência, reconciliação e acesso por RDP (ADR-005).

```text
Ubuntu ──HTTPS──► Apache ─► gunicorn (Django, views_lab.py: perfil, cota, reserva, tarefa, auditoria)
                                  │ JSON + X-Agent-Token
                                  ▼ http://10.0.2.2:9101 (NAT do Debian)
Windows: agente-vbox (Node, 127.0.0.1:9101) ── VBoxManage clonevm --options link
                                  ▼
            LAB-<usuario>-<n> (Alpine + xrdp, rede interna, IP do Kea) ◄── RDP 3389 ── Ubuntu
```

### 11.1 Imagem-base (Windows/VirtualBox, uma vez)

`BASE-LINUX-v1`: Alpine Linux 3.25 virt + xrdp 0.10.6 + openbox + xterm, usuário `aluno`, root bloqueado, `machine-id` removido, serviço `n2lab-identidade` que aplica hostname e senha lidos do DMI no boot. Receita em `infra/lab-agent/base/provisionar_base.sh`; SHA-256 do disco em `catalogo.json`; snapshot `v1`; grupo `/N2-Laboratorio`. A base fica sempre **desligada**.

### 11.2 Ordem de inicialização

| # | Onde | Ação |
|---|---|---|
| 1 | Windows | Fechar programas pesados (o host tem 5,7 GB). Para caber, a RAM do Debian passou de 2048 para 1536 MB: `VBoxManage modifyvm <vm-debian> --memory 1536` com a VM desligada |
| 2 | Windows (PowerShell, pasta `infra\lab-agent`) | Iniciar o agente: `.\iniciar-agente.ps1` (com `-NaInicializacao` ele passa a subir sozinho no logon). Log em `agente.log` |
| 3 | Windows | Gerar o instalador do Debian: `node montar_instalador.js` (embute os arquivos e o token em `instalar_sprint3.sh`) e copiar com `scp instalar_sprint3.sh aleks@192.168.100.10:~` |
| 4 | Debian | `sudo bash instalar_sprint3.sh`: faz backup em `/root/backup-sprint3-*`, grava o token em `/etc/console-lab/agente.key`, migra o banco, liga o menu `/lab/` e testa o agente |
| 5 | Ubuntu (navegador) | `https://192.168.100.10/lab/` → solicitar P1 → aguardar **Disponível** |
| 6 | Ubuntu (Remmina) ou Debian (Conexões) | RDP no IP mostrado, usuário `aluno` e senha mostrada; no xterm: `hostname ; nproc ; free -m` |

Parâmetros: perfis P1 (1 vCPU/192 MiB) e P2 (2 vCPU/384 MiB); cota de 1 instância por usuário; pool de 512 MiB; o host precisa ter 150 MiB livres para criar ou iniciar. O console só mostra os dados de conexão depois de um handshake RDP real na porta 3389.

**Conferência:** teste automático no Debian `CONSOLE_HTTPS=1 python manage.py shell < tests/teste_lab_e2e.py` → **21/21 OK** em 04/12/2026 (P1 pronto em 34 s, desligou em 6 s, religou em 25 s, excluído em 3 s). Evidências: `evidencias/sprint3/e2e.log` e `T-VDI-02-rdp-lab-admin-1.png`.


<figure><img src="../../evidencias/sprint3/T-VDI-02-rdp-lab-admin-1.png"><figcaption>Figura 13 · Sessão RDP real no desktop LAB-admin-1 criado pelo console (hostname, nproc e free -m).</figcaption></figure>


**Reversão:** `sudo bash /root/backup-sprint3-*/reverter.sh` (as VMs do Windows não são tocadas). Nunca apagar `BASE-LINUX-v1`.

## 12. Etapa 9 · Balanceamento adaptativo com HAProxy (Sprint 4, incremento 4)

**Objetivo:** serviço exclusivo da opção 11, registrado e validado com o professor antes da implementação (ADR-006). O HAProxy distribui as requisições entre três backends e um controlador próprio ajusta os pesos pela latência e pela taxa de erros medidas.

```text
Ubuntu carga.py ──HTTP :8088──► HAProxy fe_app ──► be_app ─┬─ web1 127.0.0.1:8081 ┐
                                   ▲ health check /health   ├─ web2 127.0.0.1:8082 ├ lb-backend@webN
                                   │                        └─ web3 127.0.0.1:8083 ┘
                    set server be_app/webN weight X (/run/haproxy/admin.sock)
                             lb-adaptativo (usuário lbctl) — sonda a cada 2 s → EWMA → peso
Console /lb/ ──► console-agent (balanceador.py, rota /lb) ──► config.json / falhas.json
```

### 12.1 Instalação e inicialização

```bash
# Windows (PowerShell), na pasta do script:
scp instalar_sprint4.sh aleks@192.168.100.10:~
# Debian:
sudo bash ~/instalar_sprint4.sh        # extrai em /root/sprint4-arquivos/, backup em /root/backup-sprint4-*,
                                       # instala HAProxy :8088, lb-backend@web1..3 e lb-adaptativo; mostra RESUMO
```

O instalador deixa ativos: `haproxy`, `lb-backend@web1`, `lb-backend@web2`, `lb-backend@web3` e `lb-adaptativo`. Para iniciar manualmente:

```bash
sudo systemctl enable --now haproxy lb-backend@web1 lb-backend@web2 lb-backend@web3 lb-adaptativo
```

### 12.2 Conferência

```bash
systemctl is-active haproxy lb-adaptativo lb-backend@web1 lb-backend@web2 lb-backend@web3
sudo haproxy -c -f /etc/haproxy/haproxy.cfg
for i in $(seq 9); do curl -s http://127.0.0.1:8088/; done          # alterna web1/web2/web3
echo "show stat" | sudo socat - /run/haproxy/admin.sock | cut -d, -f1,2,18,19 | grep be_app
sudo journalctl -u lb-adaptativo -n 20 --no-pager                    # "web2: peso 100 -> 1 ..."
sudo ss -lntp | grep 8088                                            # 192.168.100.10:8088
```

No console, a tela `/lb/` mostra os três servidores UP, os pesos, o modo (fixo/adaptativo) e permite injetar falhas, parar/iniciar backends, zerar contadores e (só ADMIN) alterar parâmetros e restaurar versões.


<figure><img src="../../evidencias/sprint4/T-EXT-02/b2-web3-down.png"><figcaption>Figura 14 · Tela /lb/ do console: servidores web1–3, pesos, operações do experimento e configuração do controlador.</figcaption></figure>

<figure><img src="../../evidencias/sprint4/T-EXT-02/e1-log-haproxy-web3-down-up.png"><figcaption>Figura 15 · T-EXT-02: log do HAProxy com web3 saindo (DOWN) e voltando (UP) após parar e iniciar pelo console.</figcaption></figure>


### 12.3 Regra do peso (modo adaptativo, ciclo de 2 s)

```text
latência_efetiva = sonda (ou timeout) + taxa_5xx × timeout
EWMA  = 0,5 × efetiva + 0,5 × EWMA_anterior
peso  = 100 × (ref / max(EWMA, 50 ms))²,  limitado a [1, 100]; só reaplica se mudar > 10 %
```

### 12.4 Reversão

```bash
sudo systemctl disable --now lb-adaptativo haproxy lb-backend@web1 lb-backend@web2 lb-backend@web3
BK=$(ls -d /root/backup-sprint4-* | head -1)
sudo cp -a $BK/agent.py /opt/console-agent/agent.py && sudo systemctl restart console-agent
```

## 13. Ordem de inicialização do ambiente completo (dia a dia)

Com tudo já instalado, esta é a sequência para ligar o laboratório do zero e deixá-lo pronto para uso ou demonstração:

| # | Onde | Ação | Conferência |
|---|---|---|---|
| 1 | Windows | Abrir o VirtualBox; iniciar o agente do laboratório: `.\iniciar-agente.ps1` em `infra\lab-agent` (se não estiver na inicialização) | `agente.log` sem erro |
| 2 | Windows | Ligar a VM **Debian** (modo separado) | Tela de login do Debian |
| 3 | Debian | Os serviços sobem sozinhos pelo systemd, nesta ordem de dependência: rede → `named` → `kea-dhcp4-server` → `console-agent` → `console-n2` → `apache2` → `haproxy` → `lb-backend@*` → `lb-adaptativo`; e os da N1 (`vsftpd`, `postfix`, `dovecot`, `ssh`) | comando abaixo |
| 4 | Windows | Ligar a VM **Ubuntu** (só depois do Debian, para receber IP do Kea) | `ip -br addr` → 192.168.100.20 |
| 5 | Ubuntu | Abrir `https://console.empresa.test/` e entrar | Visão geral com serviços ativos |
| 6 | Ubuntu | Se for usar o laboratório, solicitar o desktop em `/lab/` | Estado **Disponível** |

Conferência única no Debian:

```bash
systemctl is-active named kea-dhcp4-server console-agent console-n2 apache2 \
  vsftpd postfix dovecot ssh haproxy lb-adaptativo lb-backend@web1 lb-backend@web2 lb-backend@web3
sudo ss -lntup | grep -E ':(21|22|25|53|67|80|143|443|8001|8088|9001) '
dig @127.0.0.1 console.empresa.test +short          # 192.168.100.10
```

Se algum item não estiver `active`: `sudo systemctl restart <serviço>` e `journalctl -u <serviço> -n 50 --no-pager`.

**Desligar com segurança:** desligar as VMs `LAB-*` pelo console → desligar o Ubuntu → desligar o Debian (`sudo poweroff`) → fechar o agente no Windows.

### 13.1 Dependências entre serviços

| Serviço | Depende de | Se faltar |
|---|---|---|
| Console (Django/gunicorn) | SQLite, `console-agent`, protocolos FTP/SMTP/IMAP | Estados aparecem como "desconhecido", não "parado" |
| `console-agent` | systemd e validadores (`named-checkzone`, `kea-dhcp4`, `sshd`, `postfix`, `doveconf`) | Painel não executa ações; recuperar pelo console da VM |
| BIND | `registros.json` e `/etc/bind/zones/` | Clientes não resolvem nomes `empresa.test` |
| Kea | `/etc/kea/kea-dhcp4.conf`, arquivo de concessões, socket | Clientes e `LAB-*` sem IP |
| Laboratório | Agente no Windows, NAT do Debian, base desligada, Kea | Console mostra "agente do host não respondeu" e não reserva nada |
| HAProxy | Backends e controlador | Health check tira o backend; sem controlador, os pesos ficam congelados |

## 14. Testes e resultados

| ID | O que prova | Resultado | Data |
|---|---|---|---|
| T-BASE | Serviços da N1 pelo painel (FTP, SSH, ciclo de vida, e-mail) | Passou | 04/12 e 06/12/2026 |
| T-DNS-01 | Criar registro pelo console e consultar do Ubuntu | Passou | 04/12/2026 |
| T-DNS-02 | Nome inexistente, entrada inválida e restauração | Passou | 04/12/2026 |
| T-DNS-04 | Mesmo `tarefa_id` repetido (idempotência) | Passou após correção | 06/12/2026 |
| Aceitação 8.1 | Consultas do enunciado | Passou | 04/12/2026 |
| T-DHCP-01 | Obter parâmetros por DHCP e identificar o servidor | Passou | 04/12/2026 |
| T-DHCP-02 | Reserva, renovação e conflito | Passou | 04/12/2026 |
| T-SEG / T-AUD | Leitor tenta escrita; trilha após logout/login | Passou | 04/12/2026 |
| T-VDI-01..04 | Laboratório virtual (21/21 + sessão RDP real) | Passou | 04/12/2026 |
| T-EXT-01/02 | Experimento de carga e falha controlada | Passou | 04/12 e 06/12/2026 |
| T-DEP | Implantação a partir de clone limpo | Passou (aplicação) | 07/12/2026 |

### 14.1 Experimento da Sprint 4 (fixo × adaptativo)

Cliente Ubuntu com `carga.py` (10 clientes, 60 s por rodada, conexão nova por requisição, timeout 5 s), contadores zerados antes de cada rodada:

```bash
python3 carga.py --rotulo C-adapt-web2-400ms -c 10 -d 60
```

| Rodada | Req. | Vazão (req/s) | Erros % | Média (ms) | p95 (ms) | web1 % | web2 % | web3 % |
|---|---|---|---|---|---|---|---|---|
| A fixo, normal | 9319 | 155,3 | 0,43 | 69,5 | 84,7 | 33,2 | 33,2 | 33,2 |
| B fixo, web2 +400 ms | 4508 | 75,1 | 0,00 | 133,4 | 415,0 | 33,3 | 33,3 | 33,3 |
| C adaptativo, web2 +400 ms | 8978 | 149,6 | 0,00 | 66,7 | 120,4 | 47,2 | 2,2 | 50,6 |
| D fixo, web2 30 % erros | 11574 | 192,9 | 8,83 | 51,7 | 90,0 | 35,0 | 30,1 | 35,0 |
| E adaptativo, web2 30 % erros | 8424 | 140,4 | 0,87 | 71,0 | 135,2 | 47,1 | 2,7 | 50,2 |

**Leitura:** com backend lento, o modo adaptativo derrubou o p95 de 415 ms para 120 ms e dobrou a vazão (75 → 150 req/s). Com 30 % de erros em web2, a taxa de erros no cliente caiu de 8,83 % para 0,87 % (cerca de 10×). Os 40 timeouts da rodada A coincidem com a RAM do hospedeiro no limite, sem falha injetada.


<figure><img src="../../evidencias/sprint4/resultados-tabela.png"><figcaption>Figura 16 · Ubuntu: tabela das rodadas A–E gerada a partir de resultados.csv.</figcaption></figure>

<figure><img src="../../evidencias/sprint4/rodada-E.png"><figcaption>Figura 17 · Rodada E (adaptativo com 30 % de erros em web2): saída do carga.py.</figcaption></figure>


Evidências completas em `evidencias/` (sprint2, sprint25, sprint3, sprint4, email) e plano detalhado em `docs/07-testes.md`.

## 15. Backup, atualização, reversão e diagnóstico

**Versão implantada:** `git -C ~/console-n2 describe --tags --always` e `git rev-parse HEAD`.

**Backup antes de atualizar (Debian):**

```bash
TS=$(date +%Y%m%d-%H%M%S); mkdir -p ~/backups/$TS
cp ~/console-n2/db.sqlite3 ~/console-n2/.env ~/backups/$TS/
sudo tar czf ~/backups/$TS/sistema.tgz /opt/console-agent /var/lib/console-agent /etc/bind /etc/kea \
     /etc/systemd/system/console-agent.service
```

**Atualizar:**

```bash
cd ~/console-n2 && git fetch --tags && git checkout <nova-tag>
source venv/bin/activate && pip install -r requirements.txt && python manage.py migrate
sudo install -m 0755 infra/console-agent/*.py /opt/console-agent/ && sudo systemctl restart console-agent
sudo systemctl restart console-n2
```

**Voltar à versão anterior:** `git checkout <tag-anterior>`, restaurar `db.sqlite3` do backup, reinstalar os arquivos do agente e reiniciar `console-agent` e `console-n2`. Cada sprint também deixou seu próprio `reverter.sh` ou backup em `/root/backup-*`.

**Diagnóstico rápido:**

| Sintoma | Causa provável | Ação |
|---|---|---|
| Painel mostra "desconhecido" em tudo | Agente parado ou token divergente | `systemctl status console-agent`; conferir permissão de `token.key` |
| 502 nas operações | Agente não escuta em 9001 | `ss -lntp \| grep 9001`; reiniciar o agente |
| Painel não abre | `console-n2` ou `apache2` parado | `systemctl restart console-n2 apache2` pelo console da VM |
| DNS "Validação do BIND recusou" | Registro geraria zona inválida | A versão anterior já está ativa; corrigir a entrada |
| Ubuntu resolve valor antigo | Cache do cliente | `resolvectl flush-caches` |
| Cliente sem IP | Kea parado, interface errada ou outro DHCP | `ss -lunp \| grep :67`, `tcpdump -ni enp0s8 port 67 or port 68` |
| Lab: "agente do host não respondeu" | Agente do Windows parado | `.\iniciar-agente.ps1` no Windows |
| `/lb/` DESATUALIZADA | Controlador parado | `sudo systemctl restart lb-adaptativo` |
| 409 em escrita | Outra operação no mesmo módulo | Aguardar e conferir a tarefa |

**Recuperar acesso:** SSH parado → painel → SSH → Iniciar; agente parado → console da VM → `sudo systemctl start console-agent`; senha do admin → `python manage.py changepassword admin`.

## 16. Referências no repositório

| Documento | Conteúdo |
|---|---|
| `README.md` | Visão geral, execução rápida, limitações |
| `docs/01-visao-e-requisitos.md` | Requisitos funcionais e não funcionais, casos de uso |
| `docs/02-rastreabilidade.md` | Requisito → componente → teste → evidência |
| `docs/03-infraestrutura-e-topologia.md` | VMs, endereçamento, portas, migração DHCP |
| `docs/04-arquitetura-e-dados.md` | Componentes, fronteiras de confiança, modelo de dados |
| `docs/05-api.md` | Contrato da API do console e do agente |
| `docs/06-implementacao-e-configuracao.md` | Código, arquivos de configuração, usuários técnicos |
| `docs/07-testes.md` | Plano e resultados dos testes |
| `docs/08-implantacao-e-operacao.md` | Implantação a partir de clone limpo e manual operacional |
| `docs/guias/GUIA_SPRINT3.md`, `GUIA_SPRINT4.md` | Passo a passo das Sprints 3 e 4 |
| `docs/adr/ADR-001` a `ADR-006` | Agente local, BIND como fonte da verdade, Kea, Django + SQLite, provisionamento de VMs, balanceamento |
| `infra/` | Configurações de BIND e Kea, código do agente, unidades systemd, instaladores, agente do laboratório |
| `evidencias/` | Capturas e logs dos testes de cada sprint |
