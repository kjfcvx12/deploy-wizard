# 홈페이지 화면 캡처용 이미지 - 브라우저가 든 공식 이미지에 playwright 라이브러리만 얹는다
# 서버에서 한 번 만든다: docker build -t dw-screenshot:1 deploy/screenshot
FROM mcr.microsoft.com/playwright:v1.49.1-jammy
RUN npm install -g playwright@1.49.1 --no-audit --no-fund
ENV NODE_PATH=/usr/lib/node_modules
USER pwuser
