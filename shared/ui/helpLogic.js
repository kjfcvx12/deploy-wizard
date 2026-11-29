// "?" 도움말 공통 논리 - 기능마다 가진 helpTopics.js 의 글 묶음(registry)을 받아 이름·문단을 만든다
// registry 의 한 항목 = { topic: 버튼 접근성 이름에 쓰는 주제, title: 팝업 제목, lines: 문단들, extraLines?: 조건이 맞을 때 뒤에 붙는 문단들 }

// "?" 버튼의 접근성 이름 - 앱과 같다 (비밀·번호는 넣지 않는다)
export function helpLabel(topics, key) {
  return `도움말: ${topics[key].topic}`
}

// 팝업 닫기 버튼의 접근성 이름
export function helpCloseLabel(topics, key) {
  return `도움말 닫기: ${topics[key].topic}`
}

// 팝업에 보일 문단들 - extra 가 참이고 extraLines 가 있으면 뒤에 붙는다
export function helpLines(topics, key, extra = false) {
  const entry = topics[key]
  return extra && entry.extraLines ? [...entry.lines, ...entry.extraLines] : entry.lines
}

// 글 묶음이 규칙을 지키는지 본다 - 비어 있는 이름·제목·문단, 같은 주제 이름이 겹치면 문제 글을 돌려준다 (없으면 빈 배열)
export function helpRegistryProblems(topics) {
  const problems = []
  const seen = new Set()
  for (const [key, entry] of Object.entries(topics)) {
    if (typeof entry.topic !== 'string' || !entry.topic.trim()) problems.push(`${key}: topic 이 비었습니다`)
    if (typeof entry.title !== 'string' || !entry.title.trim()) problems.push(`${key}: title 이 비었습니다`)
    const all = [...(entry.lines || []), ...(entry.extraLines || [])]
    if (!entry.lines || entry.lines.length === 0) problems.push(`${key}: lines 가 비었습니다`)
    if (all.some((line) => typeof line !== 'string' || !line.trim())) problems.push(`${key}: 빈 문단이 있습니다`)
    if (seen.has(entry.topic)) problems.push(`${key}: topic 이 겹칩니다 (${entry.topic})`)
    seen.add(entry.topic)
  }
  return problems
}
