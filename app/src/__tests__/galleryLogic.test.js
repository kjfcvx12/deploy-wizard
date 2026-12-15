import {
  stateLabel, canOpen, kindLabel, validateFeedback, validatePublish, canWrite, errorText,
  nextCursor, canLoadMore, mergeCards, feedbackCountText, validateReportReason, canReportFeedback, canReportListing,
  canHideFeedback, canReplyFeedback, stateBadgeClass, listingPath, isValidId, reportedText, middleBoxMax, MIDDLE_MIN, GROUP_GAP,
  prefillToForm, shouldApplyPrefill, screenshotUri, shouldPollScreenshot,
  publishCardState, unpublishConfirmText, publishFormChanged, showsPublishCard, hideConfirmText, HIDE_CONFIRM_TITLE,
} from '../gallery/logic'
import * as g from '../gallery/logic'

// 웹 tests/web/galleryLogic.test.js 와 같은 경우·같은 기대값 (앱 쪽 같은 의미의 함수)
describe('갤러리 logic (웹 features/gallery/ui/logic.js 와 같은 의미)', () => {
  test('stateLabel: 세 상태는 한국어, 모르는 값은 확인 중', () => {
    expect(stateLabel('running')).toBe('운영 중')
    expect(stateLabel('stopped')).toBe('멈춤')
    expect(stateLabel('unresponsive')).toBe('응답 없음')
    expect(stateLabel('weird')).toBe('확인 중')
    expect(stateLabel(undefined)).toBe('확인 중')
  })

  test('canOpen: 운영 중 + https 주소만', () => {
    expect(canOpen({ url: 'https://a.example.com', state: 'running' })).toBe(true)
    expect(canOpen({ url: 'https://a.example.com', state: 'stopped' })).toBe(false)
    expect(canOpen({ url: 'https://a.example.com', state: 'unresponsive' })).toBe(false)
    expect(canOpen({ url: null, state: 'running' })).toBe(false)
    expect(canOpen({ url: '', state: 'running' })).toBe(false)
    expect(canOpen({ url: 'javascript:alert(1)', state: 'running' })).toBe(false)
    expect(canOpen({ url: 'http://a.example.com', state: 'running' })).toBe(false)
    expect(canOpen(null)).toBe(false)
    expect(canOpen(undefined)).toBe(false)
  })

  test('kindLabel', () => {
    expect(kindLabel('comment')).toBe('댓글')
    expect(kindLabel('suggestion')).toBe('개선 제안')
    expect(kindLabel('x')).toBe('의견')
  })

  test('validateFeedback: 빈 글·공백뿐·500 ok·501 초과·잘못된 종류', () => {
    expect(validateFeedback({ kind: 'comment', body: '좋아요' })).toBeNull()
    expect(validateFeedback({ kind: 'suggestion', body: 'a'.repeat(500) })).toBeNull()
    expect(validateFeedback({ kind: 'comment', body: '' })).toBe('내용을 적어 주세요')
    expect(validateFeedback({ kind: 'comment', body: '   \n\t ' })).toBe('내용을 적어 주세요')
    expect(validateFeedback({ kind: 'comment', body: undefined })).toBe('내용을 적어 주세요')
    expect(validateFeedback({ kind: 'comment', body: 'a'.repeat(501) })).toBe('내용은 500자까지 적을 수 있습니다')
    expect(validateFeedback({ kind: 'comment', body: '  ' + 'a'.repeat(500) + '  ' })).toBeNull()
    expect(validateFeedback({ kind: 'comment', body: '가'.repeat(500) })).toBeNull()
    expect(validateFeedback({ kind: 'shout', body: 'x' })).toBe('종류를 골라 주세요')
    expect(validateFeedback({ body: 'x' })).toBe('종류를 골라 주세요')
  })

  test('validatePublish: 제목 60자, 소개 200자, 공백뿐은 빈 글', () => {
    expect(validatePublish({ title: '내 서비스', description: '소개' })).toBeNull()
    expect(validatePublish({ title: 'a'.repeat(60), description: 'b'.repeat(200) })).toBeNull()
    expect(validatePublish({ title: 'a'.repeat(61), description: 'x' })).toBe('제목은 60자까지 적을 수 있습니다')
    expect(validatePublish({ title: 'x', description: 'b'.repeat(201) })).toBe('소개는 200자까지 적을 수 있습니다')
    expect(validatePublish({ title: '  ', description: 'x' })).toBe('제목을 적어 주세요')
    expect(validatePublish({ title: 'x', description: '   ' })).toBe('소개를 적어 주세요')
    expect(validatePublish({})).toBe('제목을 적어 주세요')
    expect(validatePublish({ title: 5, description: 'x' })).toBe('제목을 적어 주세요')
  })

  test('canWrite: 로그인한 사람만', () => {
    expect(canWrite({ signedIn: true })).toBe(true)
    expect(canWrite({ signedIn: false })).toBe(false)
    expect(canWrite({})).toBe(false)
    expect(canWrite(undefined)).toBe(false)
  })

  test('errorText: 429 남은 초 안내, 연결 실패, 서버 문구, 기본 문구', () => {
    const e429 = Object.assign(new Error('요청이 너무 많습니다. 42초 뒤에 다시 시도해 주세요'), { status: 429 })
    expect(errorText(e429)).toMatch(/42초/)
    const own = Object.assign(new Error('너무 빨리 쓰고 있습니다. 7초 뒤에 다시 시도해 주세요'), { status: 429 })
    expect(errorText(own)).toMatch(/7초/)
    expect(errorText(Object.assign(new Error('요청 실패 (429)'), { status: 429 }))).toMatch(/잠시 뒤/)
    expect(errorText(Object.assign(new Error('x'), { status: 0 }))).toBe('서버에 연결할 수 없습니다')
    expect(errorText(Object.assign(new Error('공개된 서비스가 없습니다'), { status: 404 }))).toBe('공개된 서비스가 없습니다')
    expect(errorText(Object.assign(new Error('요청 실패 (500)'), { status: 500 }))).toBe('처리하지 못했습니다. 잠시 뒤 다시 시도해 주세요')
    expect(errorText(null)).toBe('처리하지 못했습니다. 잠시 뒤 다시 시도해 주세요')
  })

  test('nextCursor: 마지막 카드의 g_l_id, 없으면 null', () => {
    expect(nextCursor([{ g_l_id: 9 }, { g_l_id: 5 }])).toBe(5)
    expect(nextCursor([])).toBeNull()
    expect(nextCursor(null)).toBeNull()
    expect(nextCursor([{ g_l_id: 'x' }])).toBeNull()
  })

  test('canLoadMore: 한 쪽(20장)을 꽉 채워 받았을 때만', () => {
    expect(canLoadMore(Array.from({ length: 20 }, (_, i) => ({ g_l_id: 100 - i })))).toBe(true)
    expect(canLoadMore(Array.from({ length: 19 }, (_, i) => ({ g_l_id: 100 - i })))).toBe(false)
    expect(canLoadMore([])).toBe(false)
    expect(canLoadMore(null)).toBe(false)
  })

  test('mergeCards: 새 카드를 붙이고 중복은 건너뛰며 순서를 지킨다', () => {
    const a = [{ g_l_id: 9 }, { g_l_id: 8 }]
    const b = [{ g_l_id: 8 }, { g_l_id: 7 }]
    expect(mergeCards(a, b).map((c) => c.g_l_id)).toEqual([9, 8, 7])
    expect(mergeCards(null, b).map((c) => c.g_l_id)).toEqual([8, 7])
    expect(mergeCards(a, null).map((c) => c.g_l_id)).toEqual([9, 8])
  })

  test('feedbackCountText', () => {
    expect(feedbackCountText(0)).toBe('의견 없음')
    expect(feedbackCountText(3)).toBe('의견 3개')
    expect(feedbackCountText(undefined)).toBe('의견 없음')
    expect(feedbackCountText(-2)).toBe('의견 없음')
  })

  test('validateReportReason: 빈 글 ok, 200자 ok, 201자 초과', () => {
    expect(validateReportReason('')).toBeNull()
    expect(validateReportReason('   ')).toBeNull()
    expect(validateReportReason(undefined)).toBeNull()
    expect(validateReportReason('가'.repeat(200))).toBeNull()
    expect(validateReportReason('  ' + 'a'.repeat(200) + '  ')).toBeNull()
    expect(validateReportReason('a'.repeat(201))).toBe('사유는 200자까지 적을 수 있습니다')
  })

  test('canReportFeedback: 로그인했고 내 글이 아니며 숨겨지지 않은 의견', () => {
    expect(canReportFeedback({ mine: false, hidden: false }, true)).toBe(true)
    expect(canReportFeedback({ mine: true, hidden: false }, true)).toBe(false)
    expect(canReportFeedback({ mine: false, hidden: true }, true)).toBe(false)
    expect(canReportFeedback({ mine: false, hidden: false }, false)).toBe(false)
    expect(canReportFeedback(null, true)).toBe(false)
  })

  test('canReportListing: 로그인했고 주인이 아닐 때', () => {
    expect(canReportListing({ is_owner: false }, true)).toBe(true)
    expect(canReportListing({ is_owner: true }, true)).toBe(false)
    expect(canReportListing({ is_owner: false }, false)).toBe(false)
    expect(canReportListing(null, true)).toBe(false)
  })

  test('canHideFeedback: 로그인한 주인만, 숨기지 않은 의견만', () => {
    expect(canHideFeedback({ hidden: false }, { is_owner: true }, true)).toBe(true)
    expect(canHideFeedback({ hidden: false }, { is_owner: true }, false)).toBe(false)
    expect(canHideFeedback({ hidden: false }, { is_owner: true })).toBe(false)
    expect(canHideFeedback({ hidden: true }, { is_owner: true }, true)).toBe(false)
    expect(canHideFeedback({ hidden: false }, { is_owner: false }, true)).toBe(false)
    expect(canHideFeedback({ hidden: false }, null, true)).toBe(false)
  })

  test('canReplyFeedback: 로그인한 주인만, 숨기지 않은 맨 위 의견만', () => {
    expect(canReplyFeedback({ hidden: false }, { is_owner: true }, true, true)).toBe(true)
    expect(canReplyFeedback({ hidden: false }, { is_owner: true }, true, false)).toBe(false)
    expect(canReplyFeedback({ hidden: false }, { is_owner: true }, true)).toBe(false)
    expect(canReplyFeedback({ hidden: false }, { is_owner: true }, false, true)).toBe(false)
    expect(canReplyFeedback({ hidden: true }, { is_owner: true }, true, true)).toBe(false)
    expect(canReplyFeedback({ hidden: false }, { is_owner: false }, true, true)).toBe(false)
  })

  test('stateBadgeClass: 운영 중 ok, 응답 없음 err, 나머지 중립', () => {
    expect(stateBadgeClass('running')).toBe('ok')
    expect(stateBadgeClass('unresponsive')).toBe('err')
    expect(stateBadgeClass('stopped')).toBe('')
    expect(stateBadgeClass('weird')).toBe('')
  })

  test('listingPath: 올바른 번호는 상세 경로, 아니면 목록', () => {
    expect(listingPath({ g_l_id: 12 })).toBe('/gallery/12')
    expect(listingPath({ g_l_id: 'x/../y' })).toBe('/gallery')
    expect(listingPath(null)).toBe('/gallery')
  })

  test('isValidId: 양의 정수 문자열(2147483647 이하)만', () => {
    for (const ok of ['1', '12', '2147483647']) expect(isValidId(ok)).toBe(true)
    for (const bad of ['0', '-1', '01', 'abc', '3/../x', '2147483648', '', ' 3', 12, null, undefined]) expect(isValidId(bad)).toBe(false)
  })

  test('reportedText: 처음 신고와 이미 신고한 항목', () => {
    expect(reportedText(true)).toBe('신고했습니다. 여러 사람이 신고하면 자동으로 가려집니다.')
    expect(reportedText(false)).toBe('이미 신고한 항목입니다.')
  })
})

