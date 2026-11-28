// 쌓인 화면을 모두 걷은 뒤 target 으로 바꾼다 - 로그인·로그아웃·계정 삭제 뒤 이전 화면(이전 사용자의 목록)이 뒤로가기에 남지 않게
// 걷을 수 없거나 걷기가 던지면 replace 만 한다. replace 가 던지면 그대로 던진다 (부른 쪽이 다시 시도·붙들기 해제를 정한다)
export function resetTo(router, target) {
  try {
    if (router.canDismiss?.()) router.dismissAll?.()
  } catch {
    // 걷을 화면이 없거나 아직 받을 수 없는 순간 - replace 만 한다
  }
  router.replace(target)
}
