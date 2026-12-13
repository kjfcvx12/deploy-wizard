import { Alert, AppState, ScrollView } from 'react-native'
import { render, screen, fireEvent, act } from '@testing-library/react-native'
import { deployApi, envApi, incidentApi, pricingApi } from '../api'
import DeployDetail from '../../app/deploys/[d_id]'
import { dbDeleteResult, dbPolicyLabel } from '../databaseLogic'

const mockReplace = jest.fn()
const mockDismissTo = jest.fn()
const mockPush = jest.fn()
const mockBack = jest.fn()
jest.mock('expo-router', () => {
  const React = require('react')
  return {
    useRouter: () => ({ replace: mockReplace, dismissTo: mockDismissTo, canGoBack: () => true, push: mockPush, back: mockBack }),
    useLocalSearchParams: () => ({ d_id: '7' }),
    Stack: { Screen: () => null },
    useFocusEffect: (effect) => { React.useEffect(() => effect(), [effect]) },
  }
})
jest.mock('expo-clipboard', () => ({ setStringAsync: jest.fn() }))
// 갤러리 공개 카드는 로그아웃 상태로 두어 서버를 부르지 않게 한다
jest.mock('../auth/AuthProvider', () => ({ useAuth: () => ({ status: 'signed_out', config: null }) }))
jest.mock('../api', () => ({
  deployApi: {
    getOne: jest.fn(), getLogs: jest.fn(), getIssues: jest.fn(), getHealth: jest.fn(),
    redeploy: jest.fn(), stop: jest.fn(), start: jest.fn(), remove: jest.fn(), answerDatabase: jest.fn(), stopDatabase: jest.fn(),
  },
  envApi: { getAll: jest.fn(), put: jest.fn(), clearValue: jest.fn(), continueDeploy: jest.fn() },
  incidentApi: { getOne: jest.fn() },
  pricingApi: { estimate: jest.fn() },
}))

const HOST = 'dw-db-7.abcdefghijkl.ap-northeast-2.rds.amazonaws.com'
const DB = { d_id: 7, engine: 'postgres', state: 'available', endpoint: HOST, port: 5432, delete_policy: 'snapshot', snapshot_id: null }
const base = {
  d_id: 7, repo_url: 'https://github.com/acme/api', branch: 'main', commit_sha: 'abcdef1234567', language: 'Node.js',
  app_dir: '.', support_level: 'official', fix_count: 0, status: 'running', endpoint: 'https://x.ecs.ap-northeast-2.on.aws',
  error_step: null, error_msg: null, explain: null, dockerfile: null, dockerfile_source: 'template_rule', port: 3000,
  service_arn: 'arn:aws:ecs:x', image_uri: 'img:1', db_mode: 'create', database: DB,
}
const asking = { ...base, status: 'needs_input', endpoint: null, db_mode: null, database: { ...DB, state: 'detected', endpoint: null, port: null } }

let current
beforeEach(() => {
  jest.useFakeTimers()
  mockReplace.mockClear()
  mockDismissTo.mockClear()
  current = base
  for (const fn of Object.values(deployApi)) fn.mockReset()
  deployApi.getOne.mockImplementation(async () => current)
  deployApi.getLogs.mockResolvedValue([])
  deployApi.getIssues.mockResolvedValue([])
  deployApi.getHealth.mockResolvedValue({ health: 'healthy' })
  for (const fn of Object.values(envApi)) fn.mockReset()
  envApi.getAll.mockResolvedValue([])
  incidentApi.getOne.mockReset()
  pricingApi.estimate.mockReset().mockResolvedValue({ components: [] })
  jest.spyOn(AppState, 'addEventListener').mockImplementation(() => ({ remove: jest.fn() }))
  jest.spyOn(console, 'error')
})

afterEach(() => {
  expect(console.error).not.toHaveBeenCalled()
  jest.useRealTimers()
  jest.restoreAllMocks()
})