describe('showLoginButton (글쓰기 자리의 로그인 버튼)', () => {
  test('로그아웃 + 서버가 로그인을 열었을 때만', () => {
    const { showLoginButton } = require('../gallery/logic')
    expect(showLoginButton({ config: { login_available: true }, status: 'signed_out' })).toBe(true)
    expect(showLoginButton({ config: { login_available: false }, status: 'signed_out' })).toBe(false)
    expect(showLoginButton({ config: { login_available: true }, status: 'signed_in' })).toBe(false)
    expect(showLoginButton({ config: { login_available: true }, status: 'unknown' })).toBe(false)
    expect(showLoginButton({ config: null, status: 'signed_out' })).toBe(false)
    expect(showLoginButton()).toBe(false)
  })
})

describe('middleBoxMax (의견 상자 높이 계산)', () => {
  // 한 화면 맞춤 계산 - 위 194 + 아래 234 (입력칸 3줄 상한) + 간격 24
  const blocks = { topH: 194, bottomH: 234 }

  test('360x740 (안쪽 676) 에서 로그인한 상세도 의견 상자가 바닥(120) 이상이라 바깥 스크롤이 없다', () => {
    expect(GROUP_GAP).toBe(12)
    expect(middleBoxMax({ available: 676, ...blocks })).toBe(224)
    expect(middleBoxMax({ available: 676, ...blocks })).toBeGreaterThanOrEqual(MIDDLE_MIN)
  })

  test('390x844 (안쪽 780) 은 328', () => {
    expect(middleBoxMax({ available: 780, ...blocks })).toBe(328)
  })

  test('오류 안내 한 줄(약 56)이 더 붙어도 360x740 에서 바닥 이상', () => {
    expect(middleBoxMax({ available: 676, topH: 194 + 56, bottomH: 234 })).toBe(168)
  })

  test('너무 좁으면 바닥(120)에서 멈춘다 (이때만 바깥 틀이 스크롤을 받는다)', () => {
    expect(MIDDLE_MIN).toBe(120)
    expect(middleBoxMax({ available: 400, ...blocks })).toBe(120)
  })

  test('측정이 하나라도 없으면 제한하지 않는다', () => {
    expect(middleBoxMax({ available: null, ...blocks })).toBeUndefined()
    expect(middleBoxMax({ available: 676, topH: null, bottomH: 234 })).toBeUndefined()
    expect(middleBoxMax({ available: 676, topH: 194, bottomH: undefined })).toBeUndefined()
    expect(middleBoxMax()).toBeUndefined()
  })
})

