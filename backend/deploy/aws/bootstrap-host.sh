#!/bin/bash
# Run only on the dedicated KINU test EC2 via SSM, as root. No secrets in command text.
set -euo pipefail
umask 077
: "${KINUTEST_BUCKET:?}" "${KINUTEST_RELEASE_SHA256:?}"
dnf install -y docker nginx
systemctl enable --now docker
mkdir -p /usr/local/lib/docker/cli-plugins /opt/kinu/releases/KT-20261023-002-core-accepted /var/www/acme /etc/letsencrypt /var/lib/letsencrypt
chmod 755 /var/www /var/www/acme
if ! docker compose version >/dev/null 2>&1; then
  curl --fail --location --proto '=https' https://github.com/docker/compose/releases/download/v5.6.0/docker-compose-linux-aarch64 -o /usr/local/lib/docker/cli-plugins/docker-compose
  curl --fail --location --proto '=https' https://github.com/docker/compose/releases/download/v5.6.0/docker-compose-linux-aarch64.sha256 -o /tmp/kinu-compose.sha256
  cd /usr/local/lib/docker/cli-plugins
  awk '{print $1 "  docker-compose"}' /tmp/kinu-compose.sha256 | sha256sum --check
  chmod 755 docker-compose
fi
aws s3 cp "s3://${KINUTEST_BUCKET}/releases/KT-20261023-002-core-accepted/kinu-release.tar.gz" /opt/kinu/releases/kinu-release.tar.gz --region ap-east-2 --only-show-errors
printf '%s  %s\n' "$KINUTEST_RELEASE_SHA256" /opt/kinu/releases/kinu-release.tar.gz | sha256sum --check
python3 - <<'PY'
from pathlib import PurePosixPath
import tarfile
p='/opt/kinu/releases/kinu-release.tar.gz'
with tarfile.open(p) as t:
    for m in t.getmembers():
        if PurePosixPath(m.name).is_absolute() or '..' in PurePosixPath(m.name).parts or m.issym() or m.islnk():
            raise RuntimeError('Unsafe release entry')
    t.extractall('/opt/kinu/releases/KT-20261023-002-core-accepted')
PY
cd /opt/kinu/releases/KT-20261023-002-core-accepted
docker load --input api-image.tar
mkdir -p /opt/kinu/runtime/retention /opt/kinu/runtime/media
ln -sfn /opt/kinu/runtime runtime
ln -sfn /opt/kinu/releases/KT-20261023-002-core-accepted /opt/kinu/current
printf '%s\n' 'RELEASE_VERSION=KT-20261023-core-accepted' > .env
cat > /etc/nginx/nginx.conf <<'NGINX'
user nginx;
worker_processes auto;
error_log /var/log/nginx/error.log warn;
pid /run/nginx.pid;
events { worker_connections 1024; }
http {
    include /etc/nginx/mime.types;
    default_type application/octet-stream;
    access_log /var/log/nginx/access.log;
    sendfile on;
    include /etc/nginx/conf.d/*.conf;
}
NGINX
cat > /etc/nginx/conf.d/kinu.conf <<'NGINX'
server {
    listen 80 default_server;
    server_name _;
    location /.well-known/acme-challenge/ { root /var/www/acme; }
    location / { default_type text/plain; return 503 'KINU TABI test deployment is being configured.\n'; }
}
NGINX
nginx -t
systemctl enable --now nginx
docker compose version
printf '%s\n' 'KINU host bootstrap complete; public app remains unavailable until TLS and private configuration pass.'
