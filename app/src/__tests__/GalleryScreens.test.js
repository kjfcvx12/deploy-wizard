import { Alert, Linking, Share } from 'react-native'
import { render, screen, fireEvent, act, waitFor, within } from '@testing-library/react-native'
import { galleryApi } from '../gallery/api'
import GalleryList from '../../app/gallery/index'
import GalleryDetail from '../../app/gallery/[g_l_id]'

const mockPush = jest.fn()
const mockBack = jest.fn()
const mockReplace = jest.fn()
const mockParams = { g_l_id: '12' }
jest.mock('expo-router', () => ({
  useRouter: () => ({ push: mockPush, back: mockBack, replace: mockReplace, canGoBack: () => true }),
  useLocalSearchParams: () => mockParams,
  Stack: { Screen: () => null },
}))
jest.mock('../gallery/api', () => ({
  galleryApi: { list: jest.fn(), like: jest.fn(), recapture: jest.fn(), detail: jest.fn(), feedbackCreate: jest.fn(), feedbackReport: jest.fn(), listingReport: jest.fn(), feedbackHide: jest.fn() },
}))
const mockAuth = { status: 'signed_out', config: { login_available: true } }
jest.mock('../auth/AuthProvider', () => ({ useAuth: () => mockAuth }))

const card = (id, extra = {}) => ({ g_l_id: id, title: `서비스 ${id}`, description: `소개 ${id}`, language: 'Node.js', state: 'running', url: `https://s${id}.example.com`, feedback_count: 0, ...extra })
const feedback = (id, extra = {}) => ({ f_id: id, kind: 'comment', body: `본문 ${id}`, author_label: `사용자 ${id}`, mine: false, hidden: false, created_at: '2026-12-12T01:02:03', replies: [], ...extra })
const detailOf = (extra = {}) => ({ ...card(12), is_owner: false, feedbacks: [feedback(1), feedback(2, { hidden: true, body: '가려진 글' })], ...extra })

beforeEach(() => {
  for (const fn of [mockPush, mockBack, mockReplace]) fn.mockReset()
  for (const fn of Object.values(galleryApi)) fn.mockReset()
  mockParams.g_l_id = '12'
  mockAuth.status = 'signed_out'
  mockAuth.config = { login_available: true }
  jest.spyOn(Linking, 'openURL').mockResolvedValue(true)
})

afterEach(() => { jest.restoreAllMocks() })

