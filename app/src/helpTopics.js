// 둥근 "?" 도움말 뒤로 옮긴 설명 글 모음 - 화면에 늘어놓지 않고 눌렀을 때만 보인다 (글은 옮기기만 했고 바꾸지 않았다. 웹 features/*/ui/helpTopics.js 와 같은 글)
// 각 항목은 { topic: 접근성 이름에 쓰는 주제, title: 팝업 제목, lines: 한 줄이 한 문단 }. 계정 연결 화면의 도움말은 components/accounts 에 있다
import { KIND_HINT, MAIL_HINT, PUSH_HINT, PUSH_SCOPE_HINT } from './ops/notificationSettings'
import { NOTIFICATION_KIND_LABEL, NOTIFICATION_KINDS } from './ops/constants'
import { DESCRIPTION_MAX, TITLE_MAX } from './gallery/logic'

// 새 배포 - 분석 결과 머리
export const ADVICE_HELP = {
  topic: '분석 결과',
  title: '분석 결과',
  lines: ['분석은 읽기만 합니다. 배포를 누르기 전에는 AWS에 아무것도 만들지 않습니다.'],
}

// 새 배포 - 연결된 계정이 없을 때 ("연결된 계정이 없습니다." 한 줄은 화면에 남는다)
export const NO_CONNECTION_HELP = {
  topic: '연결된 계정 없음',
  title: '계정 연결 안내',
  lines: ['계정 연결을 하면 비공개 레포와 내 AWS 계정으로 배포할 수 있습니다.'],
}

// 새 배포 - 레포 입력 아래 안내 (브랜치 기본값, GitHub 연결 여부에 따라 줄이 달라진다)
export const REPO_INPUT_TOPIC = '레포 입력'

// 배포 상세 - 환경변수 카드 머리 (입력할 변수가 하나도 없는 대기 상태의 "[이어서 배포]를 눌러 계속하세요" 줄은 화면에 남는다)
export const ENV_HELP = {
  topic: '환경변수',
  title: '환경변수',
  intro: '코드에서 필요한 값을 찾았습니다. 값은 이 화면에서만 입력하고, 한 번 저장하면 다시 보여 드리지 않습니다.',
  missing: '자동으로 찾지 못한 변수가 있을 수 있습니다. 배포 후 앱이 시작하지 못하면 알려 드립니다.',
}

// 환경변수 도움말 문단 - 입력할 변수가 하나도 없는 대기 상태에서는 머리말을 빼고 아래 안내만 보인다 (웹 envHelpLines 와 같다)
export const envHelpLines = (noRows) => (noRows ? [ENV_HELP.missing] : [ENV_HELP.intro, ENV_HELP.missing])

// 배포 상세 - 멈춘 상태 카드 ("멈춘 상태입니다." 한 줄과 요금 문장은 화면에 남는다)
export const STOPPED_HELP = {
  topic: '멈춘 상태',
  title: '멈춘 상태',
  lines: ['컨테이너와 주소는 내려갔습니다.'],
}

// 배포 상세 - 멈춘 상태 카드에 늘 보이는 요금 문장 (요금 이야기는 "?" 뒤로 보내지 않는다. 웹 "멈춘 상태" 도움말의 둘째 문장과 같은 글)
export const STOPPED_COST_LINE = '이미지만 남겨 두었고(소액의 저장 요금), [다시 켜기]를 누르면 빌드 없이 같은 버전이 다시 뜹니다.'

// 배포 상세 - 실패 해설 카드의 선택지 밑 안내
export const EXPLAIN_CHOICE_HELP = {
  topic: '선택하지 않을 때',
  title: '선택하지 않을 때',
  lines: ['아무것도 누르지 않으면 그대로 둡니다. 자동으로 지우지 않습니다.'],
}

// 문제(인시던트) 상세 - 확인이 필요할 때의 선택지 밑 안내
export const INCIDENT_CHOICE_HELP = {
  topic: '선택하지 않을 때',
  title: '선택하지 않을 때',
  lines: ['아무것도 누르지 않으면 그대로 둡니다. 마법사가 자동으로 지우거나 바꾸지 않습니다.'],
}