const open = async (deploy = base) => {
  current = deploy
  await render(<DeployDetail />)
  await screen.findByText('acme/api')
}
const flush = async () => { await act(async () => {}) }
const radio = (policy) => screen.getByRole('radio', { name: dbPolicyLabel(policy) })

describe('상세 화면: DB 질문 (needs_input)', () => {
  test('아직 답하지 않았으면 질문 카드와 안내만 보이고 환경변수 카드는 숨는다', async () => {
    await open(asking)
    expect(screen.getByText('DB를 만들지 먼저 골라 주세요. 고른 뒤 이어서 배포합니다.')).toBeTruthy()
    expect(screen.getByText('이 앱은 PostgreSQL을 쓰는 것 같아요')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'DB 만들기' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'DB 없이 계속' })).toBeTruthy()
    expect(screen.queryByText('환경변수 입력이 필요합니다. 아래에서 값을 입력하거나 건너뛴 뒤 [이어서 배포]를 누르세요.')).toBeNull()
    expect(envApi.getAll).not.toHaveBeenCalled()
    // 감지만 된 DB 는 DB 카드가 아니라 질문 카드로 다룬다
    expect(screen.queryByTestId('database-card')).toBeNull()
  })

  test.each(['none', 'create'])('db_mode 가 %s 이면 DB 를 다시 묻지 않고 환경변수 카드가 보인다', async (mode) => {
    await open({ ...asking, db_mode: mode })
    expect(screen.queryByTestId('database-question')).toBeNull()
    expect(screen.getByText('환경변수 입력이 필요합니다. 아래에서 값을 입력하거나 건너뛴 뒤 [이어서 배포]를 누르세요.')).toBeTruthy()
    expect(envApi.getAll).toHaveBeenCalled()
  })

  test('[DB 만들기]: 서버가 준 배포로 바꾸고 안내 글을 보인다', async () => {
    // 서버가 답을 받은 뒤에는 다시 읽어도 새 상태가 온다
    const next = { ...asking, status: 'provisioning_db', db_mode: 'create' }
    deployApi.answerDatabase.mockImplementation(async () => { current = next; return { deploy: next, message: 'DB를 만듭니다. 몇 분 걸려요.' } })
    await open(asking)
    await fireEvent.press(screen.getByRole('radio', { name: dbPolicyLabel('keep') }))
    await fireEvent.press(screen.getByRole('button', { name: 'DB 만들기' }))
    await flush()
    expect(deployApi.answerDatabase).toHaveBeenCalledWith(7, { mode: 'create', delete_policy: 'keep' })
    expect(screen.getByText('DB를 만듭니다. 몇 분 걸려요.')).toBeTruthy()
    expect(screen.queryByTestId('database-question')).toBeNull()
    expect(screen.getByText('DB 준비 중')).toBeTruthy()
  })

  test('[DB 없이 계속]은 mode none 만 보낸다', async () => {
    const next = { ...asking, status: 'deploying', db_mode: 'none' }
    deployApi.answerDatabase.mockImplementation(async () => { current = next; return { deploy: next, message: '' } })
    await open(asking)
    await fireEvent.press(screen.getByRole('button', { name: 'DB 없이 계속' }))
    await flush()
    expect(deployApi.answerDatabase).toHaveBeenCalledWith(7, { mode: 'none' })
  })
})

