import { render, screen } from '@testing-library/react-native'
import { NEED_AWS_TEXT, blockLabel, deployBlockedText, pickerBlocks, serverAwsAllowed } from '../accountsServerAws'
import ConnectionPicker from '../components/ConnectionPicker'
import AdvicePanel from '../components/AdvicePanel'

jest.mock('expo-router', () => ({ useRouter: () => ({ push: jest.fn() }) }))

const aws = { status: 'verified', aws_account_id: '123456789012' }
const github = { status: 'active', account_login: 'octo' }

describe('서버 계정 허락에 따른 새 배포 선택지', () => {
  test('허락 여부는 false 가 분명할 때만 막는다', () => {
    expect(serverAwsAllowed({ allowed: true })).toBe(true)
    expect(serverAwsAllowed({ allowed: false })).toBe(false)
    expect(serverAwsAllowed(null)).toBe(true)
    expect(serverAwsAllowed({})).toBe(true)
  })

  test('허락이 없으면 AWS 가 확인된 블록만 고를 수 있다', () => {
    const blocks = [{ c_id: 1, aws }, { c_id: 2, github }, { c_id: 3, aws: { status: 'pending' } }]
    expect(pickerBlocks(blocks, true).map((b) => b.c_id)).toEqual([1, 2])
    expect(pickerBlocks(blocks, false).map((b) => b.c_id)).toEqual([1])
    expect(pickerBlocks(null, false)).toEqual([])
  })

  test('블록 이름은 허락이 있을 때만 개발 계정을 말한다', () => {
    expect(blockLabel({ label: '운영', github }, true)).toBe('운영 — AWS 개발 계정 · GitHub octo')
    expect(blockLabel({ label: '운영', github }, false)).toBe('운영 — AWS 연결 전 · GitHub octo')
  })

  test('허락이 없고 고른 AWS 계정도 없을 때만 배포를 막는다', () => {
    expect(deployBlockedText(false, '')).toBe(NEED_AWS_TEXT)
    expect(deployBlockedText(false, '7')).toBe('')
    expect(deployBlockedText(true, '')).toBe('')
  })

  test('ConnectionPicker: 허락이 없으면 "연결 안 함"을 그리지 않는다', async () => {
    const blocks = [{ c_id: 1, label: '운영', aws, github }]
    await render(<ConnectionPicker connections={blocks} value="1" onChange={jest.fn()} serverAllowed={false} />)
    expect(screen.queryByText(/연결 안 함/)).toBeNull()
    expect(screen.getByText(/운영 — AWS 123456789012/)).toBeTruthy()
  })

  test('ConnectionPicker: 허락이 있으면 "연결 안 함"이 보인다', async () => {
    const blocks = [{ c_id: 1, label: '운영', aws, github }]
    await render(<ConnectionPicker connections={blocks} value="" onChange={jest.fn()} />)
    expect(screen.getByText(/연결 안 함/)).toBeTruthy()
  })

  test('AdvicePanel: blockedText 가 있으면 배포 버튼이 막히고 이유가 보인다', async () => {
    const advice = { language: 'node', support_level: 'official', tier: 'basic', confidence: 'high', reasons: [], needs: [], unknowns: [], fullstack: null }
    await render(<AdvicePanel advice={advice} busy={false} onDeploy={jest.fn()} onReset={jest.fn()} appMode="" onAppModeChange={jest.fn()} blockedText={NEED_AWS_TEXT} />)
    expect(screen.getByText(NEED_AWS_TEXT)).toBeTruthy()
    expect(screen.getByRole('button', { name: '이 레포로 배포' }).props.accessibilityState.disabled).toBe(true)
  })
})