describe('갤러리 목록 화면', () => {
  test('카드에 제목·소개·언어·상태·의견 수, [열기]는 운영 중 + https 일 때만', async () => {
    galleryApi.list.mockResolvedValue([
      card(3, { feedback_count: 2 }),
      card(2, { state: 'stopped' }),
      card(1, { url: 'http://insecure.example.com' }),
    ])
    await render(<GalleryList />)
    expect(await screen.findByText('서비스 3')).toBeTruthy()
    expect(screen.getByText('소개 3')).toBeTruthy()
    expect(screen.getByText('의견 2개')).toBeTruthy()
    expect(within(screen.getByTestId('gallery-card-2')).getByText('멈춤')).toBeTruthy()
    expect(screen.getAllByText('의견 없음')).toHaveLength(2)
    expect(screen.getAllByRole('button', { name: /열기$/ })).toHaveLength(1)
    expect(screen.getByRole('button', { name: '서비스 3 열기' })).toBeTruthy()
  })

  test('카드에 화면 이미지와 열기 링크가 함께 보이고, 화면이 없으면 "화면 없음"', async () => {
    galleryApi.list.mockResolvedValue([card(3, { screenshot_url: '/api/gallery/3/screenshot?v=9' }), card(2, { screenshot_url: null })])
    await render(<GalleryList />)
    const image = await screen.findByTestId('screenshot-image')
    expect(image.props.source.uri).toMatch(/\/api\/gallery\/3\/screenshot\?v=9$/)
    expect(image.props.accessibilityLabel).toBe('서비스 3 화면')
    expect(screen.getAllByText('화면 없음')).toHaveLength(1)
    expect(screen.getByRole('button', { name: '서비스 3 열기' })).toBeTruthy()
  })

  test('[열기]는 Linking.openURL, 카드를 누르면 상세 경로로', async () => {
    galleryApi.list.mockResolvedValue([card(3)])
    await render(<GalleryList />)
    await fireEvent.press(await screen.findByRole('button', { name: '서비스 3 열기' }))
    expect(Linking.openURL).toHaveBeenCalledWith('https://s3.example.com')
    await fireEvent.press(screen.getByRole('button', { name: '서비스 3 상세 보기' }))
    expect(mockPush).toHaveBeenCalledWith('/gallery/3')
  })

  test('열지 못하면 안내', async () => {
    Linking.openURL.mockRejectedValue(new Error('no app'))
    galleryApi.list.mockResolvedValue([card(3)])
    await render(<GalleryList />)
    await fireEvent.press(await screen.findByRole('button', { name: '서비스 3 열기' }))
    expect(await screen.findByText('주소를 열 수 없습니다')).toBeTruthy()
  })

  test('빈 목록 안내', async () => {
    galleryApi.list.mockResolvedValue([])
    await render(<GalleryList />)
    expect(await screen.findByText('아직 공개된 서비스가 없습니다.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: '더 보기' })).toBeNull()
  })

  test('[더 보기]는 한 쪽을 가득 받았을 때만, 마지막 번호를 after 로 보내고 중복은 건너뛴다', async () => {
    const first = Array.from({ length: 20 }, (_, i) => card(100 - i))
    galleryApi.list.mockResolvedValueOnce(first).mockResolvedValueOnce([card(81), card(80)])
    await render(<GalleryList />)
    await fireEvent.press(await screen.findByRole('button', { name: '더 보기' }))
    expect(galleryApi.list).toHaveBeenLastCalledWith(81, expect.objectContaining({ sort: 'latest' }))
    // 목록은 화면에 보이는 만큼만 그리므로 넘겨 준 데이터로 본다 (81 은 한 번만, 80 이 끝에)
    await waitFor(() => expect(screen.getByTestId('gallery-list').props.data.map((c) => c.g_l_id)).toEqual([...first.map((c) => c.g_l_id), 80]))
    expect(screen.queryByRole('button', { name: '더 보기' })).toBeNull()
  })

  test('불러오기 실패는 서버 문구 + [다시 시도]', async () => {
    galleryApi.list.mockRejectedValueOnce(Object.assign(new Error('요청 실패 (500)'), { status: 500 })).mockResolvedValueOnce([card(1)])
    await render(<GalleryList />)
    expect(await screen.findByText('처리하지 못했습니다. 잠시 뒤 다시 시도해 주세요')).toBeTruthy()
    await fireEvent.press(screen.getByRole('button', { name: '다시 시도' }))
    expect(await screen.findByText('서비스 1')).toBeTruthy()
  })
})

describe('갤러리 상세 화면', () => {
  test('로그아웃 방문자: 소개·의견은 보이고 쓰기 폼·신고 버튼 없이 [로그인]만, 숨겨진 의견은 흐리게 표시', async () => {
    galleryApi.detail.mockResolvedValue(detailOf())
    await render(<GalleryDetail />)
    expect(await screen.findByText('서비스 12')).toBeTruthy()
    expect(galleryApi.detail).toHaveBeenCalledWith('12')
    expect(screen.getByText('본문 1')).toBeTruthy()
    expect(screen.getByText('숨겨진 의견')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /신고/ })).toBeNull()
    expect(screen.queryByLabelText('의견 내용')).toBeNull()
    await fireEvent.press(screen.getByRole('button', { name: '로그인' }))
    expect(mockPush).toHaveBeenCalledWith('/login')
  })

  test('로그인한 방문자: 의견 쓰기(종류 고르기·글자 수), 성공하면 다시 받는다, 내용 검사는 요청 없이', async () => {
    mockAuth.status = 'signed_in'
    galleryApi.detail.mockResolvedValue(detailOf())
    galleryApi.feedbackCreate.mockResolvedValue({})
    await render(<GalleryDetail />)
    await screen.findByText('서비스 12')
    await fireEvent.press(screen.getByRole('button', { name: '의견 남기기' }))
    expect(await screen.findByText('내용을 적어 주세요')).toBeTruthy()
    expect(galleryApi.feedbackCreate).not.toHaveBeenCalled()
    await fireEvent.press(screen.getByRole('radio', { name: '개선 제안' }))
    await fireEvent.changeText(screen.getByLabelText('의견 내용'), '  이렇게 고치면 좋겠어요  ')
    expect(screen.getByTestId('new-count').props.children).toBe('12/500')
    await fireEvent.press(screen.getByRole('button', { name: '의견 남기기' }))
    await waitFor(() => expect(galleryApi.feedbackCreate).toHaveBeenCalledWith('12', { kind: 'suggestion', body: '이렇게 고치면 좋겠어요', parent_id: null }))
    await waitFor(() => expect(galleryApi.detail).toHaveBeenCalledTimes(2))
    expect(screen.getByLabelText('의견 내용').props.value).toBe('')
  })

  test('서비스 신고: 사유 창(비워도 됨) -> listingReport -> 안내와 다시 받기', async () => {
    mockAuth.status = 'signed_in'
    galleryApi.detail.mockResolvedValue(detailOf())
    galleryApi.listingReport.mockResolvedValue({ counted: true })
    await render(<GalleryDetail />)
    await fireEvent.press(await screen.findByRole('button', { name: '이 서비스 신고' }))
    expect(screen.getByTestId('form-modal')).toBeTruthy()
    await fireEvent.press(screen.getByRole('button', { name: '신고하기' }))
    await waitFor(() => expect(galleryApi.listingReport).toHaveBeenCalledWith('12', ''))
    expect(await screen.findByText('신고했습니다. 여러 사람이 신고하면 자동으로 가려집니다.')).toBeTruthy()
    expect(screen.queryByTestId('form-modal')).toBeNull()
  })

  test('사유가 200자를 넘으면 요청 없이 안내, 이미 신고한 항목이면 그 안내', async () => {
    mockAuth.status = 'signed_in'
    galleryApi.detail.mockResolvedValue(detailOf())
    galleryApi.feedbackReport.mockResolvedValue({ counted: false })
    await render(<GalleryDetail />)
    await screen.findByText('서비스 12')
    await fireEvent.press(screen.getByRole('button', { name: '사용자 1 의견 신고' }))
    await fireEvent.changeText(screen.getByLabelText('신고 사유'), 'a'.repeat(201))
    await fireEvent.press(screen.getByRole('button', { name: '신고하기' }))
    expect(await screen.findByText('사유는 200자까지 적을 수 있습니다')).toBeTruthy()
    expect(galleryApi.feedbackReport).not.toHaveBeenCalled()
    await fireEvent.changeText(screen.getByLabelText('신고 사유'), '스팸')
    await fireEvent.press(screen.getByRole('button', { name: '신고하기' }))
    await waitFor(() => expect(galleryApi.feedbackReport).toHaveBeenCalledWith(1, '스팸'))
    expect(await screen.findByText('이미 신고한 항목입니다.')).toBeTruthy()
  })

  test('신고 실패는 창 안에 오류를 보이고 창이 남는다', async () => {
    mockAuth.status = 'signed_in'
    galleryApi.detail.mockResolvedValue(detailOf())
    galleryApi.feedbackReport.mockRejectedValue(Object.assign(new Error('요청이 너무 많습니다. 9초 뒤에 다시 시도해 주세요'), { status: 429 }))
    await render(<GalleryDetail />)
    await fireEvent.press(await screen.findByRole('button', { name: '사용자 1 의견 신고' }))
    await fireEvent.press(screen.getByRole('button', { name: '신고하기' }))
    expect(await within(screen.getByTestId('form-modal')).findByText('요청이 너무 많습니다. 9초 뒤에 다시 시도해 주세요')).toBeTruthy()
  })

  test('주인: [숨기기]·[답글]은 맨 위 숨기지 않은 의견에, 답글에는 [답글]이 없고 [이 서비스 신고]도 없다', async () => {
    mockAuth.status = 'signed_in'
    galleryApi.detail.mockResolvedValue(detailOf({
      is_owner: true,
      feedbacks: [feedback(1, { replies: [feedback(5, { author_label: '주인' })] }), feedback(2, { hidden: true })],
    }))
    galleryApi.feedbackHide.mockResolvedValue({})
    galleryApi.feedbackCreate.mockResolvedValue({})
    await render(<GalleryDetail />)
    await screen.findByText('서비스 12')
    expect(screen.queryByRole('button', { name: '이 서비스 신고' })).toBeNull()
    expect(screen.getAllByRole('button', { name: /의견에 답글$/ })).toHaveLength(1)
    expect(screen.getAllByRole('button', { name: /의견 숨기기$/ })).toHaveLength(2)

    await fireEvent.press(screen.getByRole('button', { name: '사용자 1 의견에 답글' }))
    await fireEvent.changeText(screen.getByLabelText('답글 내용'), '고맙습니다')
    await fireEvent.press(screen.getByRole('button', { name: '답글 남기기' }))
    await waitFor(() => expect(galleryApi.feedbackCreate).toHaveBeenCalledWith('12', { kind: 'comment', body: '고맙습니다', parent_id: 1 }))

    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    await fireEvent.press(screen.getByRole('button', { name: '사용자 1 의견 숨기기' }))
    expect(galleryApi.feedbackHide).not.toHaveBeenCalled()
    const [, , buttons] = Alert.alert.mock.calls.at(-1)
    await act(async () => { buttons.find((b) => b.text === '숨기기').onPress() })
    await waitFor(() => expect(galleryApi.feedbackHide).toHaveBeenCalledWith(1))
    expect(await screen.findByText('의견을 숨겼습니다.')).toBeTruthy()
  })

  test('[숨기기]는 확인 창이 먼저 - 되돌릴 수 없다고 알리고 [그대로 두기]가 앞, 그대로 두면 아무것도 보내지 않는다', async () => {
    mockAuth.status = 'signed_in'
    galleryApi.detail.mockResolvedValue(detailOf({ is_owner: true, feedbacks: [feedback(1)] }))
    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    await render(<GalleryDetail />)
    await fireEvent.press(await screen.findByRole('button', { name: '사용자 1 의견 숨기기' }))
    const [title, message, buttons] = Alert.alert.mock.calls.at(-1)
    expect(title).toBe('이 의견을 숨길까요?')
    expect(message).toContain('직접 되돌릴 수 없습니다')
    expect(buttons.map((b) => b.text)).toEqual(['그대로 두기', '숨기기'])
    expect(buttons[0].style).toBe('cancel')
    expect(galleryApi.feedbackHide).not.toHaveBeenCalled()
    expect(galleryApi.detail).toHaveBeenCalledTimes(1)
  })

  test('3번째 신고로 서비스가 가려져 다시 받기가 404 여도 "신고했습니다" 안내는 남는다', async () => {
    mockAuth.status = 'signed_in'
    galleryApi.detail
      .mockResolvedValueOnce(detailOf())
      .mockRejectedValueOnce(Object.assign(new Error('공개된 서비스가 없습니다'), { status: 404 }))
    galleryApi.listingReport.mockResolvedValue({ counted: true })
    await render(<GalleryDetail />)
    await fireEvent.press(await screen.findByRole('button', { name: '이 서비스 신고' }))
    await fireEvent.press(screen.getByRole('button', { name: '신고하기' }))
    expect(await screen.findByText(/공개된 서비스가 없습니다\. 주인이 공개를 껐거나/)).toBeTruthy()
    expect(screen.getByText('신고했습니다. 여러 사람이 신고하면 자동으로 가려집니다.')).toBeTruthy()
    expect(screen.getByRole('button', { name: '돌아가기' })).toBeTruthy()
  })

  test('로그아웃 + 서버가 로그인을 열지 않았으면 [로그인] 없이 안내 한 줄', async () => {
    mockAuth.config = { login_available: false }
    galleryApi.detail.mockResolvedValue(detailOf())
    await render(<GalleryDetail />)
    await screen.findByText('서비스 12')
    expect(screen.getByText('이 서버에서는 로그인할 수 없어 의견을 쓸 수 없습니다.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: '로그인' })).toBeNull()
    expect(screen.queryByLabelText('의견 내용')).toBeNull()
  })

  test('키보드 처리: 화면을 KeyboardAvoidingView 로 감싸고, 바깥·의견 상자 스크롤 모두 keyboardShouldPersistTaps="handled"', async () => {
    mockAuth.status = 'signed_in'
    galleryApi.detail.mockResolvedValue(detailOf())
    await render(<GalleryDetail />)
    await screen.findByText('서비스 12')
    expect(screen.getByTestId('keyboard-avoiding')).toBeTruthy()
    expect(screen.getByTestId('gallery-detail-scroll').props.keyboardShouldPersistTaps).toBe('handled')
    expect(screen.getByTestId('gallery-feedbacks').props.keyboardShouldPersistTaps).toBe('handled')
  })

  test('쓰기 폼: 종류 줄에 글자 수가 같이 있고, 입력칸은 3줄(76) 상한으로 안에서 스크롤한다', async () => {
    const { StyleSheet } = require('react-native')
    mockAuth.status = 'signed_in'
    galleryApi.detail.mockResolvedValue(detailOf())
    await render(<GalleryDetail />)
    await screen.findByText('서비스 12')
    const style = StyleSheet.flatten(screen.getByLabelText('의견 내용').props.style)
    expect(style.maxHeight).toBe(76)
    expect(screen.getByTestId('new-count').props.children).toBe('0/500')
  })

  test('서비스 [열기]는 운영 중 + https 일 때만, Linking.openURL', async () => {
    galleryApi.detail.mockResolvedValue(detailOf())
    await render(<GalleryDetail />)
    await fireEvent.press(await screen.findByRole('button', { name: '서비스 12 열기' }))
    expect(Linking.openURL).toHaveBeenCalledWith('https://s12.example.com')
  })

  test('404 는 못 찾았다는 안내, 올바르지 않은 번호는 요청 없이 안내', async () => {
    galleryApi.detail.mockRejectedValue(Object.assign(new Error('공개된 서비스가 없습니다'), { status: 404 }))
    const view = await render(<GalleryDetail />)
    expect(await screen.findByText(/공개된 서비스가 없습니다\. 주인이 공개를 껐거나/)).toBeTruthy()
    await view.unmount()
    galleryApi.detail.mockClear()
    mockParams.g_l_id = '3/../x'
    await render(<GalleryDetail />)
    expect(screen.getByText(/공개된 서비스가 없습니다\. 주인이 공개를 껐거나/)).toBeTruthy()
    expect(galleryApi.detail).not.toHaveBeenCalled()
  })

  test('받기 실패는 서버 문구 + [다시 시도], 연결 실패 문구', async () => {
    galleryApi.detail.mockRejectedValueOnce(Object.assign(new Error('x'), { status: 0 })).mockResolvedValueOnce(detailOf())
    await render(<GalleryDetail />)
    expect(await screen.findByText('서버에 연결할 수 없습니다')).toBeTruthy()
    await fireEvent.press(screen.getByRole('button', { name: '다시 시도' }))
    expect(await screen.findByText('서비스 12')).toBeTruthy()
  })

  test('번호가 바뀌면 화면을 새로 만든다 - 옛 번호의 늦은 응답이 새 화면을 덮어쓰지 못한다', async () => {
    let releaseOld
    galleryApi.detail.mockImplementation((id) => (id === '12'
      ? new Promise((resolve) => { releaseOld = () => resolve(detailOf()) })
      : Promise.resolve(detailOf({ g_l_id: 13, title: '서비스 13' }))))
    const view = await render(<GalleryDetail />)
    mockParams.g_l_id = '13'
    await view.rerender(<GalleryDetail />)
    expect(await screen.findByText('서비스 13')).toBeTruthy()
    await act(async () => { releaseOld() })
    expect(screen.getByText('서비스 13')).toBeTruthy()
    expect(screen.queryByText('서비스 12')).toBeNull()
  })

  test('같은 화면에서 옛 받기가 새 받기보다 늦게 끝나도 새 내용을 덮어쓰지 못한다 (받기 번호)', async () => {
    let releaseOld
    galleryApi.detail
      .mockImplementationOnce(() => new Promise((resolve) => { releaseOld = () => resolve(detailOf({ title: '옛 제목' })) }))
      .mockResolvedValueOnce(detailOf({ title: '새 제목' }))
    const view = await render(<GalleryDetail />)
    mockAuth.status = 'signed_in'
    await view.rerender(<GalleryDetail />)
    expect(await screen.findByText('새 제목')).toBeTruthy()
    await act(async () => { releaseOld() })
    expect(screen.getByText('새 제목')).toBeTruthy()
    expect(screen.queryByText('옛 제목')).toBeNull()
    expect(galleryApi.detail).toHaveBeenCalledTimes(2)
  })

  test('의견 보내기는 화면이 busy 를 그리기 전에 두 번 눌려도 한 번만 보낸다 (sending 막이)', async () => {
    mockAuth.status = 'signed_in'
    galleryApi.detail.mockResolvedValue(detailOf())
    let release
    galleryApi.feedbackCreate.mockImplementation(() => new Promise((resolve) => { release = () => resolve({}) }))
    await render(<GalleryDetail />)
    await screen.findByText('서비스 12')
    await fireEvent.changeText(screen.getByLabelText('의견 내용'), '한 번만')
    const button = screen.getByRole('button', { name: '의견 남기기' })
    // 한 act 안에서 연달아 누르면 첫 요청의 busy 가 아직 그려지지 않은 상태라 버튼 비활성이 아니라 sending 막이가 거른다
    await act(async () => {
      fireEvent.press(button)
      fireEvent.press(button)
    })
    expect(galleryApi.feedbackCreate).toHaveBeenCalledTimes(1)
    await act(async () => { release() })
  })

  test('본문은 글자 그대로 - HTML·링크로 해석하지 않는다', async () => {
    galleryApi.detail.mockResolvedValue(detailOf({ feedbacks: [feedback(1, { body: '<b>굵게</b> https://evil.example.com' })] }))
    await render(<GalleryDetail />)
    expect(await screen.findByText('<b>굵게</b> https://evil.example.com')).toBeTruthy()
    expect(screen.queryByRole('link')).toBeNull()
  })
})


describe('갤러리 목록 - 좋아요·검색·정렬', () => {
  test('로그인하면 좋아요가 먼저 바뀌고, 서버가 거절하면 되돌아가며 안내한다', async () => {
    mockAuth.status = 'signed_in'
    galleryApi.list.mockResolvedValue([card(3, { like_count: 4, liked_by_me: false, author_nick: '익명-aaaaa', view_count: 9 })])
    galleryApi.like.mockRejectedValue(Object.assign(new Error('x'), { status: 409 }))
    await render(<GalleryList />)
    expect(await screen.findByText('익명-aaaaa')).toBeTruthy()
    expect(screen.getByText('접속 9')).toBeTruthy()
    await fireEvent.press(screen.getByRole('button', { name: /서비스 3 좋아요 4/ }))
    expect(await screen.findByText('내 서비스에는 좋아요를 누를 수 없습니다')).toBeTruthy()
    expect(screen.getByRole('button', { name: /서비스 3 좋아요 4$/ })).toBeTruthy()
  })

  test('로그아웃이면 좋아요 수만 글자로 보이고 정렬을 바꾸면 처음부터 다시 받는다', async () => {
    galleryApi.list.mockResolvedValue([card(3, { like_count: 4 })])
    await render(<GalleryList />)
    expect(await screen.findByText('좋아요 4')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /서비스 3 좋아요/ })).toBeNull()
    await fireEvent.press(screen.getByRole('button', { name: '정렬 좋아요순' }))
    await waitFor(() => expect(galleryApi.list).toHaveBeenLastCalledWith(undefined, { sort: 'likes', q: '', scope: 'all', language: '', state: '' }))
  })
})


