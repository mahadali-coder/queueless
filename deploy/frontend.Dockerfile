# The frontend of the app (Next.js). Built from the repository's top folder:
#   docker compose -p <service> -f deploy/compose.yaml build
# API_URL is fixed at build time: the /api rewrite is written into the build.
# Every base image is pinned by its digest and listed in factory/tools.yaml.
FROM node:26-slim@sha256:e6bedef217677b276c591795e169840edd9096dbf13f29df8ef8d1856b8820bc AS build
ENV NEXT_TELEMETRY_DISABLED=1
# Node.js 25 and later ship no corepack: npm installs the pnpm of package.json's packageManager.
RUN npm install --global pnpm@10.28.2
WORKDIR /app/frontend
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
ARG API_URL=http://backend:8020
ENV API_URL=$API_URL
RUN pnpm build

FROM node:26-slim@sha256:e6bedef217677b276c591795e169840edd9096dbf13f29df8ef8d1856b8820bc
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app/frontend
COPY --from=build --chown=app:app /app/frontend ./
USER app
EXPOSE 3000
CMD ["node_modules/.bin/next", "start", "--hostname", "0.0.0.0", "--port", "3000"]
