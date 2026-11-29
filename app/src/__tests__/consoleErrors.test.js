import { render, screen, fireEvent, within } from '@testing-library/react-native'
import { CONSOLE_ERRORS, CONSOLE_ERRORS_NOTE, CONSOLE_ERRORS_TITLE } from '../accounts/consoleErrors'
import AwsGuide from '../components/accounts/AwsGuide'

jest.mock('expo-clipboard', () => ({ setStringAsync: jest.fn() }))
jest.mock('../api', () => ({ BASE_URL: 'http://localhost:8081', accountApi: { connectAws: jest.fn() } }))

const SETUP = {
  a_id: 7, label: '운영 계정', external_id: 'EXT-SECRET', our_account_id: '111122223333',
  template_download_url: '/api/accounts/aws/template', stack_create_url: 'https://ap-northeast-2.console.aws.amazon.com/cloudformation/home#/stacks/create',
}
const QSETUP = { ...SETUP, quick_create_url: 'https://ap-northeast-2.console.aws.amazon.com/cloudformation/home#/stacks/create/review?templateURL=x' }
const guide = (props = {}) => render(<AwsGuide setup={SETUP} busy={false} error="" onSubmit={jest.fn()} onClose={jest.fn()} {...props} />)
const toggle = () => screen.getByRole('button', { name: '운영 계정 영어 오류 도움말' })
const text = (v) => typeof v === 'string' && v.trim().length > 0

describe('콘솔 영어 오류 목록', () => {
  test('여섯 항목이고 id 가 겹치지 않으며 모든 칸이 비어 있지 않다', () => {
    expect(CONSOLE_ERRORS).toHaveLength(6)
    expect(new Set(CONSOLE_ERRORS.map((e) => e.id)).size).toBe(6)
    expect(text(CONSOLE_ERRORS_TITLE) && text(CONSOLE_ERRORS_NOTE)).toBe(true)
    for (const item of CONSOLE_ERRORS) {
      expect(Object.keys(item).sort()).toEqual(['action', 'examples', 'id', 'meaning'])
      expect(item.examples.length).toBeGreaterThan(0)
      expect(item.examples.every(text)).toBe(true)
      expect(text(item.id) && text(item.meaning) && text(item.action)).toBe(true)
    }
  })
})

describe('AWS 연결 안내 - 영어 오류 도움말', () => {
  test('접혀 있다가 누르면 예시 문구 · 뜻 · 할 일이 모두 보이고, 다시 누르면 접힌다', async () => {
    await guide()
    expect(toggle().props.accessibilityState).toMatchObject({ expanded: false })
    expect(screen.queryByText('AlreadyExistsException')).toBeNull()
    expect(screen.queryByText(CONSOLE_ERRORS_NOTE)).toBeNull()
    await fireEvent.press(toggle())
    expect(toggle().props.accessibilityState).toMatchObject({ expanded: true })
    expect(screen.getByText(CONSOLE_ERRORS_NOTE)).toBeTruthy()
    const items = screen.getAllByTestId('console-error-item')
    expect(items).toHaveLength(CONSOLE_ERRORS.length)
    CONSOLE_ERRORS.forEach((entry, i) => {
      const view = within(items[i])
      for (const example of entry.examples) expect(view.getByText(example)).toBeTruthy()
      expect(view.getByText(`뜻: ${entry.meaning}`)).toBeTruthy()
      expect(view.getByText(`할 일: ${entry.action}`)).toBeTruthy()
    })
    await fireEvent.press(toggle())
    expect(screen.queryByText('AlreadyExistsException')).toBeNull()
  })

  test('도움말은 안내 단계 수에 들어가지 않는다 (7단계 그대로)', async () => {
    await guide()
    expect(screen.getAllByTestId('guide-step')).toHaveLength(7)
  })

  test('빠른 방법이 있어도 도움말이 보이고, 직접 하기를 접어 둔 채로 열린다', async () => {
    await guide({ setup: QSETUP })
    expect(screen.getByText('빠른 방법')).toBeTruthy()
    expect(screen.queryByText('템플릿 내려받기')).toBeNull()
    await fireEvent.press(toggle())
    expect(screen.getAllByTestId('console-error-item')).toHaveLength(CONSOLE_ERRORS.length)
    expect(screen.getAllByTestId('guide-step')).toHaveLength(3)
  })

  test('이어서 하기(resume)에는 없다', async () => {
    await guide({ setup: { a_id: 7, label: '운영 계정' }, resume: true })
    expect(screen.queryByTestId('console-error-help')).toBeNull()
  })

  test('ExternalId 는 도움말을 펼쳐도 접근성 값에 실리지 않는다', async () => {
    await guide({ setup: QSETUP })
    await fireEvent.press(toggle())
    expect(JSON.stringify(screen.toJSON())).not.toMatch(/accessibility[A-Za-z]*":"[^"]*EXT-SECRET/)
  })
})
