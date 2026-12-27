FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

FROM node:22-alpine AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
# Empty = same-origin. The panel server (panel-server.js) proxies /api/* to
# the AKASH AUTH API, so the browser never makes a cross-origin request and
# the panel works on any hostname (Render, Railway, VPS) without a rebuild.
ARG NEXT_PUBLIC_API_URL=""
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL
RUN npm run build

FROM node:22-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production
ENV AKASH_AUTH_API_ORIGIN=https://akash-auth-api.onrender.com
# Next.js standalone server lives in ./next ; the proxy owns PORT.
COPY --from=builder /app/.next/standalone ./next
COPY --from=builder /app/.next/static ./next/.next/static
COPY --from=builder /app/public ./next/public
COPY panel-server.js ./panel-server.js
EXPOSE 3000
CMD ["node", "panel-server.js"]
