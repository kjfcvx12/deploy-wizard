import { Share } from 'react-native'
import { render, screen, fireEvent, waitFor } from '@testing-library/react-native'
import { galleryApi, meDataApi } from '../gallery/api'
import ExportRow from '../auth/ExportRow'
import GalleryStats from '../../app/gallery-stats'
import LoginDevices from '../../app/login-devices'

const mockPush = jest.fn()
jest.mock('expo-router', () => ({
  useRouter: () => ({ push: mockPush }),
  Stack: { Screen: () => null },
}))
jest.mock('../gallery/api', () => ({
  galleryApi: { stats: jest.fn() },
  meDataApi: { exportData: jest.fn(), listSessions: jest.fn(), deleteSession: jest.fn() },
  nickApi: { get: jest.fn(), put: jest.fn() },
}))

const httpError = (status, message) => Object.assign(new Error(message), { status })

beforeEach(() => {
  mockPush.mockReset()
  galleryApi.stats.mockReset()
  for (const fn of Object.values(meDataApi)) fn.mockReset()
})
afterEach(() => { jest.restoreAllMocks() })

describe('내 데이터 내려받기 줄', () => {
  test('JSON 을 받아 공유 시트로 넘기고 안내한다', async () => {
    meDataApi.exportData.mockResolvedValue({ user: { nick: '별' } })
    const share = jest.spyOn(Share, 'share').mockResolvedValue({ action: 'sharedAction' })
    await render(<ExportRow />)
    await fireEvent.press(screen.getByRole('button', { name: '내 데이터 내려받기' }))
    await waitFor(() => expect(share).toHaveBeenCalled())
    expect(share.mock.calls[0][0].message).toBe(JSON.stringify({ user: { nick: '별' } }, null, 2))
    expect(await screen.findByText('내 데이터를 공유 시트로 보냈습니다.')).toBeTruthy()
  })

  test('429 는 서버 문구 그대로, 공유를 못 쓰면 안내', async () => {
    meDataApi.exportData.mockRejectedValueOnce(httpError(429, '내 데이터 내려받기는 1분에 한 번만 할 수 있습니다. 30초 뒤에 다시 시도해 주세요'))
    await render(<ExportRow />)
    await fireEvent.press(screen.getByRole('button', { name: '내 데이터 내려받기' }))
    expect(await screen.findByText(/30초 뒤에 다시 시도/)).toBeTruthy()
    meDataApi.exportData.mockResolvedValue({})
    jest.spyOn(Share, 'share').mockRejectedValue(new Error('no'))
    await fireEvent.press(screen.getByRole('button', { name: '내 데이터 내려받기' }))
    expect(await screen.findByText(/공유를 쓸 수 없어/)).toBeTruthy()
  })
})

describe('갤러리 통계 화면', () => {
  test('합계와 글별 줄, 숨김됨, 누르면 상세', async () => {
    galleryApi.stats.mockResolvedValue({
      items: [
        { g_l_id: 4, title: '내 앱', like_count: 2, view_count: 9, feedback_count: 1, hidden: false },
        { g_l_id: 5, title: '숨긴 앱', like_count: 0, view_count: 1, feedback_count: 0, hidden: true },
      ],
      total: { listings: 2, like_count: 2, view_count: 10, feedback_count: 1 },
    })
    await render(<GalleryStats />)
    expect(await screen.findByText('공개 글 2개 · 좋아요 2 · 접속 10 · 의견 1')).toBeTruthy()
    expect(screen.getByText('좋아요 2 · 접속 9 · 의견 1')).toBeTruthy()
    expect(screen.getAllByText('숨김됨')).toHaveLength(1)
    await fireEvent.press(screen.getByRole('button', { name: '내 앱 상세 보기' }))
    expect(mockPush).toHaveBeenCalledWith('/gallery/4')
  })

  test('비었으면 안내, 실패하면 오류와 다시 시도', async () => {
    galleryApi.stats.mockRejectedValueOnce(httpError(500, '서버 오류')).mockResolvedValue({ items: [], total: {} })
    await render(<GalleryStats />)
    expect(await screen.findByText('서버 오류')).toBeTruthy()
    await fireEvent.press(screen.getByRole('button', { name: '다시 시도' }))
    expect(await screen.findByText(/아직 공개한 서비스가 없습니다/)).toBeTruthy()
  })
})

describe('로그인 기기 화면', () => {
  const row = (id, device) => ({ id, device, platform: 'android', last_used_at: '2026-12-12T01:02:03' })

  test('목록·확인 뒤 끊기·다시 받기', async () => {
    meDataApi.listSessions.mockResolvedValueOnce([row('a', 'Pixel'), row('b', 'Chrome')]).mockResolvedValue([row('b', 'Chrome')])
    meDataApi.deleteSession.mockResolvedValue({ message: 'ok' })
    await render(<LoginDevices />)
    expect(await screen.findByText('Pixel')).toBeTruthy()
    await fireEvent.press(screen.getByRole('button', { name: 'Pixel 끊기' }))
    expect(meDataApi.deleteSession).not.toHaveBeenCalled()
    await fireEvent.press(screen.getByRole('button', { name: 'Pixel 끊기 확인' }))
    await waitFor(() => expect(meDataApi.deleteSession).toHaveBeenCalledWith('a'))
    expect(await screen.findByText('기기를 끊었습니다.')).toBeTruthy()
    await waitFor(() => expect(screen.queryByText('Pixel')).toBeNull())
  })

  test('404 면 안내하고 목록을 새로 받는다, [그대로 두기]는 요청 없음', async () => {
    meDataApi.listSessions.mockResolvedValue([row('a', 'Pixel')])
    meDataApi.deleteSession.mockRejectedValue(httpError(404, '로그인 기기를 찾을 수 없습니다'))
    await render(<LoginDevices />)
    await screen.findByText('Pixel')
    await fireEvent.press(screen.getByRole('button', { name: 'Pixel 끊기' }))
    await fireEvent.press(screen.getByRole('button', { name: '그대로 두기' }))
    expect(meDataApi.deleteSession).not.toHaveBeenCalled()
    await fireEvent.press(screen.getByRole('button', { name: 'Pixel 끊기' }))
    await fireEvent.press(screen.getByRole('button', { name: 'Pixel 끊기 확인' }))
    expect(await screen.findByText(/이미 끊어졌거나/)).toBeTruthy()
    await waitFor(() => expect(meDataApi.listSessions).toHaveBeenCalledTimes(2))
  })
})
