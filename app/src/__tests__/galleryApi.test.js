import { galleryApi, meDataApi } from '../gallery/api'

const okResponse = (data, status = 200) => ({ ok: status >= 200 && status < 300, status, json: async () => data })

beforeEach(() => {
  global.fetch = jest.fn().mockResolvedValue(okResponse({ ok: true }))
})

// 보낸 요청들의 [메서드, 주소(기본 주소 뗌), 본문]
const view = () => global.fetch.mock.calls.map(([url, init]) => [init.method || 'GET', url.replace('http://localhost:8081', ''), init.body])

describe('galleryApi (features/gallery/ui/api.js 와 같은 주소·메서드·본문)', () => {
  test('경로·메서드·본문', async () => {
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
    expect(view()).toEqual([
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

  test('잘못된 번호는 요청을 보내지 않고 던진다', async () => {
    for (const run of [
      () => galleryApi.detail('abc'),
      () => galleryApi.detail(0),
      () => galleryApi.detail('3/../x'),
      () => galleryApi.list(-1),
      () => galleryApi.mine(null),
      () => galleryApi.feedbackHide(2147483648),
    ]) await expect(run()).rejects.toThrow(/번호/)
    expect(global.fetch).not.toHaveBeenCalled()
  })
})

describe('galleryApi 검색·정렬·좋아요·다시 찍기·별명', () => {
  test('경로·메서드', async () => {
    const { nickApi } = require('../gallery/api')
    await galleryApi.list(undefined, { sort: 'likes', q: '앱' })
    await galleryApi.list(undefined, { sort: 'views', offset: 20 })
    await galleryApi.list(5, { sort: 'latest', q: 'a b' })
    await galleryApi.like(3)
    await galleryApi.recapture(3)
    await nickApi.get()
    await nickApi.put(null)
    await nickApi.put('별명')
    expect(view()).toEqual([
      ['GET', '/api/gallery?sort=likes&q=%EC%95%B1', undefined],
      ['GET', '/api/gallery?sort=views&offset=20', undefined],
      ['GET', '/api/gallery?after=5&q=a+b', undefined],
      ['POST', '/api/gallery/3/like', undefined],
      ['POST', '/api/gallery/3/recapture', undefined],
      ['GET', '/api/me/nick', undefined],
      ['PUT', '/api/me/nick', JSON.stringify({ nick: null })],
      ['PUT', '/api/me/nick', JSON.stringify({ nick: '별명' })],
    ])
  })

  test('번호가 이상하면 요청하지 않는다', async () => {
    global.fetch.mockClear()
    await expect(galleryApi.like('x')).rejects.toThrow(/번호/)
    expect(global.fetch).not.toHaveBeenCalled()
  })
})

describe('탭·필터·통계·내 데이터 호출', () => {
  test('list 는 scope/language/state 를 보내고, 통계·내보내기·기기는 me 주소', async () => {
    await galleryApi.list(undefined, { scope: 'liked', language: 'python', state: 'stopped' })
    await galleryApi.stats()
    await meDataApi.exportData()
    await meDataApi.listSessions()
    await meDataApi.deleteSession('a/b')
    expect(view().map(([method, url]) => [method, url])).toEqual([
      ['GET', '/api/gallery?scope=liked&language=python&state=stopped'],
      ['GET', '/api/me/gallery/stats'],
      ['GET', '/api/me/export'],
      ['GET', '/api/me/sessions'],
      ['DELETE', '/api/me/sessions/a%2Fb'],
    ])
  })
})
