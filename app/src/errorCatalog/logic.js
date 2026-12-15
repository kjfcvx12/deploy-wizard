// 오류 목록을 검색어로 거른다 - 웹 features/explains/ui/logic.js 의 filterCatalog 와 같은 동작 (tests 가 같은 경우를 고정한다)
export function filterCatalog(items, query) {
  const list = Array.isArray(items) ? items : []
  const needle = typeof query === 'string' ? query.trim().toLowerCase() : ''
  if (!needle) return list
  return list.filter((item) => {
    const text = [item.summary, item.cause, ...(Array.isArray(item.actions) ? item.actions : [])].join('\n').toLowerCase()
    return text.includes(needle)
  })
}

// 불러오기 실패를 사용자 문구로 - 서버가 준 한국어 문구는 그대로, 없으면 기본 안내
export function errorText(error) {
  const message = typeof error?.message === 'string' ? error.message.trim() : ''
  return message || '잠시 뒤에 다시 시도해 주세요'
}
