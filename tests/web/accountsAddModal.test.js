import test from 'node:test'
import assert from 'node:assert/strict'
import { addModalView, canSubmitAddModal } from '../../features/accounts/ui/logic.js'
import { openModal, shouldBlockCancel } from '../../features/accounts/ui/modal.js'

test('블록 추가 창의 글', () => {
  for (const target of [null, undefined]) {
    const view = addModalView(target, '무시')
    assert.equal(view.title, '연결 블록 추가')
    assert.equal(view.submitText, '추가')
    assert.equal(view.closeLabel, '블록 추가 닫기')
    assert.match(view.description, /서비스 이름이 아닙니다/)
  }
})

test('AWS 새 계정 창의 글 - 블록 이름이 닫기 이름에 들어간다', () => {
  const view = addModalView(7, '운영')
  assert.equal(view.title, 'AWS 계정 추가')
  assert.equal(view.submitText, '다음')
  assert.equal(view.closeLabel, '운영 AWS 계정 추가 닫기')
  assert.match(view.description, /안내 창이 뜹니다/)
  // 블록을 못 찾아도 깨지지 않는다
  assert.equal(addModalView(7, undefined).closeLabel, 'AWS 계정 추가 닫기')
  // c_id 0 도 블록 추가로 오인하지 않는다
  assert.equal(addModalView(0, 'a').title, 'AWS 계정 추가')
})

test('이름 창의 확인 버튼 잠금', () => {
  assert.equal(canSubmitAddModal('운영', false), true)
  assert.equal(canSubmitAddModal('  ', false), false)
  assert.equal(canSubmitAddModal('', false), false)
  assert.equal(canSubmitAddModal('운영', true), false)
  assert.equal(canSubmitAddModal(undefined, false), false)
})

test('요청 중에는 Esc 를 막는다', () => {
  assert.equal(shouldBlockCancel(true), true)
  assert.equal(shouldBlockCancel(false), false)
})

test('openModal - 열고 data-autofocus 칸에 초점, 이미 열렸으면 다시 열지 않는다', () => {
  const calls = []
  const input = { focus: () => calls.push('focus') }
  const dialog = { open: false, showModal() { calls.push('show'); this.open = true }, querySelector: (q) => (q === '[data-autofocus]' ? input : null) }
  openModal(dialog)
  assert.deepEqual(calls, ['show', 'focus'])
  openModal(dialog)
  assert.deepEqual(calls, ['show', 'focus'])
  openModal(null)
  const bare = { open: false, showModal() { this.open = true }, querySelector: () => null }
  openModal(bare)
  assert.equal(bare.open, true)
})
