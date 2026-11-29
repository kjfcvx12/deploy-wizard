// 환경변수 카드의 도움말 글 - 머리말과 아래 안내를 "?" 버튼 뒤로 옮긴 것 (글은 앱 app/src/helpTopics.js 와 같다)
export const HELP_TOPICS = {
  intro: {
    topic: '환경변수',
    title: '환경변수',
    lines: [
      '코드에서 필요한 값을 찾았습니다. 값은 이 화면에서만 입력하고, 한 번 저장하면 다시 보여 드리지 않습니다.',
      '자동으로 찾지 못한 변수가 있을 수 있습니다. 배포 후 앱이 시작하지 못하면 알려 드립니다.',
    ],
  },
}

// 환경변수 도움말 문단 - 입력할 변수가 하나도 없는 대기 상태에서는 머리말을 빼고 아래 안내만 보인다
export function envHelpLines(noRows) {
  const [intro, missing] = HELP_TOPICS.intro.lines
  return noRows ? [missing] : [intro, missing]
}
