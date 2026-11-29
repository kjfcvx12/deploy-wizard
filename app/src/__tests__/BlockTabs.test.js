import { render, screen, fireEvent } from '@testing-library/react-native'
import BlockTabs from '../components/accounts/BlockTabs'

const b = (c_id, label) => ({ c_id, label, aws: null, github: null })
const TWO = [b(1, '운영 계정'), b(2, '개발 계정')]

const show = (props) => render(<BlockTabs blocks={TWO} selectedId={1} pickedId={null} busy={false} onSelect={jest.fn()} onAdd={jest.fn()} {...props} />)

describe('BlockTabs', () => {
  test('블록 0개: 채운 추가 버튼만, 1개: 기본 추가 버튼만 - 탭은 없다', async () => {
    const onAdd = jest.fn()
    const { rerender } = await show({ blocks: [], selectedId: undefined, onAdd })
    expect(screen.queryAllByRole('tab')).toHaveLength(0)
    await fireEvent.press(screen.getByRole('button', { name: '＋ 블록 추가' }))
    expect(onAdd).toHaveBeenCalledTimes(1)
    await rerender(<BlockTabs blocks={[b(1, '운영 계정')]} selectedId={1} pickedId={null} busy={false} onSelect={jest.fn()} onAdd={onAdd} />)
    expect(screen.queryAllByRole('tab')).toHaveLength(0)
    expect(screen.getByText('＋ 블록 추가')).toBeTruthy()
  })

  test('둘 이상: 탭마다 이름과 선택 상태를 알리고, 누르면 그 블록 번호로 부른다', async () => {
    const onSelect = jest.fn()
    await show({ onSelect })
    const tabs = screen.getAllByRole('tab')
    expect(tabs).toHaveLength(2)
    expect(screen.getByTestId('block-tab-1')).toBeSelected()
    expect(screen.getByTestId('block-tab-2')).not.toBeSelected()
    await fireEvent.press(screen.getByTestId('block-tab-2'))
    expect(onSelect).toHaveBeenCalledWith(2)
  })

  test('선택한 블록은 점과 접근성 이름으로 알린다', async () => {
    await show({ pickedId: 2 })
    expect(screen.getByTestId('block-tab-picked-2')).toBeTruthy()
    expect(screen.queryByTestId('block-tab-picked-1')).toBeNull()
    expect(screen.getByTestId('block-tab-2').props.accessibilityLabel).toBe('개발 계정, 새 배포용으로 선택됨')
  })

  test('작업 중이면 탭과 ＋ 가 잠긴다', async () => {
    const onSelect = jest.fn()
    const onAdd = jest.fn()
    await show({ busy: true, onSelect, onAdd })
    await fireEvent.press(screen.getByTestId('block-tab-2'))
    await fireEvent.press(screen.getByRole('button', { name: '＋ 블록 추가' }))
    expect(onSelect).not.toHaveBeenCalled()
    expect(onAdd).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: '＋ 블록 추가' })).toBeDisabled()
  })

  test('도움말(?)은 항상 있고, 블록이 없을 때만 시작 안내가 덧붙는다', async () => {
    const { rerender } = await show({ blocks: [], selectedId: undefined })
    await fireEvent.press(screen.getByRole('button', { name: '도움말: 계정 연결 화면' }))
    expect(screen.getByText(/아직 블록이 없습니다/)).toBeTruthy()
    await fireEvent.press(screen.getByRole('button', { name: '도움말 닫기: 계정 연결 화면' }))
    await rerender(<BlockTabs blocks={TWO} selectedId={1} pickedId={null} busy={false} onSelect={jest.fn()} onAdd={jest.fn()} />)
    await fireEvent.press(screen.getByRole('button', { name: '도움말: 계정 연결 화면' }))
    expect(screen.queryByText(/아직 블록이 없습니다/)).toBeNull()
    expect(screen.getByText(/탭의 점/)).toBeTruthy()
  })
})