// 공개 카드 순수 함수 - 웹 tests/web/galleryLogic.test.js 의 같은 경우·같은 기대값
const MINE_OFF = { is_public: false, g_l_id: null, title: null, description: null, state: null, feedback_count: 0, hidden: false }
const MINE_ON = { is_public: true, g_l_id: 3, title: '제목', description: '소개', state: 'running', feedback_count: 2, hidden: false }

describe('공개 카드 logic (웹 publishCardState 등과 같은 의미)', () => {
  test('publishCardState: 로그인하지 않으면 login (서버를 부르지 않는다)', () => {
    for (const signedIn of [false, undefined, null, 'yes']) {
      expect(publishCardState({ deployStatus: 'running', mine: null, signedIn })).toEqual({
        mode: 'login', reason: '로그인하면 공개할 수 있습니다', canPublish: false, canEdit: false, canUnpublish: false,
      })
    }
    expect(publishCardState({ deployStatus: 'running', mine: MINE_ON, signedIn: false }).mode).toBe('login')
    expect(publishCardState().mode).toBe('login')
  })

  test('publishCardState: 로그인했지만 mine 이 아직 없으면 loading', () => {
    expect(publishCardState({ deployStatus: 'running', mine: null, signedIn: true })).toEqual({
      mode: 'loading', reason: '', canPublish: false, canEdit: false, canUnpublish: false,
    })
    expect(publishCardState({ deployStatus: 'running', mine: undefined, signedIn: true }).mode).toBe('loading')
  })

  test('publishCardState: 공개 전 + 실행 중이 아니면 cannot 과 한 줄 이유', () => {
    for (const deployStatus of ['stopped', 'failed', 'needs_input', 'queued', 'deploying', undefined]) {
      expect(publishCardState({ deployStatus, mine: MINE_OFF, signedIn: true })).toEqual({
        mode: 'cannot', reason: '실행 중인 배포만 공개할 수 있습니다', canPublish: false, canEdit: false, canUnpublish: false,
      })
    }
  })

  test('publishCardState: 공개 전 + 실행 중이면 form', () => {
    expect(publishCardState({ deployStatus: 'running', mine: MINE_OFF, signedIn: true })).toEqual({
      mode: 'form', reason: '', canPublish: true, canEdit: false, canUnpublish: false,
    })
  })

  test('publishCardState: 공개 중이면 배포 상태와 무관하게 수정·끄기', () => {
    for (const deployStatus of ['running', 'stopped', 'failed', 'needs_input']) {
      expect(publishCardState({ deployStatus, mine: MINE_ON, signedIn: true })).toEqual({
        mode: 'published', reason: '', canPublish: false, canEdit: true, canUnpublish: true,
      })
    }
  })

  test('publishCardState: 신고로 숨겨지면 아무것도 못 바꾼다', () => {
    for (const deployStatus of ['running', 'stopped']) {
      expect(publishCardState({ deployStatus, mine: { ...MINE_ON, hidden: true }, signedIn: true })).toEqual({
        mode: 'hidden', reason: '신고로 숨겨졌습니다. 공개 설정을 바꿀 수 없습니다', canPublish: false, canEdit: false, canUnpublish: false,
      })
    }
  })

  test('publishCardState: mine 은 객체여야 한다', () => {
    expect(publishCardState({ deployStatus: 'running', mine: 'x', signedIn: true }).mode).toBe('loading')
  })

  test('unpublishConfirmText: 숨긴 의견도 함께 지워진다고 항상 알리고, 숫자는 보이는 의견 수로만', () => {
    expect(unpublishConfirmText(2)).toBe('공개를 끄면 갤러리 목록에서 사라지고, 달린 의견(보이는 의견 2개, 숨긴 의견 포함)과 신고도 함께 지워집니다. 다시 켜면 처음부터 시작합니다.')
    expect(unpublishConfirmText(0)).toBe('공개를 끄면 갤러리 목록에서 사라지고, 달린 의견(숨긴 의견 포함)과 신고도 함께 지워집니다. 다시 켜면 처음부터 시작합니다.')
    for (const bad of [undefined, null, -1, 1.5, '3', NaN]) expect(unpublishConfirmText(bad)).toBe(unpublishConfirmText(0))
    expect(unpublishConfirmText(5)).toContain('숨긴 의견 포함')
  })

  test('hideConfirmText: 직접 되돌릴 수 없다고 알리고 누가 숨긴 의견을 보는지 밝힌다', () => {
    expect(HIDE_CONFIRM_TITLE).toBe('이 의견을 숨길까요?')
    expect(hideConfirmText()).toContain('직접 되돌릴 수 없습니다')
    expect(hideConfirmText()).toContain('작성자와 서비스 주인')
  })

  test('publishFormChanged: 앞뒤 공백을 뗀 글을 공개 중인 값과 견준다', () => {
    expect(publishFormChanged(MINE_ON, { title: '제목', description: '소개' })).toBe(false)
    expect(publishFormChanged(MINE_ON, { title: '  제목 ', description: '소개\n' })).toBe(false)
    expect(publishFormChanged(MINE_ON, { title: '새 제목', description: '소개' })).toBe(true)
    expect(publishFormChanged(MINE_ON, { title: '제목', description: '다른 소개' })).toBe(true)
    expect(publishFormChanged(null, { title: 'a', description: 'b' })).toBe(true)
    expect(publishFormChanged(MINE_OFF, { title: '', description: '' })).toBe(false)
  })

  test('showsPublishCard: 실행·멈춤·실패·입력 대기에서만 (진행 중·삭제 중은 숨김)', () => {
    for (const status of ['running', 'stopped', 'failed', 'needs_input']) expect(showsPublishCard(status)).toBe(true)
    for (const status of ['queued', 'cloning', 'analyzing', 'generating', 'building', 'pushing', 'provisioning_db', 'deploying', 'deleting', 'deleted', undefined]) {
      expect(showsPublishCard(status)).toBe(false)
    }
  })
})

