# SideDoor in one container: build the web app, then run the API, which serves it.
# Works on Render, Railway, Fly.io or any host that runs a Dockerfile.

# ---- 1. build the web app ----------------------------------------------------------------------
FROM node:22-alpine AS web
WORKDIR /web
COPY web/package*.json ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund
COPY web/ ./
# Optional accounts (docs/DEPLOY.md). Both values are public and end up in the built page, so they are
# build arguments. Render passes a service's environment variables as build arguments by itself.
ARG VITE_SUPABASE_URL=""
ARG VITE_SUPABASE_PUBLISHABLE_KEY=""
RUN npm run build

# ---- 2. the API (serves /api and the built web app) ---------------------------------------------
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOST=0.0.0.0 \
    PORT=10000 \
    DATA_DIR=/tmp/sidedoor
WORKDIR /app
COPY backend/ backend/
# Editable install on purpose: the app finds the web build at /app/web/dist, next to /app/backend.
# The [browser] extra is Playwright's client only (no browser download): the browser itself runs
# in TinyFish's cloud. Without it the "Screenshot" button is hidden.
RUN pip install -e "backend[browser]"
COPY --from=web /web/dist web/dist
EXPOSE 10000
# One process, one worker: search results and the one-search-at-a-time lock live in memory.
CMD ["sidedoor-api"]
