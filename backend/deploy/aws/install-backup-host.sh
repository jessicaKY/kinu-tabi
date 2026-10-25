set -euo pipefail
export KINUTEST_APP_SECRET='arn:aws:secretsmanager:ap-east-2:478815938270:secret:AppSecret-kMHWD3UwdE6x-Xb7oQi'
export KINUTEST_BUCKET=kinu-tabi-test-artifacts-gbimmvhmq9yy
python3 /opt/kinu/ops/backup-host.py
cat > /etc/systemd/system/kinu-test-backup.service <<'UNIT'
[Unit]
Description=KINU test encrypted private S3 database backup
After=docker.service network-online.target
Requires=docker.service
[Service]
Type=oneshot
Environment=KINUTEST_APP_SECRET=arn:aws:secretsmanager:ap-east-2:478815938270:secret:AppSecret-kMHWD3UwdE6x-Xb7oQi
Environment=KINUTEST_BUCKET=kinu-tabi-test-artifacts-gbimmvhmq9yy
ExecStart=/usr/bin/python3 /opt/kinu/ops/backup-host.py
TimeoutStartSec=600
Nice=10
UNIT
cat > /etc/systemd/system/kinu-test-backup.timer <<'UNIT'
[Unit]
Description=Daily KINU test backup
[Timer]
OnCalendar=*-*-* 18:30:00 UTC
RandomizedDelaySec=300
Persistent=true
[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now kinu-test-backup.timer
systemctl list-timers kinu-test-backup.timer --no-pager
