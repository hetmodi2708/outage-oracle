# Stage 1: build the React app into static files
FROM node:24-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# No VITE_API_URL: the app calls /api on its own domain, and Caddy forwards that to the backend
RUN npm run build

# Stage 2: Caddy serves the static files, proxies /api to FastAPI, and handles HTTPS automatically
FROM caddy:2.10-alpine
COPY --from=build /app/dist /srv
