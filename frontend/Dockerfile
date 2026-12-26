# syntax=docker/dockerfile:1
#
# Three stages. `dev` is last, so a plain build (docker-compose.yml, the E2E workflow) still gets
# the Vite dev server with hot-reload via the bind mount. `prod` is the built SPA served by Caddy,
# which also proxies the API; docker-compose.prod.yml selects it with `target: prod`.

FROM node:22-slim AS build

WORKDIR /app

# npm ci installs exactly the lockfile, so every image of a commit has the same dependencies.
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY . .

# Optional: the public origin of an API on another host. Left empty, the SPA calls the origin it was
# served from (Caddy proxies /api and /ws), so one image works on staging and production alike.
ARG VITE_API_BASE_URL=""
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL

RUN npm run build && node scripts/precompress.mjs dist


FROM caddy:2.8-alpine AS prod

COPY --from=build /app/dist /srv
# The Caddyfile is mounted by docker-compose.prod.yml.


FROM node:22-slim AS dev

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY . .

# node:22-slim already ships a "node" user at UID 1000 — reuse it instead of creating one.
RUN chown -R node:node /app
USER node

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD node -e "fetch('http://localhost:5173').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"

EXPOSE 5173

CMD ["npm", "run", "dev", "--", "--host"]