// 배포 설정 - 맨 아래 "저장" 안내 자리의 기본 글
export const DEPLOY_SETTINGS_SAVE_HELP = {
  topic: '설정 저장',
  title: '설정 저장',
  lines: ['변경은 누르는 즉시 저장됩니다. 이미 진행 중인 배포에는 영향이 없습니다.'],
}

// 알림 설정 - 맨 아래 "저장" 안내 자리의 기본 글
export const NOTIFY_SAVE_HELP = {
  topic: '설정 저장',
  title: '설정 저장',
  lines: ['변경은 누르는 즉시 저장됩니다.'],
}

// 알림 설정 - 스위치 둘의 설명
export const NOTIFY_MAIL_LINES = [MAIL_HINT]
export const NOTIFY_PUSH_LINES = [PUSH_HINT, PUSH_SCOPE_HINT]

// 알림 설정 - 받을 알림 종류 설명 (종류마다 "이름 — 설명" 한 줄 + 맨 끝 안내)
export const NOTIFY_KINDS_FOOT = '끈 종류는 앱 안 알림 목록에도 남지 않습니다'
export const NOTIFY_KINDS_HELP = {
  topic: '받을 알림',
  title: '받을 알림',
  lines: [...NOTIFICATION_KINDS.map((kind) => `${NOTIFICATION_KIND_LABEL[kind]} — ${KIND_HINT[kind]}`), NOTIFY_KINDS_FOOT],
}

// 내 정보 - 맨 아래 한 줄
export const ME_HELP = {
  topic: '개인 토큰 (MCP)',
  title: '개인 토큰 (MCP)',
  lines: ['MCP 개인 토큰은 웹의 내 정보에서 만듭니다.'],
}

// 로그인 - 소개 글 (로그인 켠 서버: 소개, 로그인 없이도 되는 서버: 안내 한 줄이 더해진다)
export const LOGIN_INTRO = 'Google 계정으로 로그인합니다. 허용된 계정만 들어올 수 있습니다.'
export const LOGIN_OFF_NOTE = '로그인하지 않아도 쓸 수 있습니다. 로그인하면 내 정보와 개인 토큰을 관리할 수 있습니다.'
export const LOGIN_TOPIC = '로그인'

// 갤러리 목록 (웹 features/gallery/ui/helpTopics.js 의 list 와 같은 글)
export const GALLERY_LIST_HELP = {
  topic: '갤러리',
  title: '갤러리',
  lines: [
    '주인이 공개하기로 한 서비스만 모아 보여 줍니다. 로그인하지 않아도 볼 수 있습니다.',
    '카드의 [열기]는 지금 운영 중인 서비스에만 보입니다. 멈춘 서비스는 다시 켜질 때까지 열 수 없습니다.',
  ],
}

// 갤러리 상세의 의견 (웹의 detail 과 같은 글)
export const GALLERY_DETAIL_HELP = {
  topic: '서비스 의견',
  title: '서비스 의견',
  lines: [
    '로그인하면 댓글이나 개선 제안을 남기고, 문제가 있는 의견이나 서비스를 신고할 수 있습니다.',
    '작성자는 이름 대신 "주인", "사용자 1" 처럼 표시됩니다. 이메일은 보이지 않습니다.',
    '여러 사람이 신고한 의견이나 서비스는 자동으로 가려집니다.',
  ],
}

// 배포 상세 - 갤러리 공개 카드 (웹 features/gallery/ui/helpTopics.js 의 publish 와 같은 글)
export const PUBLISH_HELP = {
  topic: '갤러리 공개',
  title: '갤러리 공개',
  lines: [
    `제목(${TITLE_MAX}자까지)과 소개(${DESCRIPTION_MAX}자까지)만 공개됩니다. 레포 주소·로그·계정 정보는 나가지 않습니다.`,
    '실행 중인 서비스만 공개할 수 있습니다. 공개한 뒤에도 서비스를 멈추면 갤러리에는 "멈춤"으로 보입니다.',
    '끄면 목록 줄과 달린 의견·신고가 함께 지워지고, 다시 켜면 처음부터 시작합니다.',
  ],
}
