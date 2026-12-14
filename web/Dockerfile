FROM node:22-alpine AS builder
WORKDIR /app/web
ARG VITE_API_BASE_URL=""
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}

COPY web/package.json web/package-lock.json* ./
RUN npm ci || npm install
COPY web/ ./
RUN npm run build

FROM node:22-alpine
WORKDIR /app/web
RUN npm install -g serve@14
COPY --from=builder /app/web/dist ./dist
EXPOSE 3000
CMD ["serve", "-s", "dist", "-l", "3000"]
