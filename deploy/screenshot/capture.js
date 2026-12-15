// 컨테이너 안에서 도는 한 장 찍기 - 사용법: node - <주소> <저장 경로> (스크립트는 표준 입력으로 받는다)
// 주소 하나만 열고 1280x720 한 장을 저장한다. 25초 안에 못 끝내면 스스로 끝낸다
const { chromium } = require('playwright');

const url = process.argv[2];
const outPath = process.argv[3];

const guard = setTimeout(() => process.exit(2), 25000);

(async () => {
  const browser = await chromium.launch({ args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
    await page.goto(url, { waitUntil: 'load', timeout: 20000 });
    await page.waitForTimeout(1000);
    await page.screenshot({ path: outPath, type: 'png' });
  } finally {
    await browser.close();
  }
})().then(() => {
  // 끝났으면 시간 제한 타이머가 프로세스를 붙잡지 않게 바로 끝낸다
  clearTimeout(guard);
  process.exit(0);
}).catch((error) => {
  console.error(String(error && error.message ? error.message : error));
  process.exit(1);
});
