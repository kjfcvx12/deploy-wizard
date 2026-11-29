// 배포 화면(새 배포 폼·상세·설정)의 도움말 글 - 화면에 늘어놓던 설명을 "?" 버튼 뒤로 옮긴 것 (글은 옮기기만 했고 바꾸지 않았다. 앱 app/src/helpTopics.js 와 같은 글)
// 한 항목 = 버튼 이름에 쓰는 topic, 팝업 제목 title, 문단 lines. 상태·오류·알림·확인 창은 여기에 두지 않는다
export const HELP_TOPICS = {
  // 새 배포 폼 - 레포 입력 아래 안내 (줄은 repoInputHelpLines 가 연결 여부에 따라 만든다)
  repoInput: {
    topic: '레포 입력',
    title: '레포 입력',
    lines: ['브랜치를 고르지 않으면 레포의 기본 브랜치를 분석합니다.'],
  },
  // 배포 상세 - 멈춘 상태 카드 ("멈춘 상태입니다." 한 줄과 요금 문장(STOPPED_COST_LINE)은 화면에 남는다)
  stopped: {
    topic: '멈춘 상태',
    title: '멈춘 상태',
    lines: ['컨테이너와 주소는 내려갔습니다.'],
  },
  // 배포 설정 - 스위치 둘의 설명 (주제 이름은 스위치 이름)
  autoRedeploy: {
    topic: '새 커밋이 오면 자동 재배포',
    title: '새 커밋이 오면 자동 재배포',
    lines: ['이 레포의 배포 브랜치에 새 커밋이 올라오면 마법사가 다시 배포합니다. 끄면 "새 커밋 있음" 표시만 남고, 직접 [다시 배포]를 눌러야 합니다.'],
  },
  autoRecover: {
    topic: '문제가 생기면 자동 복구',
    title: '문제가 생기면 자동 복구',
    lines: ['실행 중인 서비스가 응답하지 않으면 마법사가 복구를 시도하고 무엇을 했는지 알려 드립니다. 자동 복구는 재시작과 이전 버전으로 되돌리기만 합니다. 삭제나 사양 변경은 직접 확인한 뒤에만 합니다.'],
  },
  // 배포 설정 - 예정 사용 시간 입력칸 아래 안내
  plannedHours: {
    topic: '예정 사용 시간',
    title: '예정 사용 시간',
    lines: ['넘기면 알림만 보냅니다. 자동으로 끄지 않습니다. 비워 두면 예정 시간 없이 계속 쓰는 것으로 봅니다.'],
  },
  // 배포 설정 - 맨 아래 저장 안내
  settingsSave: {
    topic: '설정 저장',
    title: '설정 저장',
    lines: ['스위치는 누르는 즉시 저장되고, 예정 사용 시간은 [저장]을 눌러야 반영됩니다. 이미 진행 중인 배포에는 영향이 없습니다.'],
  },
}

// 레포 입력 도움말 문단 - 브랜치 안내 + GitHub 연결 여부(와 불러온 레포 수)에 따른 안내
export function repoInputHelpLines(connected, repoCount) {
  const [branchLine] = HELP_TOPICS.repoInput.lines
  if (!connected) return [branchLine, '지금은 public 레포만 됩니다 — private 레포는 위에서 GitHub 연결을 고르세요.']
  const list = repoCount > 0 ? ` — 입력창을 누르면 이 계정의 레포 ${repoCount}개가 목록으로 나옵니다` : ''
  return [branchLine, `GitHub 연결을 골랐으니 private 레포도 됩니다${list}.`]
}

// 배포 상세 - 멈춘 상태 카드에 늘 보이는 요금 문장 (요금 이야기는 "?" 뒤로 보내지 않는다. 앱 STOPPED_COST_LINE 과 같은 글)
export const STOPPED_COST_LINE = '이미지만 남겨 두었고(소액의 저장 요금), [다시 켜기]를 누르면 빌드 없이 같은 버전이 다시 뜹니다.'
