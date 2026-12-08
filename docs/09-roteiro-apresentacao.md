# 09 · Roteiro da apresentação (10 minutos)

**Antes de começar (fora do tempo):** VMs Debian e Ubuntu ligadas; `console-agent`, `named`, `kea-dhcp4-server` e console ativos; navegador no Ubuntu com três abas logadas (`admin`, `operador`, `leitor`) ou janela anônima para o leitor; terminal do Ubuntu com os comandos abaixo em histórico; uma instância LAB já criada e disponível como reserva; `resolvectl flush-caches` feito; registro `intranet` removido para poder criar ao vivo.

| Tempo | Bloco | O que mostrar | O que falar |
|---|---|---|---|
| 0:00–0:30 | Abertura | **Disparar a solicitação de uma nova VM no Laboratório** (perfil P1) e deixar rodando | "Começo pelo provisionamento porque ele leva alguns minutos; volto nele adiante." |
| 0:30–1:00 | Problema e arquitetura | Slide/diagrama do README | Serviços manuais e sem rastro; console Django sem root, agente local autenticado, BIND, Kea, agente no host. Aplicação no Campus Acopiara: laboratório com desktops padronizados num servidor central. |
| 1:00–2:00 | DNS | Console DNS → criar `intranet A 192.168.100.30`; mensagem com serial e tarefa. Ubuntu: `dig @192.168.100.10 intranet.empresa.test +noall +answer` e `getent hosts intranet.empresa.test`. Tentar `teste A 8.8.8.8` → recusado. | Valida antes, `named-checkzone`, guarda versão, só diz sucesso com o serial publicado. `dig @` prova o servidor; `getent` prova o resolvedor do cliente. |
| 2:00–3:00 | DHCP | Console DHCP: concessão do Ubuntu (MAC, IP, validade) e reserva. Tentar reservar `.120` → recusado (faixa dinâmica). Ubuntu: `sudo networkctl renew enp0s3; networkctl status enp0s3` → "192.168.100.20 (DHCPv4 via 192.168.100.10)". | Reserva ≠ concessão ≠ renovação. Kea só na rede interna, sem gateway. |
| 3:00–6:00 | Laboratório virtual | Voltar à tarefa: estados (solicitada → em criação → iniciando → disponível). Conectar por RDP do Ubuntu. Dentro: `hostnamectl; nproc; free -h`. Mostrar cota e capacidade. Como `operador`, tentar acessar a VM do admin → negado. Se a nova não ficou pronta, usar a instância reserva e mostrar o estado real da nova. | Reserva de capacidade em transação, idempotência, MAC/hostname próprios, prontidão só após testar a porta RDP. No teste de 2026-12-04 um P1 ficou pronto em 34 s; deixar a instância criada antes da apresentação, porque o host tem pouca RAM livre. |
| 6:00–8:00 | Serviço exclusivo | Console Balanceador: pesos e latência. Injetar lentidão em um backend → peso cai. Gráfico/tabela do experimento com e sem política. | Hipótese, carga, p95 e erros, limites observados. Números do laboratório: lento p95 415 → 120 ms e vazão 75 → 150 req/s; erros 8,83 → 0,87 % (tabela em 07). |
| 8:00–9:00 | Autorização, auditoria e recuperação | Aba do `leitor`: tentar criar registro → 403. Aba do `admin`: Auditoria com o NEGADO e o DNS_CRIAR com a mesma correlação da tarefa. Restaurar versão DNS. Mencionar: SSH é religado pelo agente, não pelo SSH. | Autorização no backend e no agente; trilha não editável pelo painel (mas não inviolável para o administrador do banco). |
| 9:00–10:00 | Repositório e conclusão | GitHub: README, `docs/`, ADRs, `evidencias/`, tag `entrega-final-n2` e hash | Concluído vs. pendente (seção Limitações do README); quantas sessões de VM foram testadas; um host não é alta disponibilidade. |

**Plano B:**
- Agente parado → console da VM: `sudo systemctl start console-agent`.
- Ubuntu resolvendo valor antigo → `resolvectl flush-caches`.
- Provisionamento lento → instância reserva.
- Rede do Ubuntu caiu → reverter netplan com o backup (não deve ser necessário na apresentação).

**Comandos prontos no Ubuntu:**
```bash
dig @192.168.100.10 intranet.empresa.test A +noall +answer
getent hosts intranet.empresa.test
dig @192.168.100.10 inexistente.empresa.test A | grep status
sudo networkctl renew enp0s3 && networkctl status enp0s3 | grep -E 'Address|DNS'
xfreerdp /v:<ip-da-instancia> /u:aluno      # ou Remmina; no Debian, app Conexões (gnome-connections)
```
