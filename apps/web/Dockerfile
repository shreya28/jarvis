# JARVIS web image (Next.js standalone output).
FROM node:24-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM node:24-alpine AS build
WORKDIR /app
ARG JARVIS_API_ORIGIN=http://api:8040
ENV JARVIS_API_ORIGIN=$JARVIS_API_ORIGIN NEXT_TELEMETRY_DISABLED=1
COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN npm run build

FROM node:24-alpine AS run
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3040
RUN addgroup -S jarvis && adduser -S jarvis -G jarvis
COPY --from=build --chown=jarvis:jarvis /app/.next/standalone ./
COPY --from=build --chown=jarvis:jarvis /app/.next/static ./.next/static
COPY --from=build --chown=jarvis:jarvis /app/public ./public
USER jarvis
EXPOSE 3040
CMD ["node", "server.js"]
