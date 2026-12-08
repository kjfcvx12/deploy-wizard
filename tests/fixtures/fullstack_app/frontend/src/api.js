// 내 PC 개발용 주소 - 함께 배포하면 빌드용 복사본에서만 /api 로 바뀐다
const API="http://localhost:8081"

// 항목 목록
export async function listItems() {
  const response = await fetch(`${API}/items`)
  if (!response.ok) throw new Error('목록을 불러오지 못했어요')
  return response.json()
}

// 항목 추가
export async function addItem(name) {
  const response = await fetch(`${API}/items`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name }),
  })
  if (!response.ok) throw new Error('항목을 추가하지 못했어요')
  return response.json()
}