describe('갤러리 초안·화면 logic (웹과 같은 경우)', () => {
  test('prefillToForm: 빈 값은 빈 글, 긴 값은 상한까지', () => {
    expect(prefillToForm({ title: '  제목 ', description: '' })).toEqual({ title: '제목', description: '' })
    expect(prefillToForm(null)).toEqual({ title: '', description: '' })
    const long = prefillToForm({ title: '가'.repeat(100), description: '나'.repeat(500) })
    expect([...long.title]).toHaveLength(60)
    expect([...long.description]).toHaveLength(200)
  })

  test('shouldApplyPrefill: 폼이 비어 있을 때만', () => {
    expect(shouldApplyPrefill({ title: '', description: ' ' })).toBe(true)
    expect(shouldApplyPrefill({ title: '내 글', description: '' })).toBe(false)
  })

  test('screenshotUri: 같은 서버 상대 경로만 base 에 붙이고 나머지는 null', () => {
    expect(screenshotUri('/api/gallery/3/screenshot?v=17', 'https://a.example/')).toBe('https://a.example/api/gallery/3/screenshot?v=17')
    expect(screenshotUri('https://evil.example/x.png', 'https://a.example')).toBeNull()
    expect(screenshotUri('javascript:alert(1)', 'https://a.example')).toBeNull()
    expect(screenshotUri(null, 'https://a.example')).toBeNull()
  })

  test('shouldPollScreenshot: 공개 중이고 화면이 없고 횟수가 남았을 때만', () => {
    expect(shouldPollScreenshot({ is_public: true, screenshot_url: null }, 0)).toBe(true)
    expect(shouldPollScreenshot({ is_public: true, screenshot_url: null }, 10)).toBe(false)
    expect(shouldPollScreenshot({ is_public: true, screenshot_url: '/api/gallery/1/screenshot?v=1' }, 1)).toBe(false)
    expect(shouldPollScreenshot({ is_public: true, hidden: true, screenshot_url: null }, 1)).toBe(false)
  })
})

