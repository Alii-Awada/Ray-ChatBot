# Builds the widget and the demo website (the "customer site"), then serves both with nginx.
FROM node:22-alpine AS widget
WORKDIR /widget
COPY apps/widget/package.json apps/widget/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY apps/widget/ ./
RUN npm test && npm run build

# React + Vite, prerendered to one static HTML file per page (the chatbot's crawler reads them).
FROM node:22-alpine AS site
WORKDIR /site
COPY apps/demo-site/package.json apps/demo-site/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY apps/demo-site/ ./
RUN npm test && npm run build

FROM nginx:1.27-alpine
COPY apps/demo-site/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=site /site/dist/ /usr/share/nginx/html/
COPY --from=widget /widget/dist/ /usr/share/nginx/widget/
EXPOSE 8080
