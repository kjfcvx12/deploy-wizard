import { Alert } from 'react-native'
import { render, screen, fireEvent, act, waitFor } from '@testing-library/react-native'
import { galleryApi } from '../gallery/api'
import PublishCard from '../gallery/PublishCard'

const mockPush = jest.fn()
jest.mock('expo-router', () => ({ useRouter: () => ({ push: mockPush }) }))
jest.mock('../gallery/api', () => ({ galleryApi: { mine: jest.fn(), publish: jest.fn(), unpublish: jest.fn(), prefill: jest.fn() } }))
const mockAuth = { status: 'signed_in', config: { login_available: true } }
jest.mock('../auth/AuthProvider', () => ({ useAuth: () => mockAuth }))

const MINE_OFF = { is_public: false, g_l_id: null, title: null, description: null, state: null, feedback_count: 0, hidden: false }
const MINE_ON = { is_public: true, g_l_id: 3, title: '내 서비스', description: '소개 글', state: 'running', feedback_count: 2, hidden: false }
const deploy = (extra = {}) => ({ d_id: 7, status: 'running', ...extra })

// 늦게 끝나는 약속 하나 (이중 전송·늦은 응답 시험용)
function deferred() {
  let resolve
  let reject
  const promise = new Promise((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}

beforeEach(() => {
  mockPush.mockReset()
  for (const fn of Object.values(galleryApi)) fn.mockReset()
  mockAuth.status = 'signed_in'
  mockAuth.config = { login_available: true }
  jest.spyOn(console, 'error')
})

afterEach(() => {
  expect(console.error).not.toHaveBeenCalled()
  jest.restoreAllMocks()
})

// 확인 창(Alert)에서 이름이 같은 버튼을 누른다
async function pressAlert(text) {
  const [, , buttons] = Alert.alert.mock.calls.at(-1)
  await act(async () => { buttons.find((b) => b.text === text).onPress() })
}

describe('PublishCard', () => {
  test('로그아웃이면 안내와 [로그인]만 있고 서버를 부르지 않는다', async () => {
    mockAuth.status = 'signed_out'
    await render(<PublishCard deploy={deploy()} />)
    expect(screen.getByText('로그인하면 공개할 수 있습니다')).toBeTruthy()
    expect(screen.queryByRole('button', { name: '갤러리에 공개' })).toBeNull()
    await fireEvent.press(screen.getByRole('button', { name: '로그인' }))
    expect(mockPush).toHaveBeenCalledWith('/login')
    expect(galleryApi.mine).not.toHaveBeenCalled()
  })

  test('로그인 여부를 아직 모르면(unknown) 서버를 부르지 않고 불러오는 중', async () => {
    mockAuth.status = 'unknown'
    await render(<PublishCard deploy={deploy()} />)
    expect(screen.getByLabelText('불러오는 중')).toBeTruthy()
    expect(galleryApi.mine).not.toHaveBeenCalled()
  })

  test('서버가 로그인을 열지 않았으면 [로그인] 버튼은 없다', async () => {
    mockAuth.status = 'signed_out'
    mockAuth.config = { login_available: false }
    await render(<PublishCard deploy={deploy()} />)
    expect(screen.getByText('로그인하면 공개할 수 있습니다')).toBeTruthy()
    expect(screen.queryByRole('button', { name: '로그인' })).toBeNull()
  })

  test('실행 중이 아니고 공개 전이면 한 줄 이유만 있다', async () => {
    galleryApi.mine.mockResolvedValue(MINE_OFF)
    await render(<PublishCard deploy={deploy({ status: 'stopped' })} />)
    expect(await screen.findByText('실행 중인 배포만 공개할 수 있습니다')).toBeTruthy()
    expect(screen.queryByRole('button', { name: '갤러리에 공개' })).toBeNull()
  })

  test('내 공개 상태를 받지 못하면 오류와 [다시 시도]만 있고 켜기 버튼은 없다', async () => {
    galleryApi.mine.mockRejectedValueOnce(Object.assign(new Error('서버 오류입니다'), { status: 500 })).mockResolvedValueOnce(MINE_OFF)
    await render(<PublishCard deploy={deploy()} />)
    expect(await screen.findByText('서버 오류입니다')).toBeTruthy()
    expect(screen.queryByRole('button', { name: '갤러리에 공개' })).toBeNull()
    await fireEvent.press(screen.getByRole('button', { name: '다시 시도' }))
    expect(await screen.findByRole('button', { name: '갤러리에 공개' })).toBeTruthy()
    expect(galleryApi.mine).toHaveBeenCalledTimes(2)
  })

  test('켜기: 버튼을 누르면 창이 열리고, 비었거나 넘치면 요청 없이 안내한다', async () => {
    galleryApi.mine.mockResolvedValue(MINE_OFF)
    await render(<PublishCard deploy={deploy()} />)
    await fireEvent.press(await screen.findByRole('button', { name: '갤러리에 공개' }))
    expect(screen.getByTestId('publish-title-count').props.children).toBe('0/60')
    expect(screen.getByTestId('publish-description-count').props.children).toBe('0/200')
    const submit = () => fireEvent.press(screen.getAllByRole('button', { name: '갤러리에 공개' }).at(-1))
    await submit()
    expect(screen.getByText('제목을 적어 주세요')).toBeTruthy()
    await fireEvent.changeText(screen.getByLabelText('공개 제목'), 'a'.repeat(61))
    await fireEvent.changeText(screen.getByLabelText('공개 소개'), '소개')
    expect(screen.getByTestId('publish-title-count').props.children).toBe('61/60')
    await submit()
    expect(screen.getByText('제목은 60자까지 적을 수 있습니다')).toBeTruthy()
    await fireEvent.changeText(screen.getByLabelText('공개 제목'), '제목')
    await fireEvent.changeText(screen.getByLabelText('공개 소개'), 'b'.repeat(201))
    await submit()
    expect(screen.getByText('소개는 200자까지 적을 수 있습니다')).toBeTruthy()
    expect(galleryApi.publish).not.toHaveBeenCalled()
  })

  test('켜기: 앞뒤 공백을 뗀 글을 보내고, 성공하면 창이 닫히고 공개 중 모습으로 바뀐다', async () => {
    galleryApi.mine.mockResolvedValueOnce(MINE_OFF).mockResolvedValue(MINE_ON)
    galleryApi.publish.mockResolvedValue({})
    const onChanged = jest.fn()
    await render(<PublishCard deploy={deploy()} onChanged={onChanged} />)
    await fireEvent.press(await screen.findByRole('button', { name: '갤러리에 공개' }))
    await fireEvent.changeText(screen.getByLabelText('공개 제목'), '  내 서비스 ')
    await fireEvent.changeText(screen.getByLabelText('공개 소개'), '소개 글\n')
    await fireEvent.press(screen.getAllByRole('button', { name: '갤러리에 공개' }).at(-1))
    expect(galleryApi.publish).toHaveBeenCalledWith(7, { title: '내 서비스', description: '소개 글' })
    expect(await screen.findByText('갤러리에 공개했습니다.')).toBeTruthy()
    expect(screen.queryByLabelText('공개 제목')).toBeNull()
    expect(screen.getByRole('button', { name: '갤러리에서 보기' })).toBeTruthy()
    expect(onChanged).toHaveBeenCalledTimes(1)
  })

  test('켜기 폼은 초안으로 채워지고, 받지 못하면 빈 채로 둔다', async () => {
    galleryApi.mine.mockResolvedValue(MINE_OFF)
    galleryApi.prefill.mockResolvedValue({ title: '초안 제목', description: '초안 소개' })
    await render(<PublishCard deploy={deploy()} />)
    await fireEvent.press(await screen.findByRole('button', { name: '갤러리에 공개' }))
    await waitFor(() => expect(screen.getByLabelText('공개 제목').props.value).toBe('초안 제목'))
    expect(screen.getByLabelText('공개 소개').props.value).toBe('초안 소개')
    expect(galleryApi.prefill).toHaveBeenCalledWith(7)
  })

  test('초안을 받지 못해도 오류 없이 빈 폼이 열린다', async () => {
    galleryApi.mine.mockResolvedValue(MINE_OFF)
    galleryApi.prefill.mockRejectedValue(new Error('x'))
    await render(<PublishCard deploy={deploy()} />)
    await fireEvent.press(await screen.findByRole('button', { name: '갤러리에 공개' }))
    expect(screen.getByLabelText('공개 제목').props.value).toBe('')
    expect(screen.queryByText('x')).toBeNull()
  })

  test('공개 중이면 화면 이미지 자리가 보이고, 없으면 "화면 없음"', async () => {
    galleryApi.mine.mockResolvedValue({ ...MINE_ON, screenshot_url: null })
    await render(<PublishCard deploy={deploy()} />)
    expect(await screen.findByText('화면 없음')).toBeTruthy()
  })

  test('켜기 이중 전송 방지: 요청 중에 또 눌러도 한 번만 보낸다', async () => {
    galleryApi.mine.mockResolvedValue(MINE_OFF)
    const pending = deferred()
    galleryApi.publish.mockReturnValue(pending.promise)
    await render(<PublishCard deploy={deploy()} />)
    await fireEvent.press(await screen.findByRole('button', { name: '갤러리에 공개' }))
    await fireEvent.changeText(screen.getByLabelText('공개 제목'), '제목')
    await fireEvent.changeText(screen.getByLabelText('공개 소개'), '소개')
    const submit = screen.getAllByRole('button', { name: '갤러리에 공개' }).at(-1)
    await fireEvent.press(submit)
    await fireEvent.press(submit)
    await fireEvent.press(submit)
    expect(galleryApi.publish).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('button', { name: '공개하는 중…' })).toBeTruthy()
    await act(async () => { pending.resolve({}) })
  })

  test('켜기 실패(409 등)는 서버 문구를 창 안에 보이고 글을 남기며 상태를 다시 받는다', async () => {
    galleryApi.mine.mockResolvedValue(MINE_OFF)
    galleryApi.publish.mockRejectedValue(Object.assign(new Error('이미 공개 중입니다'), { status: 409 }))
    await render(<PublishCard deploy={deploy()} />)
    await fireEvent.press(await screen.findByRole('button', { name: '갤러리에 공개' }))
    await fireEvent.changeText(screen.getByLabelText('공개 제목'), '제목')
    await fireEvent.changeText(screen.getByLabelText('공개 소개'), '소개')
    await fireEvent.press(screen.getAllByRole('button', { name: '갤러리에 공개' }).at(-1))
    expect(await screen.findByText('이미 공개 중입니다')).toBeTruthy()
    expect(screen.getByLabelText('공개 제목').props.value).toBe('제목')
    expect(galleryApi.mine).toHaveBeenCalledTimes(2)
  })

  test('공개 중: 배지·의견 수·제목·소개와 [갤러리에서 보기]는 상세 경로로 간다', async () => {
    galleryApi.mine.mockResolvedValue(MINE_ON)
    await render(<PublishCard deploy={deploy()} />)
    expect(await screen.findByText('내 서비스')).toBeTruthy()
    expect(screen.getByText('소개 글')).toBeTruthy()
    expect(screen.getByText('의견 2개')).toBeTruthy()
    expect(screen.getByText('운영 중')).toBeTruthy()
    await fireEvent.press(screen.getByRole('button', { name: '갤러리에서 보기' }))
    expect(mockPush).toHaveBeenCalledWith('/gallery/3')
  })

  test('공개 중에는 배포가 멈췄어도 수정·끄기가 있다', async () => {
    galleryApi.mine.mockResolvedValue({ ...MINE_ON, state: 'stopped' })
    await render(<PublishCard deploy={deploy({ status: 'stopped' })} />)
    expect(await screen.findByRole('button', { name: '수정' })).toBeTruthy()
    expect(screen.getByRole('button', { name: '공개 끄기' })).toBeTruthy()
    expect(screen.getByText('멈춤')).toBeTruthy()
  })

  test('수정: 공개 중인 값이 채워지고 바뀐 게 없으면 [저장]이 막힌다, 바꾸면 PUT', async () => {
    galleryApi.mine.mockResolvedValue(MINE_ON)
    galleryApi.publish.mockResolvedValue({})
    await render(<PublishCard deploy={deploy()} />)
    await fireEvent.press(await screen.findByRole('button', { name: '수정' }))
    expect(screen.getByLabelText('공개 제목').props.value).toBe('내 서비스')
    expect(screen.getByLabelText('공개 소개').props.value).toBe('소개 글')
    expect(screen.getByRole('button', { name: '저장' }).props.accessibilityState.disabled).toBe(true)
    await fireEvent.changeText(screen.getByLabelText('공개 제목'), '새 제목')
    expect(screen.getByRole('button', { name: '저장' }).props.accessibilityState.disabled).toBe(false)
    await fireEvent.press(screen.getByRole('button', { name: '저장' }))
    expect(galleryApi.publish).toHaveBeenCalledWith(7, { title: '새 제목', description: '소개 글' })
    expect(await screen.findByText('수정했습니다.')).toBeTruthy()
  })

  test('공개 끄기: 확인 창이 숨긴 의견도 지워진다고 말하고, [그대로 두기]는 아무것도 보내지 않는다', async () => {
    galleryApi.mine.mockResolvedValue(MINE_ON)
    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    await render(<PublishCard deploy={deploy()} />)
    await fireEvent.press(await screen.findByRole('button', { name: '공개 끄기' }))
    const [title, message, buttons] = Alert.alert.mock.calls.at(-1)
    expect(title).toBe('갤러리 공개를 끌까요?')
    expect(message).toBe('공개를 끄면 갤러리 목록에서 사라지고, 달린 의견(보이는 의견 2개, 숨긴 의견 포함)과 신고도 함께 지워집니다. 다시 켜면 처음부터 시작합니다.')
    expect(buttons.map((b) => b.text)).toEqual(['그대로 두기', '공개 끄기'])
    expect(galleryApi.unpublish).not.toHaveBeenCalled()
  })

  test('공개 끄기: 확인하면 DELETE 를 한 번 보내고 상태를 다시 받는다', async () => {
    galleryApi.mine.mockResolvedValueOnce(MINE_ON).mockResolvedValue(MINE_OFF)
    galleryApi.unpublish.mockResolvedValue({})
    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    await render(<PublishCard deploy={deploy()} />)
    await fireEvent.press(await screen.findByRole('button', { name: '공개 끄기' }))
    await pressAlert('공개 끄기')
    expect(galleryApi.unpublish).toHaveBeenCalledWith(7)
    expect(await screen.findByText('공개를 껐습니다.')).toBeTruthy()
    expect(await screen.findByRole('button', { name: '갤러리에 공개' })).toBeTruthy()
  })

  test('숨겨진 공개는 안내만 있고 수정·끄기·보기 버튼이 없다', async () => {
    galleryApi.mine.mockResolvedValue({ ...MINE_ON, hidden: true })
    await render(<PublishCard deploy={deploy()} />)
    expect(await screen.findByText('신고로 숨겨졌습니다. 공개 설정을 바꿀 수 없습니다')).toBeTruthy()
    expect(screen.getByText('내 서비스')).toBeTruthy()
    for (const name of ['수정', '공개 끄기', '갤러리에서 보기', '갤러리에 공개']) expect(screen.queryByRole('button', { name })).toBeNull()
  })

  test('? 도움말이 있고 레포·로그·계정은 나가지 않는다고 알린다', async () => {
    galleryApi.mine.mockResolvedValue(MINE_OFF)
    await render(<PublishCard deploy={deploy()} />)
    await fireEvent.press(await screen.findByRole('button', { name: '도움말: 갤러리 공개' }))
    expect(screen.getByText(/레포 주소·로그·계정 정보는 나가지 않습니다/)).toBeTruthy()
  })

  test('배포 상태가 바뀌면 내 공개 상태를 한 번만 다시 받고, 수정 창에 적던 글은 그대로 남는다', async () => {
    galleryApi.mine.mockResolvedValue(MINE_ON)
    const view = await render(<PublishCard deploy={deploy()} />)
    await fireEvent.press(await screen.findByRole('button', { name: '수정' }))
    await fireEvent.changeText(screen.getByLabelText('공개 제목'), '쓰던 제목')
    expect(galleryApi.mine).toHaveBeenCalledTimes(1)
    await view.rerender(<PublishCard deploy={deploy({ status: 'stopped' })} />)
    await waitFor(() => expect(galleryApi.mine).toHaveBeenCalledTimes(2))
    expect(screen.getByLabelText('공개 제목').props.value).toBe('쓰던 제목')
    await view.rerender(<PublishCard deploy={deploy({ status: 'stopped' })} />)
    expect(galleryApi.mine).toHaveBeenCalledTimes(2)
    expect(screen.getByLabelText('공개 제목').props.value).toBe('쓰던 제목')
  })

  test('같은 카드에서 옛 읽기가 새 읽기보다 늦게 끝나도 새 상태를 덮어쓰지 못한다 (읽기 번호)', async () => {
    const older = deferred()
    galleryApi.mine.mockReturnValueOnce(older.promise).mockResolvedValueOnce(MINE_ON)
    const view = await render(<PublishCard deploy={deploy()} />)
    await view.rerender(<PublishCard deploy={deploy({ status: 'stopped' })} />)
    expect(await screen.findByText('내 서비스')).toBeTruthy()
    await act(async () => { older.resolve(MINE_OFF) })
    expect(screen.getByText('내 서비스')).toBeTruthy()
    expect(screen.queryByText('실행 중인 배포만 공개할 수 있습니다')).toBeNull()
    expect(galleryApi.mine).toHaveBeenCalledTimes(2)
  })

  test('요청이 가는 동안 로그아웃하면 끝난 뒤에 공개 상태를 다시 받지 않는다', async () => {
    galleryApi.mine.mockResolvedValue(MINE_OFF)
    const pending = deferred()
    galleryApi.publish.mockReturnValue(pending.promise)
    const view = await render(<PublishCard deploy={deploy()} />)
    await fireEvent.press(await screen.findByRole('button', { name: '갤러리에 공개' }))
    await fireEvent.changeText(screen.getByLabelText('공개 제목'), '제목')
    await fireEvent.changeText(screen.getByLabelText('공개 소개'), '소개')
    await fireEvent.press(screen.getAllByRole('button', { name: '갤러리에 공개' }).at(-1))
    expect(galleryApi.mine).toHaveBeenCalledTimes(1)
    mockAuth.status = 'signed_out'
    await view.rerender(<PublishCard deploy={deploy()} />)
    await act(async () => { pending.resolve({}) })
    expect(galleryApi.mine).toHaveBeenCalledTimes(1)
  })

  test('배포 번호가 바뀌어 카드를 새로 만들면 이전 배포의 응답을 버린다 (다른 배포 상태가 새지 않는다)', async () => {
    const first = deferred()
    galleryApi.mine.mockReturnValueOnce(first.promise).mockResolvedValueOnce(MINE_OFF)
    const view = await render(<PublishCard key={7} deploy={deploy()} />)
    await view.rerender(<PublishCard key={8} deploy={deploy({ d_id: 8 })} />)
    await act(async () => { first.resolve(MINE_ON) })
    expect(await screen.findByRole('button', { name: '갤러리에 공개' })).toBeTruthy()
    expect(screen.queryByText('내 서비스')).toBeNull()
    expect(galleryApi.mine).toHaveBeenNthCalledWith(2, 8)
  })

  test('로그아웃으로 바뀌면 받아 둔 공개 상태를 비운다', async () => {
    galleryApi.mine.mockResolvedValue(MINE_ON)
    const view = await render(<PublishCard deploy={deploy()} />)
    expect(await screen.findByText('내 서비스')).toBeTruthy()
    mockAuth.status = 'signed_out'
    await view.rerender(<PublishCard deploy={deploy()} />)
    expect(screen.queryByText('내 서비스')).toBeNull()
    expect(screen.getByText('로그인하면 공개할 수 있습니다')).toBeTruthy()
  })

  test('사라진 카드의 늦은 응답이 와도 읽기를 다시 부르지 않고 끝난다 (React 19 는 언마운트 경고가 없어 호출 수만 본다)', async () => {
    const pending = deferred()
    galleryApi.mine.mockReturnValue(pending.promise)
    const view = await render(<PublishCard deploy={deploy()} />)
    await view.unmount()
    await act(async () => { pending.resolve(MINE_ON) })
    expect(galleryApi.mine).toHaveBeenCalledTimes(1)
  })
})
