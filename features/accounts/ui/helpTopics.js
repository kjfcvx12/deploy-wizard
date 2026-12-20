import { helpCloseLabel as sharedCloseLabel, helpLabel as sharedLabel, helpLines as sharedLines } from '../../../shared/ui/helpLogic.js'

// 계정 화면의 도움말 글 - 화면에 늘어놓던 설명을 "?" 버튼 뒤로 옮긴 것. 글은 앱(app/src/components/accounts)과 같다
// 한 항목 = 버튼 이름에 쓰는 topic, 팝업 제목 title, 문단 lines. 상태·오류·알림은 여기에 두지 않는다
export const HELP_TOPICS = {
  page: {
    topic: '계정 연결',
    title: '계정 연결',
    lines: ['블록 하나에 AWS 계정 하나와 GitHub 하나를 묶어 연결합니다. 한 번 연결해 두면 그 블록으로 몇 개든 배포할 수 있어 보통 블록 하나면 충분합니다. 다른 AWS 계정에도 배포할 때만 블록을 추가하세요.'],
    // 블록이 하나도 없을 때만 덧붙는 문단
    extraLines: ['아직 블록이 없습니다 — 위 [＋ 블록 추가]로 시작하세요. 배포하려면 AWS 계정 연결이 필요하고, GitHub 연결은 private 레포를 쓸 때 필요합니다.'],
  },
  blockPick: {
    topic: '블록 선택',
    title: '블록 선택',
    lines: ['선택한 블록이 새 배포에서 미리 골라집니다.'],
  },
  awsNone: {
    topic: 'AWS 연결 전',
    title: 'AWS 연결 전',
    lines: ['이 블록은 아직 AWS 연결 전입니다. 이 서버에서는 AWS 계정을 연결해야 이 블록으로 배포할 수 있습니다 (서버 운영자가 허락한 사용자만 연결 없이 배포할 수 있습니다).'],
  },
  awsNoRole: {
    topic: 'AWS 역할 미등록',
    title: 'AWS 역할 미등록',
    lines: ['역할 미등록 — 스택을 만들고 RoleArn을 넣으면 연결됩니다'],
  },
  githubNone: {
    topic: 'GitHub 연결 전',
    title: 'GitHub 연결 전',
    lines: ['이 블록은 아직 GitHub 연결 전입니다. 연결하지 않으면 public 레포만 배포할 수 있습니다.'],
  },
}

// "?" 버튼의 접근성 이름 - 앱과 같다 (논리는 shared/ui/helpLogic.js)
export function helpLabel(key) {
  return sharedLabel(HELP_TOPICS, key)
}

// 팝업 닫기 버튼의 접근성 이름
export function helpCloseLabel(key) {
  return sharedCloseLabel(HELP_TOPICS, key)
}

// 팝업에 보일 문단들 - empty 가 참이면 (page 만) 빈 상태 문단이 뒤에 붙는다
export function helpLines(key, empty = false) {
  return sharedLines(HELP_TOPICS, key, empty)
}
