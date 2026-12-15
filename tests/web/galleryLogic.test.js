import test from 'node:test'
import assert from 'node:assert/strict'
import './useAlias.mjs'

const {
  stateLabel, canOpen, kindLabel, validateFeedback, validatePublish, canWrite, errorText,
  nextCursor, canLoadMore, mergeCards, feedbackCountText, validateReportReason, canReportFeedback, canReportListing,
  canHideFeedback, canReplyFeedback, stateBadgeClass, listingPath,
  prefillToForm, shouldApplyPrefill, screenshotSrc, validateScreenshotFile, screenshotErrorText, shouldPollScreenshot,
  publishCardState, unpublishConfirmText, publishFormChanged, hideConfirmText, HIDE_CONFIRM_TITLE,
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

test('nextCursor: last card g_l_id, null when empty', () => {
  assert.equal(nextCursor([{ g_l_id: 9 }, { g_l_id: 5 }]), 5)
  assert.equal(nextCursor([]), null)
  assert.equal(nextCursor(null), null)
  assert.equal(nextCursor([{ g_l_id: 'x' }]), null)
})

test('canLoadMore: only a full page (20) means more', () => {
  assert.equal(canLoadMore(Array.from({ length: 20 }, (_, i) => ({ g_l_id: 100 - i }))), true)
  assert.equal(canLoadMore(Array.from({ length: 19 }, (_, i) => ({ g_l_id: 100 - i }))), false)
  assert.equal(canLoadMore([]), false)
  assert.equal(canLoadMore(null), false)
})

test('mergeCards: appends new cards, skips duplicates, keeps order', () => {
  const a = [{ g_l_id: 9 }, { g_l_id: 8 }]
  const b = [{ g_l_id: 8 }, { g_l_id: 7 }]
  assert.deepEqual(mergeCards(a, b).map((c) => c.g_l_id), [9, 8, 7])
  assert.deepEqual(mergeCards(null, b).map((c) => c.g_l_id), [8, 7])
  assert.deepEqual(mergeCards(a, null).map((c) => c.g_l_id), [9, 8])
})

test('feedbackCountText', () => {
  assert.equal(feedbackCountText(0), '의견 없음')
  assert.equal(feedbackCountText(3), '의견 3개')
  assert.equal(feedbackCountText(undefined), '의견 없음')
  assert.equal(feedbackCountText(-2), '의견 없음')
})

test('validateReportReason: blank ok, 200 ok, 201 too long', () => {
  assert.equal(validateReportReason(''), null)
  assert.equal(validateReportReason('   '), null)
  assert.equal(validateReportReason(undefined), null)
  assert.equal(validateReportReason('가'.repeat(200)), null)
  assert.equal(validateReportReason('  ' + 'a'.repeat(200) + '  '), null)
  assert.equal(validateReportReason('a'.repeat(201)), '사유는 200자까지 적을 수 있습니다')
})

test('canReportFeedback: signed in, not mine, not hidden', () => {
  assert.equal(canReportFeedback({ mine: false, hidden: false }, true), true)
  assert.equal(canReportFeedback({ mine: true, hidden: false }, true), false)
  assert.equal(canReportFeedback({ mine: false, hidden: true }, true), false)
  assert.equal(canReportFeedback({ mine: false, hidden: false }, false), false)
  assert.equal(canReportFeedback(null, true), false)
})

test('canReportListing: signed in and not the owner', () => {
  assert.equal(canReportListing({ is_owner: false }, true), true)
  assert.equal(canReportListing({ is_owner: true }, true), false)
  assert.equal(canReportListing({ is_owner: false }, false), false)
  assert.equal(canReportListing(null, true), false)
})

test('canHideFeedback: signed-in owner only, visible items only', () => {
  assert.equal(canHideFeedback({ hidden: false }, { is_owner: true }, true), true)
  assert.equal(canHideFeedback({ hidden: false }, { is_owner: true }, false), false)
  assert.equal(canHideFeedback({ hidden: false }, { is_owner: true }), false)
  assert.equal(canHideFeedback({ hidden: true }, { is_owner: true }, true), false)
  assert.equal(canHideFeedback({ hidden: false }, { is_owner: false }, true), false)
  assert.equal(canHideFeedback({ hidden: false }, null, true), false)
})

test('canReplyFeedback: signed-in owner only, top-level visible items only', () => {
  assert.equal(canReplyFeedback({ hidden: false }, { is_owner: true }, true, true), true)
  assert.equal(canReplyFeedback({ hidden: false }, { is_owner: true }, true, false), false)
  assert.equal(canReplyFeedback({ hidden: false }, { is_owner: true }, true), false)
  assert.equal(canReplyFeedback({ hidden: false }, { is_owner: true }, false, true), false)
  assert.equal(canReplyFeedback({ hidden: true }, { is_owner: true }, true, true), false)
  assert.equal(canReplyFeedback({ hidden: false }, { is_owner: false }, true, true), false)
})

test('stateBadgeClass: running ok, unresponsive err, rest neutral', () => {
  assert.equal(stateBadgeClass('running'), 'ok')
  assert.equal(stateBadgeClass('unresponsive'), 'err')
  assert.equal(stateBadgeClass('stopped'), '')
  assert.equal(stateBadgeClass('weird'), '')
})

test('listingPath: detail route for a valid id, gallery list otherwise', () => {
  assert.equal(listingPath({ g_l_id: 12 }), '/gallery/12')
  assert.equal(listingPath({ g_l_id: 'x/../y' }), '/gallery')
  assert.equal(listingPath(null), '/gallery')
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

const MINE_OFF = { is_public: false, g_l_id: null, title: null, description: null, state: null, feedback_count: 0, hidden: false }
const MINE_ON = { is_public: true, g_l_id: 3, title: '제목', description: '소개', state: 'running', feedback_count: 2, hidden: false }

test('publishCardState: not signed in -> login, no calls wanted', () => {
  for (const signedIn of [false, undefined, null, 'yes']) {
    assert.deepEqual(publishCardState({ deployStatus: 'running', mine: null, signedIn }), {
      mode: 'login', reason: '로그인하면 공개할 수 있습니다', canPublish: false, canEdit: false, canUnpublish: false,
    })
  }
  assert.equal(publishCardState({ deployStatus: 'running', mine: MINE_ON, signedIn: false }).mode, 'login')
  assert.equal(publishCardState().mode, 'login')
})

test('publishCardState: signed in without mine yet -> loading', () => {
  assert.deepEqual(publishCardState({ deployStatus: 'running', mine: null, signedIn: true }), {
    mode: 'loading', reason: '', canPublish: false, canEdit: false, canUnpublish: false,
  })
  assert.equal(publishCardState({ deployStatus: 'running', mine: undefined, signedIn: true }).mode, 'loading')
})

test('publishCardState: not published + not running -> cannot with one-line reason', () => {
  for (const deployStatus of ['stopped', 'failed', 'needs_input', 'queued', 'deploying', undefined]) {
    assert.deepEqual(publishCardState({ deployStatus, mine: MINE_OFF, signedIn: true }), {
      mode: 'cannot', reason: '실행 중인 배포만 공개할 수 있습니다', canPublish: false, canEdit: false, canUnpublish: false,
    })
  }
})

test('publishCardState: not published + running -> form', () => {
  assert.deepEqual(publishCardState({ deployStatus: 'running', mine: MINE_OFF, signedIn: true }), {
    mode: 'form', reason: '', canPublish: true, canEdit: false, canUnpublish: false,
  })
})

test('publishCardState: published keeps edit and unpublish whatever the deploy status', () => {
  for (const deployStatus of ['running', 'stopped', 'failed', 'needs_input']) {
    assert.deepEqual(publishCardState({ deployStatus, mine: MINE_ON, signedIn: true }), {
      mode: 'published', reason: '', canPublish: false, canEdit: true, canUnpublish: true,
    })
  }
})

test('publishCardState: hidden by reports locks everything', () => {
  for (const deployStatus of ['running', 'stopped']) {
    assert.deepEqual(publishCardState({ deployStatus, mine: { ...MINE_ON, hidden: true }, signedIn: true }), {
      mode: 'hidden', reason: '신고로 숨겨졌습니다. 공개 설정을 바꿀 수 없습니다', canPublish: false, canEdit: false, canUnpublish: false,
    })
  }
})

test('publishCardState: mine must be an object', () => {
  assert.equal(publishCardState({ deployStatus: 'running', mine: 'x', signedIn: true }).mode, 'loading')
})

test('unpublishConfirmText: always says hidden feedback goes too, the number is only the visible count', () => {
  assert.equal(unpublishConfirmText(2), '공개를 끄면 갤러리 목록에서 사라지고, 달린 의견(보이는 의견 2개, 숨긴 의견 포함)과 신고도 함께 지워집니다. 다시 켜면 처음부터 시작합니다.')
  assert.equal(unpublishConfirmText(0), '공개를 끄면 갤러리 목록에서 사라지고, 달린 의견(숨긴 의견 포함)과 신고도 함께 지워집니다. 다시 켜면 처음부터 시작합니다.')
  for (const bad of [undefined, null, -1, 1.5, '3', NaN]) assert.equal(unpublishConfirmText(bad), unpublishConfirmText(0))
  assert.ok(unpublishConfirmText(5).includes('숨긴 의견 포함'))
})

test('hideConfirmText: says the owner cannot undo it, and who still sees the hidden feedback', () => {
  assert.equal(HIDE_CONFIRM_TITLE, '이 의견을 숨길까요?')
  const text = hideConfirmText()
  assert.ok(text.includes('직접 되돌릴 수 없습니다'))
  assert.ok(text.includes('작성자와 서비스 주인'))
})

test('publishFormChanged: compares trimmed text with the published values', () => {
  assert.equal(publishFormChanged(MINE_ON, { title: '제목', description: '소개' }), false)
  assert.equal(publishFormChanged(MINE_ON, { title: '  제목 ', description: '소개\n' }), false)
  assert.equal(publishFormChanged(MINE_ON, { title: '새 제목', description: '소개' }), true)
  assert.equal(publishFormChanged(MINE_ON, { title: '제목', description: '다른 소개' }), true)
  assert.equal(publishFormChanged(null, { title: 'a', description: 'b' }), true)
  assert.equal(publishFormChanged(MINE_OFF, { title: '', description: '' }), false)
})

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

test('prefillToForm: empty and non-string become empty, long values are cut to the limits', () => {
  assert.deepEqual(prefillToForm({ title: '  제목 ', description: '' }), { title: '제목', description: '' })
  assert.deepEqual(prefillToForm(null), { title: '', description: '' })
  assert.deepEqual(prefillToForm({ title: 5, description: undefined }), { title: '', description: '' })
  const long = prefillToForm({ title: '가'.repeat(100), description: '나'.repeat(500) })
  assert.equal([...long.title].length, 60)
  assert.equal([...long.description].length, 200)
})

test('shouldApplyPrefill: only while the form is untouched', () => {
  assert.equal(shouldApplyPrefill({ title: '', description: ' ' }), true)
  assert.equal(shouldApplyPrefill({ title: '내 글', description: '' }), false)
  assert.equal(shouldApplyPrefill({ title: '', description: '내 글' }), false)
})

test('screenshotSrc: only same-server relative screenshot paths', () => {
  assert.equal(screenshotSrc('/api/gallery/3/screenshot?v=17'), '/api/gallery/3/screenshot?v=17')
  assert.equal(screenshotSrc('/api/gallery/3/screenshot'), '/api/gallery/3/screenshot')
  assert.equal(screenshotSrc('https://evil.example/x.png'), null)
  assert.equal(screenshotSrc('javascript:alert(1)'), null)
  assert.equal(screenshotSrc('//evil.example/api/gallery/3/screenshot'), null)
  assert.equal(screenshotSrc(null), null)
  assert.equal(screenshotSrc(''), null)
})

test('validateScreenshotFile: type and size checks in Korean', () => {
  assert.equal(validateScreenshotFile({ type: 'image/png', size: 1000 }), null)
  assert.equal(validateScreenshotFile({ type: 'image/webp', size: 1024 * 1024 }), null)
  assert.match(validateScreenshotFile({ type: 'image/gif', size: 10 }), /PNG/)
  assert.match(validateScreenshotFile({ type: 'image/png', size: 1024 * 1024 + 1 }), /1MB/)
  assert.match(validateScreenshotFile({ type: 'image/png', size: 0 }), /비어/)
  assert.match(validateScreenshotFile(undefined), /골라/)
})

test('screenshotErrorText: maps 400/413/403/409, others fall back', () => {
  assert.match(screenshotErrorText({ status: 400 }), /이미지 파일이 아닙니다/)
  assert.match(screenshotErrorText({ status: 413 }), /너무 큽니다/)
  assert.match(screenshotErrorText({ status: 403 }), /내 서비스가 아니라서/)
  assert.match(screenshotErrorText({ status: 409 }), /숨겨진/)
  assert.equal(screenshotErrorText({ status: 0 }), NETWORK_ERROR_TEXT)
})

test('shouldPollScreenshot: public, no image yet, tries left', () => {
  const shot = '/api/gallery/1/screenshot?v=1'
  assert.equal(shouldPollScreenshot({ is_public: true, screenshot_url: null }, 0), true)
  assert.equal(shouldPollScreenshot({ is_public: true, screenshot_url: null }, 10), false)
  assert.equal(shouldPollScreenshot({ is_public: true, screenshot_url: shot }, 1), false)
  assert.equal(shouldPollScreenshot({ is_public: true, hidden: true, screenshot_url: null }, 1), false)
  assert.equal(shouldPollScreenshot(null, 0), false)
})

test('galleryApi.screenshotUpload: sends raw file with its content type', async () => {
  const calls = []
  const realFetch = globalThis.fetch
  globalThis.fetch = async (path, init) => { calls.push({ path, init }); return new Response('{}', { status: 200 }) }
  try {
    const file = new Blob(['x'], { type: 'image/png' })
    await galleryApi.screenshotUpload(7, file)
    assert.equal(calls[0].path, '/api/gallery/7/screenshot')
    assert.equal(calls[0].init.method, 'PUT')
    assert.equal(calls[0].init.body, file)
    assert.equal(calls[0].init.headers['Content-Type'], 'image/png')
  } finally {
    globalThis.fetch = realFetch
  }
})

const social = await import('../../features/gallery/ui/logic.js')

test('listQuery: default sort and empty search are omitted, values are clipped and encoded', () => {
  assert.equal(social.listQuery({}), '')
  assert.equal(social.listQuery({ sort: 'latest', q: '  ' }), '')
  assert.equal(social.listQuery({ sort: 'likes' }), 'sort=likes')
  assert.equal(social.listQuery({ sort: 'bad' }), '')
  assert.equal(social.listQuery({ after: 5, q: ' 날씨 앱 ' }), 'after=5&q=%EB%82%A0%EC%94%A8+%EC%95%B1')
  assert.equal(social.listQuery({ sort: 'views', offset: 20, q: 'a&b=c' }), 'sort=views&q=a%26b%3Dc&offset=20')
  assert.equal(social.listQuery({ offset: 0 }), '')
  assert.equal(new URLSearchParams(social.listQuery({ q: 'x'.repeat(100) })).get('q').length, 60)
})

test('nextPage: latest pages by after, likes/views by offset', () => {
  const cards = [{ g_l_id: 9 }, { g_l_id: 4 }]
  assert.deepEqual(social.nextPage(cards, 'latest'), { after: 4 })
  assert.deepEqual(social.nextPage(cards, undefined), { after: 4 })
  assert.deepEqual(social.nextPage(cards, 'likes'), { offset: 2 })
  assert.deepEqual(social.nextPage(cards, 'views'), { offset: 2 })
  assert.equal(social.nextPage([], 'likes'), null)
  assert.equal(social.nextPage(null, 'latest'), null)
})

test('search and sort helpers', () => {
  assert.equal(social.normalizeSort('likes'), 'likes')
  assert.equal(social.normalizeSort('x'), 'latest')
  assert.equal(social.clipSearch('가'.repeat(70)).length, 60)
  assert.equal(social.clipSearch(null), '')
  assert.equal(social.emptyListText('abc'), '검색 결과가 없습니다.')
  assert.equal(social.emptyListText(''), '아직 공개된 서비스가 없습니다.')
})

test('card social text: nick, counts, published date', () => {
  assert.equal(social.authorText(' 익명-ab12c '), '익명-ab12c')
  assert.equal(social.authorText(''), '익명')
  assert.equal(social.authorText(undefined), '익명')
  assert.equal(social.likeCountText(4), '좋아요 4')
  assert.equal(social.likeCountText(-1), '좋아요 0')
  assert.equal(social.viewCountText(31), '접속 31')
  assert.equal(social.viewCountText('x'), '접속 0')
  assert.match(social.publishedText('2026-12-12T09:00:00Z'), /^\d+월 \d+일 게시$/)
  assert.equal(social.publishedText(null), '')
})

test('like: optimistic toggle, server result wins, own post and signed-out cannot like', () => {
  const off = { g_l_id: 1, liked_by_me: false, like_count: 2 }
  const on = { g_l_id: 1, liked_by_me: true, like_count: 3 }
  assert.deepEqual(social.optimisticLike(off), on)
  assert.deepEqual(social.optimisticLike(on), off)
  assert.equal(social.optimisticLike({ liked_by_me: true, like_count: 0 }).like_count, 0)
  assert.deepEqual(social.applyLikeResult(on, { liked: true, like_count: 5 }), { ...on, like_count: 5 })
  assert.equal(social.applyLikeResult(on, { liked: 'x' }), on)
  assert.equal(social.applyLikeResult(on, null), on)
  assert.equal(social.canLike(off, true), true)
  assert.equal(social.canLike({ ...off, is_owner: true }, true), false)
  assert.equal(social.canLike(off, false), false)
  assert.deepEqual(social.replaceCard([off, { g_l_id: 2 }], on), [on, { g_l_id: 2 }])
  assert.equal(social.likeErrorText({ status: 409 }), '내 서비스에는 좋아요를 누를 수 없습니다')
  assert.match(social.likeErrorText({ status: 404 }), /가려진/)
  assert.match(social.likeErrorText({ status: 401 }), /로그인/)
  assert.equal(social.likeErrorText({ status: 0 }), NETWORK_ERROR_TEXT)
})

test('recapture: error texts and polling decisions', () => {
  assert.equal(social.recaptureErrorText({ status: 429, message: '화면 다시 찍기는 1분에 한 번만 할 수 있습니다. 42초 뒤에 다시 시도해 주세요' }), '요청이 너무 많습니다. 42초 뒤에 다시 시도해 주세요')
  assert.equal(social.recaptureErrorText({ status: 409, message: '이 서버는 자동 화면 찍기가 꺼져 있습니다. 화면을 직접 올려 주세요' }), '이 서버는 자동 화면 찍기가 꺼져 있습니다. 화면을 직접 올려 주세요')
  assert.match(social.recaptureErrorText({ status: 409, message: '요청 실패 (409)' }), /직접 올려/)
  assert.match(social.recaptureErrorText({ status: 403 }), /주인/)
  assert.equal(social.recaptureErrorText({ status: 0 }), NETWORK_ERROR_TEXT)
  const a = '/api/gallery/3/screenshot?v=1'
  const b = '/api/gallery/3/screenshot?v=2'
  assert.equal(social.screenshotChanged(a, b), true)
  assert.equal(social.screenshotChanged(a, a), false)
  assert.equal(social.screenshotChanged(null, b), true)
  assert.equal(social.screenshotChanged(a, null), false)
  assert.equal(social.screenshotChanged(a, 'javascript:1'), false)
  assert.equal(social.shouldPollRecapture(a, a, 0), true)
  assert.equal(social.shouldPollRecapture(a, a, 10), false)
  assert.equal(social.shouldPollRecapture(a, b, 0), false)
})

test('canOwnerEdit: needs signed in and owner_deploy_id', () => {
  assert.equal(social.canOwnerEdit({ owner_deploy_id: 7 }, true), true)
  assert.equal(social.canOwnerEdit({ owner_deploy_id: 7 }, false), false)
  assert.equal(social.canOwnerEdit({ owner_deploy_id: null }, true), false)
  assert.equal(social.canOwnerEdit(null, true), false)
})

test('galleryApi: sort, search, offset, like and recapture paths', async () => {
  const calls = await withFetch(async () => {
    await galleryApi.list(undefined, { sort: 'likes', q: '앱' })
    await galleryApi.list(undefined, { sort: 'views', offset: 20 })
    await galleryApi.list(5, { sort: 'latest', q: 'a b' })
    await galleryApi.like(3)
    await galleryApi.recapture(3)
  })
  assert.deepEqual(calls.map((c) => [c.init.method || 'GET', c.path]), [
    ['GET', '/api/gallery?sort=likes&q=%EC%95%B1'],
    ['GET', '/api/gallery?sort=views&offset=20'],
    ['GET', '/api/gallery?after=5&q=a+b'],
    ['POST', '/api/gallery/3/like'],
    ['POST', '/api/gallery/3/recapture'],
  ])
  await assert.rejects(() => galleryApi.like('x'), /번호/)
})

test('scope and filters: allowed values only, login-only tabs fall back to all', () => {
  assert.equal(social.normalizeScope('mine', true), 'mine')
  assert.equal(social.normalizeScope('liked', true), 'liked')
  assert.equal(social.normalizeScope('mine', false), 'all')
  assert.equal(social.normalizeScope('all', false), 'all')
  assert.equal(social.normalizeScope('x'), 'all')
  assert.equal(social.normalizeLanguage('python'), 'python')
  assert.equal(social.normalizeLanguage('cobol'), '')
  assert.equal(social.normalizeState('stopped'), 'stopped')
  assert.equal(social.normalizeState('weird'), '')
  assert.equal(social.scopeFromSearch('?scope=mine'), 'mine')
  assert.equal(social.scopeFromSearch('?scope=zzz'), 'all')
  assert.equal(social.scopeFromSearch(undefined), 'all')
})

test('listQuery: scope/language/state go together with sort, q and paging, defaults are omitted', () => {
  assert.equal(social.listQuery({}), '')
  assert.equal(social.listQuery({ scope: 'all', language: '', state: '' }), '')
  const params = new URLSearchParams(social.listQuery({ scope: 'mine', language: 'go', state: 'running', sort: 'likes', q: ' abc ', offset: 20 }))
  assert.equal(params.get('scope'), 'mine')
  assert.equal(params.get('language'), 'go')
  assert.equal(params.get('state'), 'running')
  assert.equal(params.get('sort'), 'likes')
  assert.equal(params.get('q'), 'abc')
  assert.equal(params.get('offset'), '20')
  assert.equal(social.listQuery({ scope: 'bad', language: 'bad', state: 'bad' }), '')
})

test('emptyListText: per tab, filters and search are not errors', () => {
  assert.match(social.emptyListText('', { scope: 'mine' }), /공개한 서비스가 없습니다/)
  assert.match(social.emptyListText('', { scope: 'liked' }), /좋아요한 서비스가 없습니다/)
  assert.equal(social.emptyListText('', { scope: 'liked', language: 'go' }), '조건에 맞는 서비스가 없습니다.')
  assert.equal(social.emptyListText('x', { scope: 'mine' }), '검색 결과가 없습니다.')
  assert.equal(social.emptyListText('', {}), '아직 공개된 서비스가 없습니다.')
})

test('hidden badge only in the mine tab', () => {
  assert.equal(social.isHiddenCard({ hidden: true }, 'mine'), true)
  assert.equal(social.isHiddenCard({ hidden: true }, 'all'), false)
  assert.equal(social.isHiddenCard({ hidden: false }, 'mine'), false)
  assert.equal(social.isHiddenCard(null, 'mine'), false)
})

test('listingUrl: absolute /gallery/{id}, rejects bad origin or id', () => {
  assert.equal(social.listingUrl('https://wizard.example.com', 7), 'https://wizard.example.com/gallery/7')
  assert.equal(social.listingUrl('http://localhost:5173/', '12'), 'http://localhost:5173/gallery/12')
  assert.equal(social.listingUrl('https://a.com', 'abc'), null)
  assert.equal(social.listingUrl('javascript:alert(1)', 1), null)
  assert.equal(social.listingUrl(undefined, 1), null)
})

test('stats text and response reading', () => {
  assert.equal(social.statsTotalText({ listings: 2, like_count: 5, view_count: 30, feedback_count: 1 }), '공개 글 2개 · 좋아요 5 · 접속 30 · 의견 1')
  assert.equal(social.statsTotalText(null), '공개 글 0개 · 좋아요 0 · 접속 0 · 의견 0')
  assert.equal(social.statsRowText({ like_count: 3, view_count: 'x', feedback_count: 2 }), '좋아요 3 · 접속 0 · 의견 2')
  const read = social.readStats({ items: [{ g_l_id: 3, title: 't' }, { g_l_id: 'x' }], total: { listings: 1 } })
  assert.equal(read.items.length, 1)
  assert.deepEqual(social.readStats(null), { items: [], total: {} })
})

test('galleryApi.list sends scope/language/state and stats hits the me endpoint', async () => {
  const urls = []
  const original = globalThis.fetch
  globalThis.fetch = async (url) => { urls.push(url); return { ok: true, status: 200, json: async () => [] } }
  try {
    await galleryApi.list(undefined, { scope: 'liked', language: 'python', state: 'stopped' })
    await galleryApi.stats()
  } finally {
    globalThis.fetch = original
  }
  assert.equal(urls[0], '/api/gallery?scope=liked&language=python&state=stopped')
  assert.equal(urls[1], '/api/me/gallery/stats')
})
