# deploy-wizard 생성 파일 - Node.js 정식 템플릿
FROM node:16-slim

ENV NODE_ENV=production \
    PORT=3000

WORKDIR /app

COPY . .
RUN npm ci --include=dev
RUN npm run build

RUN chown -R node:node /app
USER node

EXPOSE 3000

CMD ["sh", "-c", "npx serve -s dist -l 3000"]
