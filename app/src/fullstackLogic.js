// 웹 features/stacks/ui/fullstackLogic.js 와 같은 의미·같은 문구 (앱은 app/ 밖을 가져오지 않는다 - 한쪽을 고치면 다른 쪽도 고친다, 어긋나면 fullstack.test.js 가 알린다)
// "화면 + API" 선택의 순수 로직 - summary 는 분석 응답의 fullstack, mode 는 ''(안 고름)|'fullstack'|'single' (docs/api-spec.md)

export const FULLSTACK_PICK_TEXT = '화면 + API 에서 둘 중 하나를 골라야 배포할 수 있습니다.'

const MODES = ['fullstack', 'single']

const FRAMEWORK_LABEL = { vite: 'Vite', cra: 'CRA', next: 'Next.js' }

// 바꿀 주소가 있는지
const hasRewrites = (summary) => (summary?.rewrites || []).length > 0

// 분석 직후의 선택 - 바꿀 곳이 있으면 아무것도 고르지 않고, 없으면 함께 배포
export const fullstackInitial = (summary) => (summary?.available && !hasRewrites(summary) ? 'fullstack' : '')

// 배포 버튼을 열어도 되는지 - 고를 것이 있으면 골라야 한다
export const fullstackCanDeploy = (summary, mode) => !summary?.available || MODES.includes(mode)

// 배포 만들기 본문에 더할 값 - 고를 것이 있고 골랐을 때만
export const fullstackOptions = (summary, mode) => (summary?.available && MODES.includes(mode) ? { app_mode: mode } : {})

// 폴더 이름 - 레포 루트는 "루트"
const dirLabel = (dir) => (dir === '.' ? '루트' : `${dir}/`)

// 어떤 폴더를 무엇으로 읽었는지 한 줄
export const fullstackAppsLine = (summary) => (
  `백엔드 ${dirLabel(summary.back_dir)} (${summary.back_language}) · 화면 ${dirLabel(summary.front_dir)} (${FRAMEWORK_LABEL[summary.framework] ?? summary.framework})`
)

// 바꿀 곳 한 줄 - 경로:줄  이전 → /api
export const fullstackRewriteText = (rule) => `${rule.path}:${rule.line}  ${rule.before} → /api`

// 라디오 이름
export function fullstackChoiceLabel(summary, mode) {
  if (mode === 'single') return '백엔드만 배포'
  return hasRewrites(summary) ? '화면까지 함께 배포 (위 주소를 바꿔서 빌드)' : '화면까지 함께 배포'
}
