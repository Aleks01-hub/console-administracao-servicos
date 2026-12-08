#!/bin/sh
# base/provisionar_base.sh - Sprint 3: prepara a imagem BASE-LINUX-v1 (Alpine mínimo + xrdp).
# Roda DENTRO da VM base, como root, depois do setup-alpine e do primeiro boot pelo disco.
# Resultado: área de trabalho leve (Xorg via xorgxrdp + openbox + xterm) acessível por RDP (3389),
# usuário "aluno", e o serviço n2lab-identidade, que no boot lê do BIOS (DMI) o hostname e a senha
# que o agente do host gravou no clone. Sem SSH, sem servidor de e-mail: só o necessário.
set -eu

echo ">> repositórios main + community"
VER=$(cut -d. -f1,2 /etc/alpine-release)
cat > /etc/apk/repositories <<EOF
https://dl-cdn.alpinelinux.org/alpine/v$VER/main
https://dl-cdn.alpinelinux.org/alpine/v$VER/community
EOF
apk update

echo ">> pacotes (xrdp, xorgxrdp, openbox, xterm, fontes)"
apk add --no-cache xrdp xorgxrdp xorg-server xf86-input-libinput openbox xterm \
  font-dejavu dbus util-linux shadow procps

echo ">> usuário aluno (senha trocada no boot de cada clone)"
id aluno >/dev/null 2>&1 || adduser -D -s /bin/sh aluno
echo "aluno:trocar-no-boot" | chpasswd

echo ">> sessão gráfica: openbox + xterm"
cat > /etc/xrdp/startwm.sh <<'EOF'
#!/bin/sh
# Sessão do laboratório N2: leve de propósito (perfis de 256-384 MB).
[ -r /etc/profile ] && . /etc/profile
xterm -geometry 100x30+20+20 -title "$(hostname) - laboratorio N2" &
exec openbox-session
EOF
chmod 755 /etc/xrdp/startwm.sh
mkdir -p /home/aluno/.config/openbox
cat > /home/aluno/.config/openbox/menu.xml <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<openbox_menu xmlns="http://openbox.org/3.4/menu">
  <menu id="root-menu" label="Laboratório N2">
    <item label="Terminal"><action name="Execute"><command>xterm</command></action></item>
    <separator/>
    <item label="Sair"><action name="Exit"><prompt>no</prompt></action></item>
  </menu>
</openbox_menu>
EOF
chown -R aluno:aluno /home/aluno/.config
cat > /home/aluno/LEIA-ME.txt <<'EOF'
Desktop virtual do Laboratório N2 (BASE-LINUX-v1).
Clique com o botão direito na área de trabalho para abrir o menu.
Confira o perfil:  hostname ; nproc ; free -m
EOF
chown aluno:aluno /home/aluno/LEIA-ME.txt

echo ">> serviço n2lab-identidade (hostname e senha vindos do DMI do clone)"
mkdir -p /usr/local/sbin
cat > /usr/local/sbin/n2lab-identidade <<'EOF'
#!/bin/sh
# Lê o que o agente do host gravou no BIOS do clone:
#   DmiSystemSerial = hostname (lab-<usuario>-<n>)   DmiBoardSerial = senha do usuário aluno
# Os dois arquivos só são legíveis pelo root. Na própria base (sem DMI) nada muda.
[ -s /etc/machine-id ] || dbus-uuidgen > /etc/machine-id
H=$(cat /sys/class/dmi/id/product_serial 2>/dev/null || true)
S=$(cat /sys/class/dmi/id/board_serial 2>/dev/null || true)
if echo "$H" | grep -Eq '^lab-[a-z0-9]{1,12}-[0-9]{1,3}$'; then
  echo "$H" > /etc/hostname
  hostname "$H"
  sed -i "/n2lab$/d" /etc/hosts
  echo "127.0.1.1 $H n2lab" >> /etc/hosts
fi
if echo "$S" | grep -Eq '^[A-Za-z0-9]{8,24}$'; then
  echo "aluno:$S" | chpasswd
fi
EOF
chmod 700 /usr/local/sbin/n2lab-identidade
cat > /etc/init.d/n2lab-identidade <<'EOF'
#!/sbin/openrc-run
description="Laboratório N2: aplica hostname e senha gravados pelo agente (DMI)"
depend() { before net hostname; need localmount; }
start() { ebegin "Aplicando identidade do clone"; /usr/local/sbin/n2lab-identidade; eend 0; }
EOF
chmod 755 /etc/init.d/n2lab-identidade
rc-update add n2lab-identidade boot
# o rc "hostname" do Alpine relê /etc/hostname; garantimos que roda depois do nosso
rc-update add hostname boot 2>/dev/null || true

echo ">> DHCP envia o hostname (o console vê o nome na concessão do Kea)"
cat > /etc/network/interfaces <<'EOF'
auto lo
iface lo inet loopback

auto eth0
iface eth0 inet dhcp
EOF
mkdir -p /etc/udhcpc
echo 'SEND_HOSTNAME=yes' > /etc/udhcpc/udhcpc.conf 2>/dev/null || true

echo ">> serviços no boot"
rc-update add dbus default
rc-update add xrdp default
rc-update add xrdp-sesman default
rc-update del sshd default 2>/dev/null || true
rc-update del chronyd default 2>/dev/null || true

echo ">> limpeza para clonar"
rm -f /etc/ssh/ssh_host_* /var/cache/apk/* 2>/dev/null || true
rm -f /etc/machine-id
rm -f /var/lib/dbus/machine-id
echo "localhost" > /etc/hostname
history -c 2>/dev/null || true

echo ">> root sem login (clones não têm senha de root)"
passwd -l root

echo ">> pronto. Versões:"
cat /etc/alpine-release; xrdp -v 2>&1 | head -1
echo "PROVISIONAMENTO_OK"
