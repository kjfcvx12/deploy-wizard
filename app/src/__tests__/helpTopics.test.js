import { StyleSheet } from 'react-native'
import { render, screen, fireEvent, within } from '@testing-library/react-native'
import HelpButton from '../components/common/HelpButton'
import SettingSwitch from '../components/SettingSwitch'
import * as topics from '../helpTopics'

// 주제 모양을 가진 항목만 모은다 (topic + title + lines 또는 intro/missing)
const entries = Object.entries(topics).filter(([, value]) => value && typeof value === 'object' && !Array.isArray(value) && 'topic' in value)

describe('도움말 글 모음 (helpTopics)', () => {
  test('항목이 있고, 주제·제목은 비어 있지 않으며, 줄은 모두 글이 있는 문자열이다', () => {
    expect(entries.length).toBeGreaterThanOrEqual(10)
    for (const [name, value] of entries) {
      expect([name, typeof value.topic, value.topic.trim() !== '']).toEqual([name, 'string', true])
      expect([name, typeof value.title, value.title.trim() !== '']).toEqual([name, 'string', true])
      const lines = value.lines || [value.intro, value.missing]
      expect(lines.length).toBeGreaterThan(0)
      for (const line of lines) expect([name, typeof line, line.trim() !== '']).toEqual([name, 'string', true])
    }
  })

  test('한 항목 안에서 같은 줄이 두 번 나오지 않는다 (줄 글이 React key 다)', () => {
    for (const [name, value] of entries) {
      const lines = value.lines || [value.intro, value.missing]
      expect([name, new Set(lines).size]).toEqual([name, lines.length])
    }
  })

  test('주제 이름은 명사형이고 물음표·마침표로 끝나지 않는다', () => {
    for (const [name, value] of entries) {
      expect([name, /[?？.。]$/.test(value.topic)]).toEqual([name, false])
      expect([name, /[?？.。]$/.test(value.title)]).toEqual([name, false])
    }
  })

  test('받을 알림 설명은 종류마다 한 줄 + 끈 종류 안내이고, 푸시 설명에는 모든 기기 안내가 따라온다', () => {
    expect(topics.NOTIFY_KINDS_HELP.lines).toHaveLength(9)
    expect(topics.NOTIFY_KINDS_HELP.lines.at(-1)).toBe('끈 종류는 앱 안 알림 목록에도 남지 않습니다')
    expect(topics.NOTIFY_PUSH_LINES.at(-1)).toBe('이 설정은 모든 기기에 적용됩니다')
  })
})

describe('환경변수 도움말 문단', () => {
  test('변수가 있으면 머리말 + 못 찾은 변수 안내, 대기 중인 빈 목록이면 안내만', () => {
    expect(topics.envHelpLines(false)).toEqual([topics.ENV_HELP.intro, topics.ENV_HELP.missing])
    expect(topics.envHelpLines(true)).toEqual([topics.ENV_HELP.missing])
  })
})

describe('HelpButton (공용)', () => {
  test('접근성 이름은 "도움말: <주제>", 눌림 영역 44pt, 처음에는 팝업이 없다', async () => {
    await render(<HelpButton topic="예시" title="예시 제목" lines={['첫 줄', '둘째 줄']} />)
    const button = screen.getByRole('button', { name: '도움말: 예시' })
    const style = StyleSheet.flatten(button.props.style)
    expect(style.width).toBeGreaterThanOrEqual(44)
    expect(style.height).toBeGreaterThanOrEqual(44)
    expect(screen.queryByTestId('form-modal')).toBeNull()
  })

  test('누르면 제목과 한 줄 한 문단이 보이고, 닫기와 뒤로 가기로 닫힌다', async () => {
    await render(<HelpButton topic="예시" title="예시 제목" lines={['첫 줄', '둘째 줄']} />)
    await fireEvent.press(screen.getByRole('button', { name: '도움말: 예시' }))
    const modal = screen.getByTestId('form-modal')
    expect(within(modal).getByText('예시 제목')).toBeTruthy()
    expect(within(modal).getByText('첫 줄')).toBeTruthy()
    expect(within(modal).getByText('둘째 줄')).toBeTruthy()
    await fireEvent.press(screen.getByRole('button', { name: '도움말 닫기: 예시' }))
    expect(screen.queryByTestId('form-modal')).toBeNull()
    await fireEvent.press(screen.getByRole('button', { name: '도움말: 예시' }))
    await fireEvent(screen.getByTestId('form-modal'), 'requestClose')
    expect(screen.queryByTestId('form-modal')).toBeNull()
  })

  test('제목을 주지 않으면 주제가 제목이다', async () => {
    await render(<HelpButton topic="주제만" lines={['글']} />)
    await fireEvent.press(screen.getByRole('button', { name: '도움말: 주제만' }))
    expect(within(screen.getByTestId('form-modal')).getByText('주제만')).toBeTruthy()
  })
})

describe('SettingSwitch 의 도움말', () => {
  const draw = (props) => render(
    <SettingSwitch title="예시 설정" description="설명 글" value={false} busy={false} accessibilityLabel="예시 설정" onToggle={props?.onToggle || jest.fn()} {...props} />,
  )

  test('helpLines 가 없으면 설명이 그대로 보이고 ? 는 없다', async () => {
    await draw()
    expect(screen.getByText('설명 글')).toBeTruthy()
    expect(screen.queryByRole('button', { name: '도움말: 예시 설정' })).toBeNull()
  })

  test('helpLines 가 있으면 설명은 ? 팝업에 있고, 스위치의 접근성 힌트로는 남는다', async () => {
    const onToggle = jest.fn()
    await draw({ helpLines: ['설명 글'], onToggle })
    expect(screen.queryByText('설명 글')).toBeNull()
    expect(screen.getByRole('switch', { name: '예시 설정' }).props.accessibilityHint).toBe('설명 글')
    await fireEvent.press(screen.getByRole('button', { name: '도움말: 예시 설정' }))
    expect(screen.getByText('설명 글')).toBeTruthy()
    expect(onToggle).not.toHaveBeenCalled()
  })
})
