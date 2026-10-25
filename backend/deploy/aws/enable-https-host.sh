set -euo pipefail
namei -l /var/www/acme/.well-known/acme-challenge/kinu-probe
chmod 755 /var/www
if command -v restorecon >/dev/null 2>&1; then restorecon -RF /var/www/acme; fi
mkdir -p /var/www/acme/.well-known/acme-challenge
find /var/www/acme -type d -exec chmod 755 {} +
printf 'kinu-public-acme-check' > /var/www/acme/.well-known/acme-challenge/kinu-probe
chmod 644 /var/www/acme/.well-known/acme-challenge/kinu-probe
curl --fail --silent --show-error http://127.0.0.1/.well-known/acme-challenge/kinu-probe
docker run --rm -v /etc/letsencrypt:/etc/letsencrypt -v /var/lib/letsencrypt:/var/lib/letsencrypt -v /var/www/acme:/var/www/acme certbot/certbot:v5.4.0 certonly --non-interactive --agree-tos --email jessica.ky.lin@gmail.com --preferred-profile shortlived --webroot --webroot-path /var/www/acme --ip-address 43.213.13.28 --cert-name 43.213.13.28
chmod 755 /opt/kinu /opt/kinu/releases /opt/kinu/releases/KT-20261023-002-core-accepted
find /opt/kinu/current/web -type d -exec chmod 755 {} +
find /opt/kinu/current/web -type f -exec chmod 644 {} +
sed 's/__PUBLIC_HOST__/43.213.13.28/g' /opt/kinu/ops/nginx.conf.template > /etc/nginx/conf.d/kinu.conf
nginx -t
cd /opt/kinu/current
docker compose up -d api hold-expiry payment-reconcile lifecycle-worker
systemctl reload nginx
curl --fail --silent --show-error --resolve 43.213.13.28:443:127.0.0.1 https://43.213.13.28/api/health
cat > /opt/kinu/ops/renew-https.sh <<'SCRIPT'
#!/bin/bash
set -euo pipefail
docker run --rm -v /etc/letsencrypt:/etc/letsencrypt -v /var/lib/letsencrypt:/var/lib/letsencrypt -v /var/www/acme:/var/www/acme certbot/certbot:v5.4.0 renew --non-interactive
nginx -t
systemctl reload nginx
SCRIPT
chmod 700 /opt/kinu/ops/renew-https.sh
cat > /etc/systemd/system/kinu-test-https-renew.service <<'UNIT'
[Unit]
Description=Renew KINU test public IP HTTPS certificate
After=docker.service network-online.target
Requires=docker.service
[Service]
Type=oneshot
ExecStart=/opt/kinu/ops/renew-https.sh
TimeoutStartSec=300
UNIT
cat > /etc/systemd/system/kinu-test-https-renew.timer <<'UNIT'
[Unit]
Description=Check KINU short-lived HTTPS certificate every six hours
[Timer]
OnCalendar=*-*-* 00,06,12,18:15:00 UTC
RandomizedDelaySec=300
Persistent=true
[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now kinu-test-https-renew.timer
systemctl list-timers kinu-test-https-renew.timer --no-pager
