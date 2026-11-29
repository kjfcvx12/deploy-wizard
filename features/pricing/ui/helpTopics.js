// 비용 패널의 도움말 글 - 입력칸 밑 안내를 "?" 버튼 뒤로 옮긴 것 (글은 앱 app/src/helpTopics.js 와 같다)
// 요금 경고(배포 요금 안내, "늘어난 만큼 요금도 늘어납니다.")와 금액·가정·포함되지 않는 것은 화면에 남는다
export const HELP_TOPICS = {
  plannedHours: {
    topic: '사용 계획',
    title: '사용 계획',
    lines: ['정한 시간을 넘기면 알림만 보냅니다. 자동으로 끄지 않습니다.'],
  },
  // {cap} 은 서버가 준 작업 개수 상한, {target} 은 고른 기준에 맞는 목표값 형식 - scalingHelpLines 가 채운다
  scaling: {
    topic: '자동 증설',
    title: '자동 증설',
    lines: ['작업 개수는 1~{cap}개까지.', '목표값: {target}.'],
  },
}

// 자동 증설 도움말 문단 - 작업 개수 상한과 목표값 형식을 채운다
export function scalingHelpLines(cap, targetHint) {
  return HELP_TOPICS.scaling.lines.map((line) => line.replace('{cap}', cap).replace('{target}', targetHint))
}
