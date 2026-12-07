import fs from 'fs'
import path from 'path'

// 앱 컴포넌트·화면의 DB 관련 문장이 웹 컴포넌트의 문장과 같은지 - 웹 파일을 글로 읽어 핵심 문장이 양쪽에 모두 있는지 본다
// (databaseLogic.drift.test.js 는 순수 로직만 겨룬다). 웹 파일이 없으면(app 폴더만 따로 쓸 때) 건너뛴다
const ROOT = path.resolve(__dirname, '..', '..', '..')
const WEB = path.join(ROOT, 'features')
const APP = path.resolve(__dirname, '..', '..')
const read = (...parts) => {
  const file = path.join(...parts)
  return fs.existsSync(file) ? fs.readFileSync(file, 'utf8') : ''
}
const hasWeb = fs.existsSync(path.join(WEB, 'deploys', 'ui', 'DatabaseCard.jsx'))

// 문장 -> [웹 파일들, 앱 파일들]
const web = (...names) => names.map((name) => path.join(WEB, ...name.split('/')))
const app = (...names) => names.map((name) => path.join(APP, ...name.split('/')))
const QUESTION_WEB = web('deploys/ui/DatabaseQuestionCard.jsx')
const QUESTION_APP = app('src/components/DatabaseQuestionCard.js')
const DELETE_WEB = web('deploys/ui/DeleteDialog.jsx')
const DELETE_APP = app('src/components/DeleteDbPanel.js')
const DETAIL_WEB = web('deploys/ui/DeployDetailPage.jsx')
const DETAIL_APP = app('app/deploys/[d_id].js')
const CARD_WEB = web('deploys/ui/DatabaseCard.jsx')
const CARD_APP = app('src/components/DatabaseCard.js')

const SENTENCES = [
  ['질문 카드 제목', '이 앱은 PostgreSQL을 쓰는 것 같아요', QUESTION_WEB, QUESTION_APP],
  ['질문 카드 본문', 'DB를 만들면 RDS PostgreSQL(db.t4g.micro)이 함께 생기고, 접속 정보는 앱에 환경변수로 전달됩니다. DB 요금이 따로 나갑니다.', QUESTION_WEB, QUESTION_APP],
  ['질문 카드 삭제 방식 질문', '나중에 삭제할 때 DB는 어떻게 할까요?', QUESTION_WEB, QUESTION_APP],
  ['질문 카드 버튼 안내', '[DB 없이 계속]은 DB 연결 없이 배포합니다(앱이 DB를 못 찾아 실패할 수 있어요). [취소]는 DB를 만들지 않고 배포를 멈춥니다.', QUESTION_WEB, QUESTION_APP],
  ['질문 카드 버튼', 'DB 만들기', QUESTION_WEB, QUESTION_APP],
  ['질문 카드 버튼', 'DB 없이 계속', QUESTION_WEB, QUESTION_APP],
  ['삭제 패널 제목', '이 배포를 삭제할까요?', DELETE_WEB, DELETE_APP],
  ['삭제 패널 본문', 'AWS에 만든 ECS 서비스와 ECR 이미지가 함께 지워져 이 배포의 요금이 모두 멈춥니다. 되돌릴 수 없습니다.', DELETE_WEB, DELETE_APP],
  ['삭제 패널 DB 질문', '데이터베이스는 어떻게 할까요?', DELETE_WEB, DELETE_APP],
  // drop 안내는 배치가 다르다 (웹은 이름을 문장 안에, 앱은 아래 줄에) - 앞 공통 부분만 겨룬다
  ['삭제 패널 drop 안내(공통 앞부분)', 'DB와 데이터가 영구 삭제됩니다. 계속하려면', DELETE_WEB, DELETE_APP],
  ['삭제 패널 drop 안내(공통 뒷부분)', '그대로 입력하세요.', DELETE_WEB, DELETE_APP],
  ['삭제 패널 버튼', '그대로 두기', DELETE_WEB, DELETE_APP],
  ['입력 대기 안내(DB 질문)', 'DB를 만들지 먼저 골라 주세요. 고른 뒤 이어서 배포합니다.', DETAIL_WEB, DETAIL_APP],
  ['입력 대기 안내(환경변수)', '환경변수 입력이 필요합니다. 아래에서 값을 입력하거나 건너뛴 뒤 [이어서 배포]를 누르세요.', DETAIL_WEB, DETAIL_APP],
  ['삭제 결과 제목', '삭제했습니다', DETAIL_WEB, DETAIL_APP],
  ['삭제 결과 버튼', '목록으로', DETAIL_WEB, DETAIL_APP],
  ['DB 카드 제목', '데이터베이스 (', CARD_WEB, CARD_APP],
  ['DB 카드 각주', '삭제 방식은 [삭제]를 누를 때 고릅니다. 비밀번호는 화면에 보이지 않고 앱에 환경변수로만 전달됩니다.', CARD_WEB, CARD_APP],
  ['DB 멈춤 다시 시도 안내', '배포는 멈췄지만 DB가 아직 켜져 있어 DB 요금이 계속 나옵니다. 스냅샷을 남기고 DB를 내립니다.', CARD_WEB, CARD_APP],
  ['DB 멈춤 다시 시도 버튼', 'DB 멈춤 다시 시도', CARD_WEB, CARD_APP],
  ['DB 멈춤 요청 기본 문구', 'DB 멈춤을 요청했습니다.', CARD_WEB, CARD_APP],
  ['접속 주소 이름', '접속 주소', CARD_WEB, CARD_APP],
  ['삭제할 때 이름', '삭제할 때', CARD_WEB, CARD_APP],
  ['남은 DB 자원 제목(계정 삭제)', '남아 있는 DB 자원', web('auth/ui/MeDeletePage.jsx'), app('app/delete-account.js')],
  ['남은 DB 자원 제목(블록·AWS 삭제 알림)', '남아 있는 DB 자원', web('accounts/ui/AccountsPage.jsx'), app('src/databaseLogic.js')],
]

const describeIf = hasWeb ? describe : describe.skip

describeIf('앱의 DB 문장이 웹 컴포넌트와 같다', () => {
  test.each(SENTENCES)('%s: %s', (_label, sentence, webFiles, appFiles) => {
    const inWeb = webFiles.some((file) => read(file).includes(sentence))
    const inApp = appFiles.some((file) => read(file).includes(sentence))
    expect({ sentence, inWeb }).toEqual({ sentence, inWeb: true })
    expect({ sentence, inApp }).toEqual({ sentence, inApp: true })
  })
})
