import { render, screen, fireEvent, within } from '@testing-library/react-native'
import AddBlockForm from '../components/accounts/AddBlockForm'

const input = () => screen.getByLabelText('블록 이름')
const btn = (name) => screen.getByRole('button', { name })

const form = async (props = {}) => {
  const onSubmit = jest.fn()
  const onCancel = jest.fn()
  await render(<AddBlockForm busy={false} onSubmit={onSubmit} onCancel={onCancel} {...props} />)
  return { onSubmit, onCancel }
}

describe('블록 추가 팝업 (AddBlockForm)', () => {
  test('팝업(Modal) 안에 제목·이름 칸·취소·추가가 있고 이름 칸은 자동으로 포커스된다', async () => {
    await form()
    const modal = screen.getByTestId('form-modal')
    expect(within(modal).getByRole('header', { name: '연결 블록 추가' })).toBeTruthy()
    expect(input().props.autoFocus).toBe(true)
    expect(btn('취소')).toBeEnabled()
    expect(btn('추가')).toBeDisabled()
  })

  test('공백을 지운 이름으로 onSubmit 을 한 번 부르고, 비었거나 공백뿐이면 보내지 않는다', async () => {
    const { onSubmit } = await form()
    await fireEvent.press(screen.getByText('추가'))
    await fireEvent.changeText(input(), '   ')
    await fireEvent.press(screen.getByText('추가'))
    await fireEvent(input(), 'submitEditing')
    expect(onSubmit).not.toHaveBeenCalled()
    await fireEvent.changeText(input(), '  운영 계정 ')
    expect(btn('추가')).toBeEnabled()
    await fireEvent.press(screen.getByText('추가'))
    expect(onSubmit).toHaveBeenCalledTimes(1)
    expect(onSubmit).toHaveBeenCalledWith('운영 계정')
  })

  test('작업 중(busy)이면 추가·취소·닫기·뒤로 가기·완료 키가 모두 막힌다', async () => {
    const { onSubmit, onCancel } = await form({ busy: true })
    await fireEvent.changeText(input(), '운영 계정')
    expect(btn('추가')).toBeDisabled()
    expect(btn('취소')).toBeDisabled()
    expect(btn('블록 추가 닫기')).toBeDisabled()
    await fireEvent(input(), 'submitEditing')
    await fireEvent(screen.getByTestId('form-modal'), 'requestClose')
    expect(onSubmit).not.toHaveBeenCalled()
    expect(onCancel).not.toHaveBeenCalled()
  })

  test('취소·닫기·뒤로 가기(onRequestClose)는 onCancel 만 부른다', async () => {
    const { onSubmit, onCancel } = await form()
    await fireEvent.changeText(input(), '운영 계정')
    await fireEvent.press(btn('취소'))
    await fireEvent.press(btn('블록 추가 닫기'))
    await fireEvent(screen.getByTestId('form-modal'), 'requestClose')
    expect(onCancel).toHaveBeenCalledTimes(3)
    expect(onSubmit).not.toHaveBeenCalled()
  })

  test('error 가 있으면 팝업 안에 보인다', async () => {
    await form({ error: '이미 같은 이름의 블록이 있습니다' })
    expect(within(screen.getByTestId('form-modal')).getByText('이미 같은 이름의 블록이 있습니다')).toBeTruthy()
  })
})
