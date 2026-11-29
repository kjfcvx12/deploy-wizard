// 대화상자 열기 - showModal 은 맨 앞 입력이 아니라 첫 초점 요소(닫기 버튼)에 초점을 주므로, data-autofocus 가 붙은 칸에 직접 초점을 준다
export function openModal(dialog) {
  if (!dialog || dialog.open) return
  dialog.showModal()
  dialog.querySelector('[data-autofocus]')?.focus()
}

// Esc(cancel 이벤트)를 막아야 하는가 - 요청이 가는 동안은 창이 먼저 사라지지 않게 한다
export function shouldBlockCancel(busy) {
  return !!busy
}
