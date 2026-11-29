import { KIND_HINT, MAIL_HINT, NOTIFICATION_KINDS, NOTIFICATION_KIND_LABEL, PUSH_HINT_WEB } from './constants.js'

// 알림 설정 화면의 도움말 글 - 스위치 밑 설명을 "?" 버튼 뒤로 옮긴 것 (글은 constants.js 의 것 그대로, 앱 app/src/helpTopics.js 와 같다)
export const HELP_TOPICS = {
  mail: { topic: '메일 받기', title: '메일 받기', lines: [MAIL_HINT] },
  push: { topic: '푸시 받기', title: '푸시 받기', lines: [PUSH_HINT_WEB] },
  // 알림 종류 - 종류마다 "이름 — 설명" 한 줄
  kinds: {
    topic: '알림 종류',
    title: '알림 종류',
    lines: NOTIFICATION_KINDS.map((kind) => `${NOTIFICATION_KIND_LABEL[kind]} — ${KIND_HINT[kind]}`),
  },
  // 맨 아래 저장 안내
  save: {
    topic: '설정 저장',
    title: '설정 저장',
    lines: ['끈 종류는 알림 목록에도 남지 않습니다. 변경은 누르는 즉시 저장됩니다.'],
  },
}
