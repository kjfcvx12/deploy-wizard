import { resetTo } from '../auth/resetTo'

// 가짜 라우터 - 부른 순서를 적는다
const fakeRouter = ({ canDismiss = true, dismissThrows = false, replaceThrows = false } = {}) => {
  const calls = []
  return {
    calls,
    canDismiss: () => { calls.push('canDismiss'); return canDismiss },
    dismissAll: () => { calls.push('dismissAll'); if (dismissThrows) throw new Error('걷을 화면 없음') },
    replace: (to) => { calls.push(`replace:${to}`); if (replaceThrows) throw new Error('아직 이동할 수 없음') },
  }
}

describe('resetTo - 쌓인 화면을 걷은 뒤 바꾼다', () => {
  test('걷을 화면이 있으면 dismissAll 다음 replace', () => {
    const router = fakeRouter()
    resetTo(router, '/')
    expect(router.calls).toEqual(['canDismiss', 'dismissAll', 'replace:/'])
  })

  test('걷을 화면이 없으면 replace 만', () => {
    const router = fakeRouter({ canDismiss: false })
    resetTo(router, '/login')
    expect(router.calls).toEqual(['canDismiss', 'replace:/login'])
  })

  test('dismissAll 이 던져도 replace 는 한다', () => {
    const router = fakeRouter({ dismissThrows: true })
    resetTo(router, '/')
    expect(router.calls).toEqual(['canDismiss', 'dismissAll', 'replace:/'])
  })

  test('canDismiss·dismissAll 이 없는 라우터도 replace 는 한다', () => {
    const calls = []
    resetTo({ replace: (to) => calls.push(to) }, '/')
    expect(calls).toEqual(['/'])
  })

  test('replace 가 던지면 부른 쪽이 처리하도록 그대로 던진다', () => {
    expect(() => resetTo(fakeRouter({ replaceThrows: true }), '/')).toThrow('아직 이동할 수 없음')
  })
})