describe('상세 화면: DB 카드와 단계', () => {
  test('DB 카드: 상태·호스트:포트, 비밀은 없다', async () => {
    await open({ ...base, database: { ...DB, password: 'hunter2', secret_arn: 'arn:aws:secretsmanager:x' } })
    expect(screen.getByTestId('database-card')).toBeTruthy()
    expect(screen.getByText(`${HOST}:5432`)).toBeTruthy()
    expect(screen.queryByText(/hunter2|secretsmanager/)).toBeNull()
  })

  test('DB 가 없는 배포에는 DB 카드도 DB 준비 칸도 없다', async () => {
    await open({ ...base, db_mode: 'none', database: null })
    expect(screen.queryByTestId('database-card')).toBeNull()
    expect(screen.queryByTestId('step-provisioning_db')).toBeNull()
  })

  test('db_mode 가 create 면 DB 준비 칸이 있다', async () => {
    await open(base)
    expect(screen.getByTestId('step-provisioning_db')).toBeTruthy()
  })

  test('DB 준비 중 상태: 배지 글과 단계 이름, 1.5초 폴링', async () => {
    await open({ ...base, status: 'provisioning_db', endpoint: null, database: { ...DB, state: 'creating', endpoint: null, port: null } })
    expect(screen.getByText('DB 준비 중', { exact: true })).toBeTruthy()
    expect(screen.getByLabelText('DB 준비 진행 중')).toBeTruthy()
    const calls = deployApi.getOne.mock.calls.length
    await act(async () => { jest.advanceTimersByTime(1500) })
    expect(deployApi.getOne.mock.calls.length).toBeGreaterThan(calls)
  })

  test('멈춘 배포인데 DB 가 켜져 있으면 [DB 멈춤 다시 시도]', async () => {
    deployApi.stopDatabase.mockResolvedValue({ message: 'DB 멈춤을 요청했습니다.' })
    await open({ ...base, status: 'stopped', endpoint: null })
    await fireEvent.press(screen.getByRole('button', { name: 'DB 멈춤 다시 시도' }))
    await flush()
    expect(deployApi.stopDatabase).toHaveBeenCalledWith(7)
  })
})

