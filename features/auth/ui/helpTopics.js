// 로그인·개인 토큰 화면의 도움말 글 - 소개 글을 "?" 버튼 뒤로 옮긴 것 (글은 앱 app/src/helpTopics.js 와 같다)
// 실패·서버 설정 안내, 폐기·삭제 확인 글은 화면에 남는다
export const HELP_TOPICS = {
  login: {
    topic: '로그인',
    title: '로그인',
    lines: ['Google 계정으로 로그인합니다. 허용된 계정만 들어올 수 있습니다.'],
    // 로그인 없이도 되는 서버에서만 덧붙는 문단
    extraLines: ['로그인하지 않아도 쓸 수 있습니다. 로그인하면 내 정보와 개인 토큰을 관리할 수 있습니다.'],
  },
  tokens: {
    topic: '개인 토큰 (MCP)',
    title: '개인 토큰 (MCP)',
    lines: ['Claude Code 같은 MCP 클라이언트가 이 계정으로 마법사를 쓰게 하는 토큰입니다. 원문은 만들 때 한 번만 보입니다.'],
  },
  mcpRegister: {
    topic: 'MCP 등록',
    title: 'MCP 등록',
    lines: ['MCP 등록에는 아래 한 줄을 환경변수로 넣으세요.'],
  },
}

// 로그인 도움말 문단 - 로그인 단추가 있을 때는 소개, 로그인 없이도 되는 서버면 안내 한 줄이 더해진다 (둘 다 없으면 빈 배열)
export function loginHelpLines(ready, offNote) {
  const [intro] = HELP_TOPICS.login.lines
  const [off] = HELP_TOPICS.login.extraLines
  return [...(ready ? [intro] : []), ...(offNote ? [off] : [])]
}