describe('갤러리 목록 - 탭·필터 (2026-12-16)', () => {
  test('로그아웃이면 탭이 없고, 로그인하면 탭이 보여 내 글을 누르면 scope=mine 으로 다시 받는다', async () => {
    galleryApi.list.mockResolvedValue([card(1)])
    await render(<GalleryList />)
    await screen.findByText('서비스 1')
    expect(screen.queryByRole('button', { name: '보기 내 글' })).toBeNull()
  })

  test('로그인하면 탭이 보이고, 내 글은 scope=mine·숨김됨 배지, 필터는 같이 간다', async () => {
    mockAuth.status = 'signed_in'
    galleryApi.list.mockResolvedValue([card(1, { hidden: true }), card(2)])
    await render(<GalleryList />)
    await screen.findByText('서비스 1')
    expect(screen.queryByText('숨김됨')).toBeNull()
    await fireEvent.press(screen.getByRole('button', { name: '보기 내 글' }))
    await waitFor(() => expect(galleryApi.list).toHaveBeenLastCalledWith(undefined, expect.objectContaining({ scope: 'mine' })))
    expect(await screen.findByText('숨김됨')).toBeTruthy()
    await fireEvent.press(screen.getByRole('button', { name: '언어 Python' }))
    await fireEvent.press(screen.getByRole('button', { name: '상태 멈춤' }))
    await waitFor(() => expect(galleryApi.list).toHaveBeenLastCalledWith(undefined, { sort: 'latest', q: '', scope: 'mine', language: 'python', state: 'stopped' }))
  })

  test('탭마다 빈 상태 문구가 다르고 오류가 아니다', async () => {
    mockAuth.status = 'signed_in'
    galleryApi.list.mockResolvedValue([])
    await render(<GalleryList />)
    expect(await screen.findByText('아직 공개된 서비스가 없습니다.')).toBeTruthy()
    await fireEvent.press(screen.getByRole('button', { name: '보기 좋아요한 글' }))
    expect(await screen.findByText('아직 좋아요한 서비스가 없습니다.')).toBeTruthy()
  })
})

describe('갤러리 상세 - 링크 복사 (2026-12-16)', () => {
  test('[링크 복사]는 공유 시트에 절대 주소를 보내고, 공유를 못 쓰면 주소를 글로 보인다', async () => {
    galleryApi.detail.mockResolvedValue(detailOf())
    const share = jest.spyOn(Share, 'share').mockResolvedValue({ action: 'sharedAction' })
    await render(<GalleryDetail />)
    await fireEvent.press(await screen.findByRole('button', { name: '링크 복사' }))
    await waitFor(() => expect(share).toHaveBeenCalledWith({ message: 'http://localhost:8081/gallery/12' }))
    expect(screen.queryByText(/직접 복사해 주세요/)).toBeNull()
    share.mockRejectedValue(new Error('unsupported'))
    await fireEvent.press(screen.getByRole('button', { name: '링크 복사' }))
    expect(await screen.findByText(/직접 복사해 주세요: http:\/\/localhost:8081\/gallery\/12/)).toBeTruthy()
  })
})
