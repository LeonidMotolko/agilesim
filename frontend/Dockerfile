# syntax=docker/dockerfile:1

# ---- build: compile the static bundle ----
FROM node:22-alpine AS build
WORKDIR /app
# The pnpm version is pinned by "packageManager" in package.json.
RUN corepack enable

# Exactly the versions of the committed lockfile, as in CI.
COPY package.json pnpm-lock.yaml ./
RUN --mount=type=cache,target=/root/.local/share/pnpm/store \
    pnpm install --frozen-lockfile

COPY . .
RUN pnpm build

# ---- runtime: nginx serves the bundle and proxies /api to the backend ----
FROM nginx:stable-alpine AS runtime
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