describe('상세 화면: 삭제와 DB 방식', () => {
  test('DB 가 있으면 확인 창(Alert) 대신 삭제 방식 3택이 나온다', async () => {
    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    await open()
    await fireEvent.press(screen.getByRole('button', { name: '삭제' }))
    expect(Alert.alert).not.toHaveBeenCalled()
    expect(screen.getByTestId('delete-db-panel')).toBeTruthy()
    for (const policy of ['snapshot', 'keep', 'drop']) expect(radio(policy)).toBeTruthy()
    expect(deployApi.remove).not.toHaveBeenCalled()
  })

  test('snapshot(기본): ?db_policy=snapshot 로 지우고, database 가 없으면 목록으로 간다', async () => {
    deployApi.remove.mockResolvedValue(null)
    await open()
    await fireEvent.press(screen.getByRole('button', { name: '삭제' }))
    await fireEvent.press(within('delete-db-panel').getByRole('button', { name: '삭제' }))
    await flush()
    expect(deployApi.remove).toHaveBeenCalledWith('7', '?db_policy=snapshot')
    expect(mockDismissTo).toHaveBeenCalledWith('/')
  })

  test('keep: ?db_policy=keep, confirm_drop 은 없다', async () => {
    deployApi.remove.mockResolvedValue(null)
    await open()
    await fireEvent.press(screen.getByRole('button', { name: '삭제' }))
    await fireEvent.press(radio('keep'))
    await fireEvent.press(within('delete-db-panel').getByRole('button', { name: '삭제' }))
    await flush()
    expect(deployApi.remove).toHaveBeenCalledWith('7', '?db_policy=keep')
  })

  test('drop: 이름을 쳐야 열리고, confirm_drop=true 를 보내며, 결과 문장을 보여 준다', async () => {
    const result = { policy: 'drop', deleted: ['db', 'snapshot', 'secret'], kept: [], snapshot_id: null }
    deployApi.remove.mockResolvedValue({ message: '삭제를 시작했습니다.', database: result })
    await open()
    await fireEvent.press(screen.getByRole('button', { name: '삭제' }))
    await fireEvent.press(radio('drop'))
    const panel = within('delete-db-panel')
    expect(panel.getByRole('button', { name: '삭제' }).props.accessibilityState.disabled).toBe(true)
    await fireEvent.changeText(screen.getByLabelText('삭제 확인 이름'), 'acme/api')
    await fireEvent.press(panel.getByRole('button', { name: '삭제' }))
    await flush()
    expect(deployApi.remove).toHaveBeenCalledWith('7', '?db_policy=drop&confirm_drop=true')
    // 목록으로 곧바로 가지 않고 결과를 먼저 보여 준다
    expect(mockDismissTo).not.toHaveBeenCalled()
    expect(screen.getByText('삭제했습니다')).toBeTruthy()
    expect(screen.getByText('삭제를 시작했습니다.')).toBeTruthy()
    expect(screen.getByText(dbDeleteResult(result))).toBeTruthy()
    await fireEvent.press(screen.getByRole('button', { name: '목록으로' }))
    expect(mockDismissTo).toHaveBeenCalledWith('/')
  })

  test('snapshot 결과: 스냅샷 이름을 문장에 넣어 보여 준다', async () => {
    const result = { policy: 'snapshot', deleted: ['db'], kept: ['snapshot'], snapshot_id: 'dw-final-7-20261207' }
    deployApi.remove.mockResolvedValue({ message: '', database: result })
    await open()
    await fireEvent.press(screen.getByRole('button', { name: '삭제' }))
    await fireEvent.press(within('delete-db-panel').getByRole('button', { name: '삭제' }))
    await flush()
    expect(screen.getByText(/dw-final-7-20261207/)).toBeTruthy()
  })

  test('[그대로 두기]는 패널만 닫고 아무것도 지우지 않는다', async () => {
    await open()
    await fireEvent.press(screen.getByRole('button', { name: '삭제' }))
    await fireEvent.press(within('delete-db-panel').getByRole('button', { name: '그대로 두기' }))
    expect(screen.queryByTestId('delete-db-panel')).toBeNull()
    expect(deployApi.remove).not.toHaveBeenCalled()
  })

  test('삭제가 실패하면 서버 문구를 보이고 패널이 남는다', async () => {
    deployApi.remove.mockRejectedValue(new Error('DB 삭제 확인이 필요합니다'))
    await open()
    await fireEvent.press(screen.getByRole('button', { name: '삭제' }))
    await fireEvent.press(within('delete-db-panel').getByRole('button', { name: '삭제' }))
    await flush()
    expect(screen.getByText('DB 삭제 확인이 필요합니다')).toBeTruthy()
    expect(screen.getByTestId('delete-db-panel')).toBeTruthy()
  })

  test('삭제가 실패하면 오류가 패널 안(삭제 버튼 위)에 보이고 위쪽 알림에는 따로 나오지 않는다', async () => {
    deployApi.remove.mockRejectedValue(new Error('DB 삭제 확인이 필요합니다'))
    await open()
    await fireEvent.press(screen.getByRole('button', { name: '삭제' }))
    await fireEvent.press(within('delete-db-panel').getByRole('button', { name: '삭제' }))
    await flush()
    expect(within('delete-db-panel').getByText('DB 삭제 확인이 필요합니다')).toBeTruthy()
    expect(screen.getAllByText('DB 삭제 확인이 필요합니다')).toHaveLength(1)
  })

  test('오류는 방식을 바꾸거나 패널을 닫으면 지워진다', async () => {
    deployApi.remove.mockRejectedValue(new Error('DB 삭제 확인이 필요합니다'))
    await open()
    await fireEvent.press(screen.getByRole('button', { name: '삭제' }))
    await fireEvent.press(within('delete-db-panel').getByRole('button', { name: '삭제' }))
    await flush()
    await fireEvent.press(radio('keep'))
    expect(screen.queryByText('DB 삭제 확인이 필요합니다')).toBeNull()
    await fireEvent.press(within('delete-db-panel').getByRole('button', { name: '삭제' }))
    await flush()
    expect(screen.getByText('DB 삭제 확인이 필요합니다')).toBeTruthy()
    await fireEvent.press(within('delete-db-panel').getByRole('button', { name: '그대로 두기' }))
    await fireEvent.press(screen.getByRole('button', { name: '삭제' }))
    expect(screen.queryByText('DB 삭제 확인이 필요합니다')).toBeNull()
  })

  test('삭제하는 동안 [그대로 두기]도 잠겨 패널이 사라지지 않는다', async () => {
    let finish
    deployApi.remove.mockImplementation(() => new Promise((resolve) => { finish = resolve }))
    await open()
    await fireEvent.press(screen.getByRole('button', { name: '삭제' }))
    await fireEvent.press(within('delete-db-panel').getByRole('button', { name: '삭제' }))
    await flush()
    expect(within('delete-db-panel').getByRole('button', { name: '그대로 두기' }).props.accessibilityState.disabled).toBe(true)
    await fireEvent.press(within('delete-db-panel').getByRole('button', { name: '그대로 두기' }))
    expect(screen.getByTestId('delete-db-panel')).toBeTruthy()
    await act(async () => { finish(null) })
  })

  test('패널이 이미 열려 있을 때 [삭제]를 또 눌러도 맨 아래로 내려갈 예약이 남지 않는다', async () => {
    const spy = jest.spyOn(ScrollView.prototype, 'scrollToEnd').mockImplementation(() => {})
    await open()
    const scroll = screen.getByTestId('detail-scroll')
    await fireEvent.press(screen.getByRole('button', { name: '삭제' }))
    await act(async () => { scroll.props.onContentSizeChange(300, 900) })
    expect(spy).toHaveBeenCalledTimes(1)
    // 이미 열린 패널 - 두 번째 누름은 예약을 만들지 않으므로 다음 크기 변화(로그 추가 등)에서 내려가지 않는다
    await fireEvent.press(screen.getAllByRole('button', { name: '삭제' })[0])
    await act(async () => { scroll.props.onContentSizeChange(300, 1200) })
    expect(spy).toHaveBeenCalledTimes(1)
  })

  test('[DB 만들기] 뒤에는 서버가 준 배포를 바로 보여 주고 질문 카드가 사라진다 (두 번 보내지 않는다)', async () => {
    const next = { ...asking, status: 'provisioning_db', db_mode: 'create' }
    // 다시 읽어도 아직 옛 상태가 오는 순간을 흉내 낸다
    deployApi.answerDatabase.mockImplementation(async () => ({ deploy: next, message: '' }))
    await open(asking)
    await fireEvent.press(screen.getByRole('button', { name: 'DB 만들기' }))
    await flush()
    expect(screen.queryByTestId('database-question')).toBeNull()
    expect(deployApi.answerDatabase).toHaveBeenCalledTimes(1)
  })

  test('failed 배포의 [만들어진 리소스 정리]도 DB 가 있으면 같은 패널을 연다', async () => {
    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    await open({ ...base, status: 'failed', endpoint: null, error_step: 'deploying', error_msg: 'x', explain: null })
    await fireEvent.press(screen.getByText('만들어진 리소스 정리'))
    expect(Alert.alert).not.toHaveBeenCalled()
    expect(screen.getByTestId('delete-db-panel')).toBeTruthy()
  })

  test('아직 안 만든(detected) DB 만 있으면 예전처럼 확인 창이고 쿼리 없이 지운다', async () => {
    jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    deployApi.remove.mockResolvedValue(null)
    await open({ ...asking, db_mode: 'none' })
    await fireEvent.press(screen.getByRole('button', { name: '삭제' }))
    expect(Alert.alert).toHaveBeenCalled()
    expect(screen.queryByTestId('delete-db-panel')).toBeNull()
    await act(async () => { Alert.alert.mock.calls[0][2].find((b) => b.text === '삭제').onPress() })
    expect(deployApi.remove).toHaveBeenCalledWith('7')
  })
})

// 이름이 testID 인 영역 안에서만 찾는다
function within(testID) {
  const { within: scoped } = require('@testing-library/react-native')
  return scoped(screen.getByTestId(testID))
}
