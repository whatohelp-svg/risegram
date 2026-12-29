FROM node:24-bookworm-slim AS build
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates python3 imagemagick && npm install -g pnpm@11.16.0
WORKDIR /build
COPY prepare.py sources.json brand_assets.py flygram_launcher_art.png flygram_launcher_foreground.xml ./
RUN python3 prepare.py web-client /build/client
WORKDIR /build/client
RUN pnpm install --ignore-scripts --frozen-lockfile
RUN pnpm exec vitest run src/tests/owpengram*.test.ts --maxWorkers=2
RUN mkdir -p /out/internal/webclient && node scripts/owpengram-web.mjs embed --server-dir /out
# Ship exact modified sources alongside the compiled GPL client.
RUN git ls-files -z | tar -czf /out/internal/webclient/dist/flygram-web-source.tar.gz --null -T - && cp LICENSE /out/internal/webclient/dist/COPYING.txt
FROM caddy:2.10.2-alpine
COPY --from=build /out/internal/webclient/dist/ /srv/
COPY Caddyfile /etc/caddy/Caddyfile
