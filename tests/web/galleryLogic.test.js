import test from 'node:test'
import assert from 'node:assert/strict'
import './useAlias.mjs'

const {
  stateLabel, canOpen, kindLabel, validateFeedback, validatePublish, canWrite, errorText,
} = await import('../../features/gallery/ui/logic.js')
const { galleryApi } = await import('../../features/gallery/ui/api.js')
const { NETWORK_ERROR_TEXT } = await import('../../shared/ui/api.js')

test('stateLabel: three states in Korean, unknown falls back', () => {
  assert.equal(stateLabel('running'), '운영 중')
  assert.equal(stateLabel('stopped'), '멈춤')
  assert.equal(stateLabel('unresponsive'), '응답 없음')
  assert.equal(stateLabel('weird'), '확인 중')
  assert.equal(stateLabel(undefined), '확인 중')
})

test('canOpen: needs a https url and running state', () => {
  assert.equal(canOpen({ url: 'https://a.example.com', state: 'running' }), true)
  assert.equal(canOpen({ url: 'https://a.example.com', state: 'stopped' }), false)
  assert.equal(canOpen({ url: 'https://a.example.com', state: 'unresponsive' }), false)
  assert.equal(canOpen({ url: null, state: 'running' }), false)
  assert.equal(canOpen({ url: '', state: 'running' }), false)
  assert.equal(canOpen({ url: 'javascript:alert(1)', state: 'running' }), false)
  assert.equal(canOpen({ url: 'http://a.example.com', state: 'running' }), false)
  assert.equal(canOpen(null), false)
  assert.equal(canOpen(undefined), false)
})

test('kindLabel', () => {
  assert.equal(kindLabel('comment'), '댓글')
  assert.equal(kindLabel('suggestion'), '개선 제안')
  assert.equal(kindLabel('x'), '의견')
})

test('validateFeedback: empty, whitespace-only, 500 ok, 501 too long, bad kind', () => {
  assert.equal(validateFeedback({ kind: 'comment', body: '좋아요' }), null)
  assert.equal(validateFeedback({ kind: 'suggestion', body: 'a'.repeat(500) }), null)
  assert.equal(validateFeedback({ kind: 'comment', body: '' }), '내용을 적어 주세요')
  assert.equal(validateFeedback({ kind: 'comment', body: '   \n\t ' }), '내용을 적어 주세요')
  assert.equal(validateFeedback({ kind: 'comment', body: undefined }), '내용을 적어 주세요')
  assert.equal(validateFeedback({ kind: 'comment', body: 'a'.repeat(501) }), '내용은 500자까지 적을 수 있습니다')
  assert.equal(validateFeedback({ kind: 'comment', body: '  ' + 'a'.repeat(500) + '  ' }), null)
  assert.equal(validateFeedback({ kind: 'comment', body: '가'.repeat(500) }), null)
  assert.equal(validateFeedback({ kind: 'shout', body: 'x' }), '종류를 골라 주세요')
  assert.equal(validateFeedback({ body: 'x' }), '종류를 골라 주세요')
})

test('validatePublish: title<=60, description<=200, non-blank', () => {
  assert.equal(validatePublish({ title: '내 서비스', description: '소개' }), null)
  assert.equal(validatePublish({ title: 'a'.repeat(60), description: 'b'.repeat(200) }), null)
  assert.equal(validatePublish({ title: 'a'.repeat(61), description: 'x' }), '제목은 60자까지 적을 수 있습니다')
  assert.equal(validatePublish({ title: 'x', description: 'b'.repeat(201) }), '소개는 200자까지 적을 수 있습니다')
  assert.equal(validatePublish({ title: '  ', description: 'x' }), '제목을 적어 주세요')
  assert.equal(validatePublish({ title: 'x', description: '   ' }), '소개를 적어 주세요')
  assert.equal(validatePublish({}), '제목을 적어 주세요')
  assert.equal(validatePublish({ title: 5, description: 'x' }), '제목을 적어 주세요')
})

