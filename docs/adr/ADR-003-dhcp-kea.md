# ADR-003 · DHCP com Kea DHCPv4, validação prévia e socket de controle

- **Situação:** Aceita (Sprint 2) · **Data:** 2026-12-03
- **Requisitos:** RF-DHCP-01 a RF-DHCP-07

## Contexto
O incremento 2 pede sub-rede, faixa dinâmica, duração, opção DNS, reservas geridas pelo console com validação de MAC, duplicidade e conflitos, listagem de concessões reais, preservação da configuração válida e restauração, escutando só na rede interna e sem anunciar gateway.

## Alternativas
1. **ISC DHCP (isc-dhcp-server).** Conhecido, mas descontinuado pela ISC desde 2022.
2. **dnsmasq.** Leve, mas mistura DNS e DHCP e conflitaria com o BIND na porta 53.
3. **Kea DHCPv4 com memfile.** Sucessor oficial, configuração JSON (fácil de editar com segurança), validador `kea-dhcp4 -t`, socket de controle para `config-reload`.
4. **Kea com hook de leases/host_cmds.** Mais poder, mas hooks extras e banco para reservas são desnecessários aqui.

## Decisão
Opção 3. Configuração em `/etc/kea/kea-dhcp4.conf`: interface `enp0s8`, sub-rede `192.168.100.0/24`, faixa `.100–.150`, `valid-lifetime` 600 s (curto para demonstrar renovação), DNS `192.168.100.10`, domínio `empresa.test`, sem `routers`, reserva do Ubuntu `08:00:27:2a:65:0c → .20`. O agente valida a reserva, grava um candidato, roda `kea-dhcp4 -t` **como o usuário `_kea`** (o AppArmor do Debian nega ao root a leitura em `/etc/kea`), salva versão, troca atomicamente, envia `config-reload` pelo socket `/run/kea/kea4-ctrl-socket` (fallback: `systemctl restart`) e confere `is-active`. Concessões são lidas do CSV do memfile.

## Justificativa
- Validação semântica antes da sintática: MAC unicast, IP na sub-rede, fora da faixa dinâmica, não é o `.10`, sem reserva duplicada e sem concessão ativa de outro MAC.
- `config-reload` não derruba concessões em curso.
- Ler o CSV evita depender de hooks.

## Consequências
- (+) Configuração inválida nunca substitui a válida; rollback se o Kea não voltar ativo.
- (+) Console distingue reserva, concessão e renovação; remover reserva avisa que a concessão segue até expirar.
- (−) Leitura do CSV é eventual (o Kea grava por evento; o LFC compacta a cada 3600 s).
- (−) Uma única sub-rede suportada pelo adaptador (`subnet4[0]`).
- Migração: antes de ativar, conferido que não há DHCP do VirtualBox no segmento; Ubuntu migrado pelo netplan com backup e reversão documentados em [03](../03-infraestrutura-e-topologia.md#6-migração-do-cliente-para-dhcp-e-reversão).
