import { render, screen, fireEvent, waitFor } from '@testing-library/react-native'
import { nickApi } from '../gallery/api'
import NickRow from '../auth/NickRow'

jest.mock('../gallery/api', () => ({ nickApi: { get: jest.fn(), put: jest.fn() } }))

beforeEach(() => {
  nickApi.get.mockReset().mockResolvedValue({ nick: '익명-3fa9c', is_custom: false })
  nickApi.put.mockReset()
})

describe('내 정보 별명 줄', () => {
  test('줄에 자동 별명이 보이고, 눌러 펼쳐 저장하면 서버 값으로 바뀐다', async () => {
    nickApi.put.mockResolvedValue({ nick: '나의별명', is_custom: true })
    await render(<NickRow />)
    expect(await screen.findByText('익명-3fa9c (자동)')).toBeTruthy()
    expect(screen.queryByLabelText('갤러리 별명 입력')).toBeNull()
    await fireEvent.press(screen.getByRole('button', { name: '갤러리 별명' }))
    await fireEvent.changeText(screen.getByLabelText('갤러리 별명 입력'), '  나의별명 ')
    await fireEvent.press(screen.getByRole('button', { name: '저장' }))
    await waitFor(() => expect(nickApi.put).toHaveBeenCalledWith('나의별명'))
    expect(await screen.findByText('나의별명')).toBeTruthy()
    expect(screen.getByText('별명을 저장했습니다.')).toBeTruthy()
  })

  test('한 글자는 요청 없이 안내, 서버 400 문구는 그대로, 자동이면 [초기화]는 막힘', async () => {
    nickApi.put.mockRejectedValue(Object.assign(new Error('별명에 이메일을 쓸 수 없습니다'), { status: 400 }))
    await render(<NickRow />)
    await screen.findByText('익명-3fa9c (자동)')
    await fireEvent.press(screen.getByRole('button', { name: '갤러리 별명' }))
    expect(screen.getByRole('button', { name: '초기화' }).props.accessibilityState?.disabled).toBe(true)
    await fireEvent.changeText(screen.getByLabelText('갤러리 별명 입력'), '가')
    await fireEvent.press(screen.getByRole('button', { name: '저장' }))
    expect(nickApi.put).not.toHaveBeenCalled()
    expect(screen.getByText('별명은 2~20자로 적어 주세요')).toBeTruthy()
    await fireEvent.changeText(screen.getByLabelText('갤러리 별명 입력'), 'a@b.c')
    await fireEvent.press(screen.getByRole('button', { name: '저장' }))
    expect(await screen.findByText('별명에 이메일을 쓸 수 없습니다')).toBeTruthy()
  })
})