test('canWrite: only signed-in', () => {
  assert.equal(canWrite({ signedIn: true }), true)
  assert.equal(canWrite({ signedIn: false }), false)
  assert.equal(canWrite({}), false)
  assert.equal(canWrite(undefined), false)
})

test('errorText: 429 mentions remaining seconds, network, server message, fallback', () => {
  const e429 = Object.assign(new Error('요청이 너무 많습니다. 42초 뒤에 다시 시도해 주세요'), { status: 429 })
  assert.match(errorText(e429), /42초/)
  const eOwn = Object.assign(new Error('너무 빨리 쓰고 있습니다. 7초 뒤에 다시 시도해 주세요'), { status: 429 })
  assert.match(errorText(eOwn), /7초/)
  assert.match(errorText(Object.assign(new Error('요청 실패 (429)'), { status: 429 })), /잠시 뒤/)
  assert.equal(errorText(Object.assign(new Error('x'), { status: 0 })), NETWORK_ERROR_TEXT)
  assert.equal(errorText(Object.assign(new Error('공개된 서비스가 없습니다'), { status: 404 })), '공개된 서비스가 없습니다')
  assert.equal(errorText(Object.assign(new Error('요청 실패 (500)'), { status: 500 })), '처리하지 못했습니다. 잠시 뒤 다시 시도해 주세요')
  assert.equal(errorText(null), '처리하지 못했습니다. 잠시 뒤 다시 시도해 주세요')
})

// fetch 를 흉내 내서 요청 모양을 본다
const withFetch = async (fn) => {
  const calls = []
  const original = globalThis.fetch
  globalThis.fetch = async (path, init) => {
    calls.push({ path, init })
    return { ok: true, status: 200, json: async () => ({ ok: true }) }
  }
  try {
    await fn()
  } finally {
    globalThis.fetch = original
  }
  return calls
}

test('galleryApi: paths and bodies', async () => {
  const calls = await withFetch(async () => {
    await galleryApi.list()
    await galleryApi.list(5)
    await galleryApi.detail(3)
    await galleryApi.mine(7)
    await galleryApi.publish(7, { title: 't', description: 'd' })
    await galleryApi.unpublish(7)
    await galleryApi.feedbackCreate(3, { kind: 'comment', body: 'b' })
    await galleryApi.feedbackCreate(3, { kind: 'comment', body: 'b', parent_id: 11 })
    await galleryApi.feedbackReport(11, '')
    await galleryApi.feedbackReport(11, '  스팸  ')
    await galleryApi.listingReport(3, undefined)
    await galleryApi.feedbackHide(11)
  })
  const view = calls.map((c) => [c.init.method || 'GET', c.path, c.init.body])
  assert.deepEqual(view, [
    ['GET', '/api/gallery', undefined],
    ['GET', '/api/gallery?after=5', undefined],
    ['GET', '/api/gallery/3', undefined],
    ['GET', '/api/deploys/7/gallery', undefined],
    ['PUT', '/api/deploys/7/gallery', JSON.stringify({ title: 't', description: 'd' })],
    ['DELETE', '/api/deploys/7/gallery', undefined],
    ['POST', '/api/gallery/3/feedbacks', JSON.stringify({ kind: 'comment', body: 'b', parent_id: null })],
    ['POST', '/api/gallery/3/feedbacks', JSON.stringify({ kind: 'comment', body: 'b', parent_id: 11 })],
    ['POST', '/api/feedbacks/11/report', JSON.stringify({ reason: null })],
    ['POST', '/api/feedbacks/11/report', JSON.stringify({ reason: '스팸' })],
    ['POST', '/api/gallery/3/report', JSON.stringify({ reason: null })],
    ['POST', '/api/feedbacks/11/hide', undefined],
  ])
})

test('galleryApi: bad ids never reach the network', async () => {
  const calls = await withFetch(async () => {
    for (const run of [
      () => galleryApi.detail('abc'),
      () => galleryApi.detail(0),
      () => galleryApi.detail('3/../x'),
      () => galleryApi.list(-1),
      () => galleryApi.mine(null),
      () => galleryApi.feedbackHide(2147483648),
    ]) await assert.rejects(run, /번호/)
  })
  assert.equal(calls.length, 0)
})