// 웹 tests/web/galleryLogic.test.js 의 검색·정렬·좋아요·다시 찍기 시험과 같은 기대값
describe('갤러리 검색·정렬·좋아요·다시 찍기 (웹과 같은 의미)', () => {
  const s = require('../gallery/logic')
  const a = '/api/gallery/3/screenshot?v=1'
  const b = '/api/gallery/3/screenshot?v=2'

  test('listQuery·nextPage', () => {
    expect(s.listQuery({})).toBe('')
    expect(s.listQuery({ sort: 'likes' })).toBe('sort=likes')
    expect(s.listQuery({ sort: 'bad' })).toBe('')
    expect(s.listQuery({ after: 5, q: ' 날씨 앱 ' })).toBe('after=5&q=%EB%82%A0%EC%94%A8+%EC%95%B1')
    expect(s.listQuery({ sort: 'views', offset: 20, q: 'a&b=c' })).toBe('sort=views&q=a%26b%3Dc&offset=20')
    expect(s.clipSearch('가'.repeat(70)).length).toBe(60)
    const cards = [{ g_l_id: 9 }, { g_l_id: 4 }]
    expect(s.nextPage(cards, 'latest')).toEqual({ after: 4 })
    expect(s.nextPage(cards, 'likes')).toEqual({ offset: 2 })
    expect(s.nextPage([], 'likes')).toBeNull()
    expect(s.emptyListText('abc')).toBe('검색 결과가 없습니다.')
  })

  test('카드 글·좋아요', () => {
    expect(s.authorText('')).toBe('익명')
    expect(s.likeCountText(-1)).toBe('좋아요 0')
    expect(s.viewCountText(31)).toBe('접속 31')
    expect(s.publishedText('2026-12-12T09:00:00Z')).toMatch(/^\d+월 \d+일 게시$/)
    const off = { g_l_id: 1, liked_by_me: false, like_count: 2 }
    const on = { g_l_id: 1, liked_by_me: true, like_count: 3 }
    expect(s.optimisticLike(off)).toEqual(on)
    expect(s.optimisticLike(on)).toEqual(off)
    expect(s.applyLikeResult(on, { liked: true, like_count: 5 })).toEqual({ ...on, like_count: 5 })
    expect(s.applyLikeResult(on, null)).toBe(on)
    expect(s.canLike(off, true)).toBe(true)
    expect(s.canLike({ ...off, is_owner: true }, true)).toBe(false)
    expect(s.canLike(off, false)).toBe(false)
    expect(s.likeErrorText({ status: 409 })).toBe('내 서비스에는 좋아요를 누를 수 없습니다')
    expect(s.likeErrorText({ status: 401 })).toMatch(/로그인/)
  })

  test('다시 찍기 오류·기다림', () => {
    expect(s.recaptureErrorText({ status: 429, message: '1분에 한 번만 할 수 있습니다. 42초 뒤에 다시 시도해 주세요' })).toBe('요청이 너무 많습니다. 42초 뒤에 다시 시도해 주세요')
    expect(s.recaptureErrorText({ status: 409, message: '요청 실패 (409)' })).toMatch(/직접 올려/)
    expect(s.recaptureErrorText({ status: 403 })).toMatch(/주인/)
    expect(s.screenshotChanged(a, b)).toBe(true)
    expect(s.screenshotChanged(a, a)).toBe(false)
    expect(s.screenshotChanged(a, null)).toBe(false)
    expect(s.shouldPollRecapture(a, a, 0)).toBe(true)
    expect(s.shouldPollRecapture(a, a, 10)).toBe(false)
    expect(s.shouldPollRecapture(a, b, 0)).toBe(false)
    expect(s.canOwnerEdit({ owner_deploy_id: 7 }, true)).toBe(true)
    expect(s.canOwnerEdit({ owner_deploy_id: 7 }, false)).toBe(false)
  })
})

