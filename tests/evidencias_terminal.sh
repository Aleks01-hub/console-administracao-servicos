#!/bin/bash
# Evidências de terminal no Debian (sem sudo). Saída em ~/saida/terminal.log
h() { echo; echo "===== $* ====="; }
{
date -u "+%F %T UTC"; hostname
h "HTTPS do console e redirecionamento"
curl -skI https://console.empresa.test/ --resolve console.empresa.test:443:192.168.100.10 | head -8
curl -sI http://192.168.100.10/ | head -4
h "Cookies seguros (CSRF na tela de login)"
curl -sk https://console.empresa.test/login/ --resolve console.empresa.test:443:192.168.100.10 -D - -o /dev/null | grep -i "set-cookie\|strict-transport"
h "API sem sessão (pelo Apache) -> 401"
curl -sk -w "  HTTP %{http_code}\n" https://console.empresa.test/api/metricas/ --resolve console.empresa.test:443:192.168.100.10
h "console-agent (127.0.0.1:9001) com token errado -> 401"
curl -s -w "  HTTP %{http_code}\n" -H "X-Agent-Token: token-errado" -H "Content-Type: application/json" -d '{"servico":"vsftpd","acao":"status"}' http://127.0.0.1:9001/service
h "agente do laboratório (Windows, 10.0.2.2:9101) com token errado -> 401"
curl -s -m 10 -w "  HTTP %{http_code}\n" -X POST -H "X-Agent-Token: token-errado" -H "Content-Type: application/json" -d '{}' http://10.0.2.2:9101/inventario
h "DNS: escuta só em 127.0.0.1 e 192.168.100.10 (não na NAT 10.0.2.15)"
ss -lnu | grep ':53 '
dig +time=2 +tries=1 @192.168.100.10 site.empresa.test +short
echo "consulta pelo IP da NAT (10.0.2.15):"; dig +time=2 +tries=1 @10.0.2.15 site.empresa.test | grep -E "status|timed out|refused|no servers" 
echo "recursão para nome externo pelo IP do laboratório:"; dig +time=3 +tries=1 @192.168.100.10 www.debian.org | grep -E "status|flags"
h "Versões"
~/console-n2/venv/bin/python -m django --version | sed 's/^/Django /'
~/console-n2/venv/bin/gunicorn --version 2>&1
python3 --version
/usr/sbin/named -v 2>&1
/usr/sbin/kea-dhcp4 -v 2>&1
/usr/sbin/apache2 -v 2>&1 | head -1
/usr/sbin/vsftpd -v 0>&- 2>&1 | head -1
/usr/sbin/postconf -h mail_version 2>&1 | sed 's/^/Postfix /'
dovecot --version 2>&1 | sed 's/^/Dovecot /'
ssh -V 2>&1
/usr/sbin/haproxy -v 2>&1 | head -1
cat /etc/debian_version | sed 's/^/Debian /'
h "Estado dos serviços"
for s in apache2 console-n2 console-agent named kea-dhcp4-server vsftpd postfix dovecot ssh haproxy; do printf "%-18s %s\n" $s "$(systemctl is-active $s)"; done
} > ~/saida/terminal.log 2>&1
echo FIM-TERMINAL >> ~/saida/terminal.log
