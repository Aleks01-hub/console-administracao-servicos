# ADR-005 · Provisionamento de VMs por agente no host físico (VirtualBox)

- **Situação:** Aceita em 2026-12-04 (Sprint 3 concluída)
- **Requisitos:** RF-VDI-01 a RF-VDI-08

## Contexto
O incremento 3 pede desktops virtuais criados pelo console a partir de uma base versionada, com perfis, cotas, reserva de capacidade, idempotência, recuperação e acesso remoto pelo Ubuntu. As VMs devem rodar diretamente no VirtualBox do host físico (Windows), não dentro do Debian. A separação console / provisionador / executor é obrigatória.

## Alternativas
1. **Backend chama `VBoxManage` por SSH no host Windows.** Exige OpenSSH no Windows e mistura shell remoto com a regra de negócio.
2. **VirtualBox Web Service (`vboxwebsrv`, SOAP).** API oficial, mas SOAP é verboso e pouco documentado nas versões recentes.
3. **Agente HTTP próprio no host, chamando `VBoxManage` com argumentos separados.** Mesmo padrão do ADR-001.
4. **Trocar de hipervisor (Proxmox/libvirt).** Fora do ambiente disponível.

## Decisão
Opção 3. Agente **Node.js** no host (o Windows não tem Python), executado pela conta `alexs` (dona das VMs), escutando **apenas em `127.0.0.1:9101`**, com token `X-Agent-Token`. O Debian chega a ele pela NAT do VirtualBox (`10.0.2.2:9101`), sem placa host-only: o agente não fica exposto na rede física nem na rede interna `lab`. `VBoxManage` é chamado com `execFile` e argumentos separados, nunca por shell. A base é **Alpine Linux 3.25 + xrdp + openbox** (cabe em 192 MiB); hostname e senha de cada clone vão pelo **DMI** (`DmiSystemSerial`/`DmiBoardSerial`) e o serviço `n2lab-identidade` aplica no boot, sem Guest Additions. Clones são **vinculados** ao snapshot `v1`. Operações: `inventario`, `clonar`, `configurar`, `iniciar`, `estado`, `desligar`, `excluir`, todas validando UUID, nome (`LAB-<usuario>-<n>`), perfil e prefixo do projeto. Admissão e reserva de capacidade ficam no Django, em transação, antes de enfileirar. Instâncias na rede interna recebem IP do Kea. Acesso por RDP (xrdp na base).

## Justificativa
- Mantém a execução no host, onde estão os recursos reais, sem shell livre.
- Reaproveita contrato, timeouts e semântica de tarefas (incluindo DESCONHECIDO e reconciliação).
- O loopback do Windows + NAT separa o canal administrativo do segmento de serviços sem criar uma rede nova.

## Consequências
- (+) Exclusão confere proprietário, UUID e prefixo; nunca toca a base nem Debian/Ubuntu.
- (+) Reconciliação: ao reiniciar backend ou agente, compara `Instancia` com `VBoxManage list vms` e trata parciais.
- (−) Um único host: comprova provisionamento e acesso, não alta disponibilidade.
- (−) Desktop persistente: o disco diferencial fica até a exclusão; dados do usuário não são apagados no logout nem ao desligar.
- Perfis: P1 = 1 vCPU/192 MiB, P2 = 2 vCPU/384 MiB. Pool de 512 MiB para instâncias ligadas, cota de 1 instância por usuário e mínimo de 150 MiB livres medidos no host (o Windows comprime memória, então "livre − perfil" recusava pedidos que cabiam).
- (−) O agente precisa estar rodando na sessão do usuário `alexs`; sem ele o console mostra "agente do host não respondeu" e não reserva nada.
