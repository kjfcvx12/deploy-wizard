import { StyleSheet } from 'react-native'
import { render, screen, fireEvent } from '@testing-library/react-native'
import NotificationKinds from '../components/ops/NotificationKinds'
import { NOTIFICATION_KIND_LABEL, NOTIFICATION_KINDS } from '../ops/constants'
import { KIND_HINT } from '../ops/notificationSettings'

const ALL = [...NOTIFICATION_KINDS]
const LABELS = Object.values(NOTIFICATION_KIND_LABEL)
const FOOT = '끈 종류는 앱 안 알림 목록에도 남지 않습니다'

const draw = async (props = {}) => {
  const onToggle = jest.fn()
  const view = await render(<NotificationKinds kinds={ALL} busy={false} onToggle={onToggle} {...props} />)
  return { onToggle, ...view }
}
const tile = (label) => screen.getByRole('switch', { name: `${label} 알림` })

describe('알림 종류 - 타일', () => {
  test('7개 종류가 switch 로 그려지고 이름은 "<라벨> 알림" 이다', async () => {
    await draw()
    expect(screen.getAllByRole('switch')).toHaveLength(7)
    for (const label of LABELS) expect(tile(label)).toBeTruthy()
    expect(screen.getByRole('header', { name: '받을 알림' })).toBeTruthy()
  })

  test('켜진 종류만 checked 다', async () => {
    await draw({ kinds: ['deploy_failed', 'new_commit'] })
    expect(tile('배포 실패').props.accessibilityState.checked).toBe(true)
    expect(tile('새 커밋').props.accessibilityState.checked).toBe(true)
    expect(tile('문제 감지').props.accessibilityState.checked).toBe(false)
  })

  test('타일을 누르면 onToggle(kind) 를 한 번 부른다', async () => {
    const { onToggle } = await draw()
    await fireEvent.press(tile('복구 완료'))
    expect(onToggle).toHaveBeenCalledTimes(1)
    expect(onToggle).toHaveBeenCalledWith('incident_recovered')
  })

  test('busy 면 모든 타일이 busy 상태다 (잠금은 부모가 맡는다)', async () => {
    await draw({ busy: true })
    for (const label of LABELS) expect(tile(label).props.accessibilityState.busy).toBe(true)
  })

  test('타일 높이는 44 이상이다', async () => {
    await draw()
    const style = StyleSheet.flatten(tile('문제 감지').props.style)
    expect(style.minHeight).toBeGreaterThanOrEqual(44)
  })
})

describe('알림 종류 - 설명은 ? 팝업 안', () => {
  test('처음에는 설명 글이 안 보이고 accessibilityHint 로는 항상 있다', async () => {
    await draw()
    expect(screen.queryByText(new RegExp(KIND_HINT.incident_opened))).toBeNull()
    expect(tile('문제 감지').props.accessibilityHint).toBe(KIND_HINT.incident_opened)
    expect(screen.queryByText('설명 보기')).toBeNull()
  })

  test('제목 옆 ? 를 누르면 7줄 설명과 끈 종류 안내가 모두 팝업에 보인다', async () => {
    await draw()
    await fireEvent.press(screen.getByRole('button', { name: '도움말: 받을 알림' }))
    for (const kind of NOTIFICATION_KINDS) {
      expect(screen.getByText(`${NOTIFICATION_KIND_LABEL[kind]} — ${KIND_HINT[kind]}`)).toBeTruthy()
    }
    expect(screen.getByText(FOOT)).toBeTruthy()
  })

  test('닫으면 설명이 사라지고, 끈 종류 안내도 화면에는 없다', async () => {
    await draw()
    expect(screen.queryByText(FOOT)).toBeNull()
    await fireEvent.press(screen.getByRole('button', { name: '도움말: 받을 알림' }))
    await fireEvent.press(screen.getByRole('button', { name: '도움말 닫기: 받을 알림' }))
    expect(screen.queryByText(new RegExp(KIND_HINT.incident_opened))).toBeNull()
    expect(screen.queryByText(FOOT)).toBeNull()
  })

  test('? 버튼은 44pt 이상이고 누른다고 종류가 바뀌지 않는다', async () => {
    const { onToggle } = await draw()
    const help = screen.getByRole('button', { name: '도움말: 받을 알림' })
    expect(StyleSheet.flatten(help.props.style).height).toBeGreaterThanOrEqual(44)
    await fireEvent.press(help)
    expect(onToggle).not.toHaveBeenCalled()
  })
})
