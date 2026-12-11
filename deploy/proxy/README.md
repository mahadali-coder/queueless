# The TLS proxy

Caddy, in its own Compose project `<service>-proxy`, joined to the app's network. It serves the site over HTTPS, passes everything to the frontend, refuses the alert route (`/api/ops/alerts*`) from outside, sends `Strict-Transport-Security`, hides the `Server` header, and keeps **no access log** (a log line would carry the query string). Caddy's own error log is kept but its `request` field (the URI and headers) is dropped, so no query string reaches any log. The app's own deploy never starts or stops it.

## What you need

- Docker Compose v2.23.1 or newer (the Caddyfile is written inside `compose.yaml`).
- Rootless Docker cannot bind port 80 or 443 unless the host administrator allows it. Ask them, or set `PROXY_HTTP_PORT` and `PROXY_HTTPS_PORT` to higher ports and forward to them.
- The app already runs, so its network `<service>_default` exists.

## Choose the certificate source (`TLS_ISSUER`)

- `acme` (default): public certificates, made automatically. The site name must be in public DNS and point at this host, and ports 80 and 443 must be open to the internet.
- `internal`: Caddy's own certificate authority, for a private network. Clients must trust Caddy's root certificate. GitHub-hosted runners do not, so with `internal` the watch needs a self-hosted runner (`CI_RUNNER`) or you switch to `acme`.

`TLS_ISSUER` takes only `acme` or `internal`. Compose cannot check this; any other value makes Caddy refuse to start ("module not registered") and the container restarts over and over. To see the error: `docker compose -p <service>-proxy logs proxy`.

## Start it (you, once)

```
mkdir -p ~/.config/<service>
cp deploy/proxy/proxy.env.example ~/.config/<service>/proxy.env
chmod 600 ~/.config/<service>/proxy.env
# edit the file: APP_NAME, SITE_ADDRESS, TLS_ISSUER
docker compose --env-file ~/.config/<service>/proxy.env -p <service>-proxy -f deploy/proxy/compose.yaml up -d
```

`APP_NAME` is the app's Compose project name. The certificates live in the volume `<APP_NAME>-proxy-data`.

## Stop it (the way back)

```
docker compose --env-file ~/.config/<service>/proxy.env -p <service>-proxy -f deploy/proxy/compose.yaml stop
```

Never use `down -v`: it deletes the volume with the certificates, and a public issuer limits how many new ones you can get.

## Good to know

- If the app's network is made again (the app project was taken down and up), start the proxy again with the same `up -d` command so it joins the new network.
- `COOKIE_SECURE=true` (the default) needs this proxy, or another TLS front, in production.