// 웹 tests/web/galleryLogic.test.js 의 탭·필터·링크·통계 시험과 같은 경우·같은 기대값
describe('갤러리 탭·필터·링크·통계 (웹과 같은 의미)', () => {
  test('scope/filters: 허용 값만, 로그인 필요한 탭은 로그아웃이면 전체', () => {
    expect(g.normalizeScope('mine', true)).toBe('mine')
    expect(g.normalizeScope('liked', true)).toBe('liked')
    expect(g.normalizeScope('mine', false)).toBe('all')
    expect(g.normalizeScope('x')).toBe('all')
    expect(g.normalizeLanguage('python')).toBe('python')
    expect(g.normalizeLanguage('cobol')).toBe('')
    expect(g.normalizeState('stopped')).toBe('stopped')
    expect(g.normalizeState('weird')).toBe('')
  })

  test('listQuery: 탭·필터가 정렬·검색·쪽과 함께 가고 기본값은 생략', () => {
    expect(g.listQuery({})).toBe('')
    expect(g.listQuery({ scope: 'all', language: '', state: '' })).toBe('')
    const params = new URLSearchParams(g.listQuery({ scope: 'mine', language: 'go', state: 'running', sort: 'likes', q: ' abc ', offset: 20 }))
    expect(Object.fromEntries(params)).toEqual({ scope: 'mine', language: 'go', state: 'running', sort: 'likes', q: 'abc', offset: '20' })
    expect(g.listQuery({ scope: 'bad', language: 'bad', state: 'bad' })).toBe('')
  })

  test('emptyListText: 탭마다 다르고 필터·검색은 조건 문구', () => {
    expect(g.emptyListText('', { scope: 'mine' })).toMatch(/공개한 서비스가 없습니다/)
    expect(g.emptyListText('', { scope: 'liked' })).toMatch(/좋아요한 서비스가 없습니다/)
    expect(g.emptyListText('', { scope: 'liked', language: 'go' })).toBe('조건에 맞는 서비스가 없습니다.')
    expect(g.emptyListText('x', { scope: 'mine' })).toBe('검색 결과가 없습니다.')
    expect(g.emptyListText('', {})).toBe('아직 공개된 서비스가 없습니다.')
  })

  test('isHiddenCard: 내 글 탭에서만', () => {
    expect(g.isHiddenCard({ hidden: true }, 'mine')).toBe(true)
    expect(g.isHiddenCard({ hidden: true }, 'all')).toBe(false)
    expect(g.isHiddenCard(null, 'mine')).toBe(false)
  })

  test('listingUrl: 절대 /gallery/{id}, 이상한 주소·번호는 null', () => {
    expect(g.listingUrl('https://wizard.example.com', 7)).toBe('https://wizard.example.com/gallery/7')
    expect(g.listingUrl('http://localhost:8081/', '12')).toBe('http://localhost:8081/gallery/12')
    expect(g.listingUrl('https://a.com', 'abc')).toBeNull()
    expect(g.listingUrl('javascript:alert(1)', 1)).toBeNull()
    expect(g.listingUrl(undefined, 1)).toBeNull()
  })

  test('통계 글과 응답 읽기', () => {
    expect(g.statsTotalText({ listings: 2, like_count: 5, view_count: 30, feedback_count: 1 })).toBe('공개 글 2개 · 좋아요 5 · 접속 30 · 의견 1')
    expect(g.statsTotalText(null)).toBe('공개 글 0개 · 좋아요 0 · 접속 0 · 의견 0')
    expect(g.statsRowText({ like_count: 3, view_count: 'x', feedback_count: 2 })).toBe('좋아요 3 · 접속 0 · 의견 2')
    expect(g.readStats({ items: [{ g_l_id: 3, title: 't' }, { g_l_id: 'x' }], total: { listings: 1 } }).items).toHaveLength(1)
    expect(g.readStats(null)).toEqual({ items: [], total: {} })
  })
})
