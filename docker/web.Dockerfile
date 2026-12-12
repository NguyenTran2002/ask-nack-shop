# The web UI (ARCHITECTURE.md Section 8): the Vite build, served static by nginx as a non-root user.
# `make deploy-web` builds it with Cloud Build (docker/deploy.py); `make web-local` builds the same
# image with docker and runs it at http://localhost:8088. The context needs a film/ folder (both
# targets stage it): by hand, `mkdir film` in a copy of the build paths, then
#   docker build -f docker/web.Dockerfile --build-arg VITE_API_URL=https://... -t flow-web .
#
# VITE_API_URL (the API's https URL, no trailing slash) is baked in at build time, so the API deploys
# first. Left empty, the page calls /api on its own origin. `?api=scripted` needs no API (F40).
# VITE_FILM=1 when the context's film/ holds the film's build (docker/film.py), which is served at
# /film/; the deploy adds film/ to the context, empty when there is no film.
# Only named paths are copied (never web/node_modules or web/dist from the host). Plain Dockerfile
# syntax, so Cloud Build's docker step and a local build agree. Base images are pinned by exact tag
# and multi-platform digest; to bump one, `docker buildx imagetools inspect <image>:<new tag>`.

FROM node:26.14.0-alpine@sha256:454d0b047f8c94058fee4e5c4c05c6ff84eb61989321c334cbb6f343f295a9eb AS build
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/index.html web/tsconfig.json web/vite.config.ts ./
COPY web/public ./public
COPY web/src ./src
ARG VITE_API_URL=""
ENV VITE_API_URL=$VITE_API_URL
ARG VITE_FILM=""
ENV VITE_FILM=$VITE_FILM
RUN npm run build

# Listens on $PORT (Cloud Run: 8080) and runs as the image's unprivileged nginx user.
FROM nginxinc/nginx-unprivileged:1.30.6-alpine@sha256:f5116ed4606f3eb015dd4a8e28cb9b351476dc0ad4bc6e9f93b19cec130cdf03
COPY docker/nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=build /web/dist /usr/share/nginx/html
COPY film/ /usr/share/nginx/html/film/
# The agent profile Shopify's catalog reads on every partner search (Section 7.4): served from
# here, it is in use only once the API's PARTNER_PROFILE_URL points at it (docs/deploy.md).
COPY reports/partners/agent-profile.draft.json /usr/share/nginx/html/ucp/agent-profile.json
ENV PORT=8080
EXPOSE 8080
