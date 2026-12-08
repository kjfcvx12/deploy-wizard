import { StyleSheet } from 'react-native'
import { render, screen, fireEvent, act } from '@testing-library/react-native'
import { deployApi, pricingApi } from '../api'
import DatabaseCard from '../components/DatabaseCard'
import DatabaseQuestionCard from '../components/DatabaseQuestionCard'
import DeleteDbPanel from '../components/DeleteDbPanel'
import DbCostLines from '../components/DbCostLines'
import StepProgress from '../components/StepProgress'
import { dbDeleteLead, dbPolicyHelp, dbPolicyLabel } from '../databaseLogic'

jest.mock('../api', () => ({
  deployApi: { stopDatabase: jest.fn(), answerDatabase: jest.fn() },
  pricingApi: { estimate: jest.fn() },
}))

const DB = {
  d_id: 7, engine: 'postgres', state: 'available', endpoint: 'dw-db-7.abcdefghijkl.ap-northeast-2.rds.amazonaws.com', port: 5432,
  delete_policy: 'snapshot', snapshot_id: null,
  // 서버가 주지 않아야 할 값이 와도 화면에 나오면 안 된다
  password: 'hunter2', secret_arn: 'arn:aws:secretsmanager:ap-northeast-2:123456789012:secret:dw-db-7-abc', need_json: '{"x":1}', url: 'postgres://u:hunter2@h:5432/d',
}

// 화면에 그려진 모든 글을 한 덩이로 (접근성 라벨 포함)
const allText = () => JSON.stringify(screen.toJSON())

beforeEach(() => {
  deployApi.stopDatabase.mockReset()
  deployApi.answerDatabase.mockReset()
  pricingApi.estimate.mockReset().mockResolvedValue({ components: [] })
  jest.spyOn(console, 'error')
})

afterEach(() => {
  expect(console.error).not.toHaveBeenCalled()
  jest.restoreAllMocks()
})

describe('DatabaseCard', () => {
  test('상태·접속 주소(호스트:포트)·삭제 방식을 보이고 비밀은 보이지 않는다', async () => {
    await render(<DatabaseCard deploy={{ d_id: 7, status: 'running', database: DB }} />)
    expect(screen.getByText('데이터베이스 (PostgreSQL)')).toBeTruthy()
    expect(screen.getByText('사용 가능')).toBeTruthy()
    expect(screen.getByText('dw-db-7.abcdefghijkl.ap-northeast-2.rds.amazonaws.com:5432')).toBeTruthy()
    expect(screen.getByText(dbPolicyLabel('snapshot'))).toBeTruthy()
    const text = allText()
    for (const bad of ['hunter2', 'arn:aws', 'secretsmanager', 'postgres://', 'need_json']) expect(text).not.toContain(bad)
  })

  test('긴 주소는 줄바꿈되고 말줄임이 없다', async () => {
    await render(<DatabaseCard deploy={{ d_id: 7, status: 'running', database: DB }} />)
    const node = screen.getByText('dw-db-7.abcdefghijkl.ap-northeast-2.rds.amazonaws.com:5432')
    expect(node.props.numberOfLines).toBeUndefined()
    expect(node.props.ellipsizeMode).toBeUndefined()
  })

  test('아직 안 만든(detected) DB 와 DB 없는 배포는 카드를 그리지 않는다', async () => {
    await render(<DatabaseCard deploy={{ d_id: 7, status: 'needs_input', database: { ...DB, state: 'detected' } }} />)
    expect(screen.toJSON()).toBeNull()

  })

  test('database 가 없으면 아무것도 그리지 않는다', async () => {
    await render(<DatabaseCard deploy={{ d_id: 7, status: 'running', database: null }} />)
    expect(screen.toJSON()).toBeNull()
  })

  test('멈춘 배포인데 DB 가 켜져 있으면 [DB 멈춤 다시 시도]가 나오고 누르면 서버를 부른다', async () => {
    deployApi.stopDatabase.mockResolvedValue({ message: 'DB 멈춤을 요청했습니다.' })
    const onChanged = jest.fn()
    await render(<DatabaseCard deploy={{ d_id: 7, status: 'stopped', database: DB }} onChanged={onChanged} />)
    await fireEvent.press(screen.getByText('DB 멈춤 다시 시도'))
    await act(async () => {})
    expect(deployApi.stopDatabase).toHaveBeenCalledWith(7)
    expect(screen.getByText('DB 멈춤을 요청했습니다.')).toBeTruthy()
    expect(onChanged).toHaveBeenCalled()
  })

  test('DB 멈춤이 실패하면 서버 문구를 보인다', async () => {
    deployApi.stopDatabase.mockRejectedValue(new Error('지금은 멈출 수 없습니다'))
    await render(<DatabaseCard deploy={{ d_id: 7, status: 'stopped', database: { ...DB, state: 'snapshotting' } }} />)
    await fireEvent.press(screen.getByText('DB 멈춤 다시 시도'))
    await act(async () => {})
    expect(screen.getByText('지금은 멈출 수 없습니다')).toBeTruthy()
  })

  test('멈춘 배포라도 DB 가 이미 스냅샷만 남았거나 running 이면 다시 시도 버튼은 없다', async () => {
    await render(<DatabaseCard deploy={{ d_id: 7, status: 'stopped', database: { ...DB, state: 'snapshotted', snapshot_id: 'dw-stop-7-1' } }} />)
    expect(screen.queryByText('DB 멈춤 다시 시도')).toBeNull()
    expect(screen.getByText('멈춤 (스냅샷만 남음)')).toBeTruthy()
    expect(screen.getByText('dw-stop-7-1')).toBeTruthy()
  })
})

describe('DatabaseQuestionCard', () => {
  const deploy = { d_id: 7, status: 'needs_input', db_mode: null, database: { ...DB, state: 'detected', endpoint: null } }

  test('[DB 만들기] [DB 없이 계속] 두 버튼과 글 [취소]', async () => {
    await render(<DatabaseQuestionCard deploy={deploy} />)
    expect(screen.getByText('이 앱은 PostgreSQL을 쓰는 것 같아요')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'DB 만들기' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'DB 없이 계속' })).toBeTruthy()
    expect(screen.getByRole('button', { name: '취소' })).toBeTruthy()
    expect(pricingApi.estimate).toHaveBeenCalledWith({ database: true })
  })

  test('삭제 방식 세 가지와 설명, 처음은 snapshot', async () => {
    await render(<DatabaseQuestionCard deploy={deploy} />)
    for (const policy of ['snapshot', 'keep', 'drop']) expect(screen.getByRole('radio', { name: dbPolicyLabel(policy) })).toBeTruthy()
    expect(screen.getByRole('radio', { name: dbPolicyLabel('snapshot') }).props.accessibilityState.checked).toBe(true)
    expect(screen.getByText(dbPolicyHelp('snapshot'))).toBeTruthy()
    await fireEvent.press(screen.getByRole('radio', { name: dbPolicyLabel('keep') }))
    expect(screen.getByText(dbPolicyHelp('keep'))).toBeTruthy()
  })

  test('[DB 만들기]는 고른 삭제 방식과 함께 mode create 를 보낸다', async () => {
    deployApi.answerDatabase.mockResolvedValue({ deploy: { ...deploy, db_mode: 'create' }, message: 'DB를 만듭니다.' })
    const onAnswered = jest.fn()
    await render(<DatabaseQuestionCard deploy={deploy} onAnswered={onAnswered} />)
    await fireEvent.press(screen.getByRole('radio', { name: dbPolicyLabel('keep') }))
    await fireEvent.press(screen.getByRole('button', { name: 'DB 만들기' }))
    await act(async () => {})
    expect(deployApi.answerDatabase).toHaveBeenCalledWith(7, { mode: 'create', delete_policy: 'keep' })
    expect(onAnswered).toHaveBeenCalledWith({ ...deploy, db_mode: 'create' }, 'DB를 만듭니다.')
  })

  test('[DB 없이 계속]은 삭제 방식 없이 mode none 만 보낸다', async () => {
    deployApi.answerDatabase.mockResolvedValue({ deploy, message: '' })
    await render(<DatabaseQuestionCard deploy={deploy} onAnswered={jest.fn()} />)
    await fireEvent.press(screen.getByRole('radio', { name: dbPolicyLabel('drop') }))
    await fireEvent.press(screen.getByRole('button', { name: 'DB 없이 계속' }))
    await act(async () => {})
    expect(deployApi.answerDatabase).toHaveBeenLastCalledWith(7, { mode: 'none' })
  })

  test('[취소]도 삭제 방식 없이 mode cancel 만 보낸다', async () => {
    deployApi.answerDatabase.mockResolvedValue({ deploy, message: '' })
    await render(<DatabaseQuestionCard deploy={deploy} onAnswered={jest.fn()} />)
    await fireEvent.press(screen.getByRole('radio', { name: dbPolicyLabel('drop') }))
    await fireEvent.press(screen.getByRole('button', { name: '취소' }))
    await act(async () => {})
    expect(deployApi.answerDatabase).toHaveBeenLastCalledWith(7, { mode: 'cancel' })
  })

  test('보내는 동안 버튼이 잠기고, 실패하면 서버 문구가 나온다', async () => {
    deployApi.answerDatabase.mockRejectedValue(new Error('DB 를 만들 수 없는 상태입니다'))
    await render(<DatabaseQuestionCard deploy={deploy} onAnswered={jest.fn()} />)
    await fireEvent.press(screen.getByRole('button', { name: 'DB 만들기' }))
    await act(async () => {})
    expect(screen.getByText('DB 를 만들 수 없는 상태입니다')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'DB 만들기' }).props.accessibilityState.disabled).toBe(false)
  })

  test('답이 성공한 뒤에는 버튼이 다시 풀리지 않아 같은 답을 두 번 보내지 않는다', async () => {
    deployApi.answerDatabase.mockResolvedValue({ deploy, message: '' })
    await render(<DatabaseQuestionCard deploy={deploy} onAnswered={jest.fn()} />)
    await fireEvent.press(screen.getByRole('button', { name: 'DB 만들기' }))
    await act(async () => {})
    expect(screen.getByRole('button', { name: 'DB 만들기' }).props.accessibilityState.disabled).toBe(true)
    await fireEvent.press(screen.getByRole('button', { name: 'DB 만들기' }))
    expect(deployApi.answerDatabase).toHaveBeenCalledTimes(1)
  })

  test('비용을 못 받아도 고를 수 있다 (오류도 없다)', async () => {
    pricingApi.estimate.mockRejectedValue(new Error('가격 서버 오류'))
    await render(<DatabaseQuestionCard deploy={deploy} />)
    await act(async () => {})
    expect(screen.getByRole('button', { name: 'DB 만들기' })).toBeTruthy()
    expect(screen.queryByText('가격 서버 오류')).toBeNull()
  })

  test('받은 비용 줄을 보인다', async () => {
    pricingApi.estimate.mockResolvedValue({
      currency: 'USD', total_is_partial: false, stopped_monthly_usd: 2.12,
      components: [{ name: 'RDS (PostgreSQL)', hourly_usd: 0.016, monthly_usd: 11.68, stopped_only: false }],
    })
    await render(<DatabaseQuestionCard deploy={deploy} />)
    await act(async () => {})
    expect(screen.getByText('RDS (PostgreSQL)')).toBeTruthy()
    expect(screen.getByText(/\$11\.68/)).toBeTruthy()
  })
})

describe('DbCostLines', () => {
  test('가격 미확인·일부 금액·멈춤 중 금액 안내', async () => {
    await render(<DbCostLines estimate={{
      currency: 'USD', total_is_partial: true, stopped_monthly_usd: null,
      components: [
        { name: 'RDS (PostgreSQL)', hourly_usd: null, monthly_usd: null, stopped_only: false, note: '가격 미확인 (가격 파일에 항목 없음)' },
        { name: 'DB 스냅샷(멈춤 중)', hourly_usd: null, monthly_usd: 1.9, stopped_only: true },
        { name: 'Fargate vCPU', hourly_usd: 0.01 },
      ],
    }} />)
    expect(screen.getByText('가격 미확인')).toBeTruthy()
    expect(screen.getByText(/멈춰 있는 동안 한 달 약 \$1\.90/)).toBeTruthy()
    expect(screen.getByText(/일부 금액/)).toBeTruthy()
    expect(screen.getByText('멈춰 있는 동안 금액: 스냅샷 가격 미확인')).toBeTruthy()
    expect(screen.queryByText('Fargate vCPU')).toBeNull()
  })

  test('DB 줄이 없으면 그리지 않는다', async () => {
    await render(<DbCostLines estimate={{ components: [{ name: 'Fargate vCPU', hourly_usd: 0.01 }] }} />)
    expect(screen.toJSON()).toBeNull()
  })
})

describe('DeleteDbPanel', () => {
  const deploy = { d_id: 7, status: 'running', database: DB }
  const NAME = 'acme/api'

  test('세 방식과 설명, 처음은 기록된 방식(snapshot)', async () => {
    await render(<DeleteDbPanel deploy={deploy} name={NAME} onDelete={jest.fn()} onCancel={jest.fn()} />)
    expect(screen.getByText('데이터베이스는 어떻게 할까요?')).toBeTruthy()
    for (const policy of ['snapshot', 'keep', 'drop']) {
      expect(screen.getByRole('radio', { name: dbPolicyLabel(policy) })).toBeTruthy()
      expect(screen.getByText(dbPolicyHelp(policy))).toBeTruthy()
    }
    expect(screen.getByRole('radio', { name: dbPolicyLabel('snapshot') }).props.accessibilityState.checked).toBe(true)
    expect(screen.queryByLabelText('삭제 확인 이름')).toBeNull()
  })

  test('기록된 방식이 keep 이면 keep 이 처음 골라져 있다', async () => {
    await render(<DeleteDbPanel deploy={{ ...deploy, database: { ...DB, delete_policy: 'keep' } }} name={NAME} onDelete={jest.fn()} onCancel={jest.fn()} />)
    expect(screen.getByRole('radio', { name: dbPolicyLabel('keep') }).props.accessibilityState.checked).toBe(true)
  })

  test('첫 문장은 고른 방식에 맞춰 바뀐다 - 남기는 것이 있으면 요금이 모두 멈춘다고 하지 않는다', async () => {
    await render(<DeleteDbPanel deploy={deploy} name={NAME} onDelete={jest.fn()} onCancel={jest.fn()} />)
    expect(screen.getByText(dbDeleteLead(true, 'snapshot'))).toBeTruthy()
    await fireEvent.press(screen.getByRole('radio', { name: dbPolicyLabel('keep') }))
    expect(screen.getByText(dbDeleteLead(true, 'keep'))).toBeTruthy()
    expect(screen.queryByText(/요금이 모두 멈춥니다/)).toBeNull()
  })

  test('snapshot·keep 은 이름 입력 없이 바로 삭제한다', async () => {
    const onDelete = jest.fn()
    await render(<DeleteDbPanel deploy={deploy} name={NAME} onDelete={onDelete} onCancel={jest.fn()} />)
    await fireEvent.press(screen.getByRole('radio', { name: dbPolicyLabel('keep') }))
    await fireEvent.press(screen.getByRole('button', { name: '삭제' }))
    expect(onDelete).toHaveBeenCalledWith('keep')
  })

  test('drop 은 이름을 똑같이 쳐야 [삭제]가 열린다', async () => {
    const onDelete = jest.fn()
    await render(<DeleteDbPanel deploy={deploy} name={NAME} onDelete={onDelete} onCancel={jest.fn()} />)
    await fireEvent.press(screen.getByRole('radio', { name: dbPolicyLabel('drop') }))
    const input = screen.getByLabelText('삭제 확인 이름')
    expect(screen.getByText(NAME)).toBeTruthy()
    expect(screen.getByRole('button', { name: '삭제' }).props.accessibilityState.disabled).toBe(true)
    await fireEvent.press(screen.getByRole('button', { name: '삭제' }))
    expect(onDelete).not.toHaveBeenCalled()

    await fireEvent.changeText(input, 'Acme/Api')
    expect(screen.getByRole('button', { name: '삭제' }).props.accessibilityState.disabled).toBe(true)
    await fireEvent.changeText(input, ' acme/api ')
    expect(screen.getByRole('button', { name: '삭제' }).props.accessibilityState.disabled).toBe(false)
    await fireEvent.press(screen.getByRole('button', { name: '삭제' }))
    expect(onDelete).toHaveBeenCalledWith('drop')
  })

  test('drop 을 골랐다가 다른 방식으로 바꾸면 입력칸이 사라지고 입력한 이름도 지워진다', async () => {
    await render(<DeleteDbPanel deploy={deploy} name={NAME} onDelete={jest.fn()} onCancel={jest.fn()} />)
    await fireEvent.press(screen.getByRole('radio', { name: dbPolicyLabel('drop') }))
    await fireEvent.changeText(screen.getByLabelText('삭제 확인 이름'), NAME)
    await fireEvent.press(screen.getByRole('radio', { name: dbPolicyLabel('snapshot') }))
    expect(screen.queryByLabelText('삭제 확인 이름')).toBeNull()
    await fireEvent.press(screen.getByRole('radio', { name: dbPolicyLabel('drop') }))
    expect(screen.getByLabelText('삭제 확인 이름').props.value).toBe('')
  })

  test('[그대로 두기]는 닫기만 한다', async () => {
    const onDelete = jest.fn()
    const onCancel = jest.fn()
    await render(<DeleteDbPanel deploy={deploy} name={NAME} onDelete={onDelete} onCancel={onCancel} />)
    await fireEvent.press(screen.getByRole('button', { name: '그대로 두기' }))
    expect(onCancel).toHaveBeenCalled()
    expect(onDelete).not.toHaveBeenCalled()
  })

  test('busy 이면 [삭제]도 잠긴다', async () => {
    await render(<DeleteDbPanel deploy={deploy} name={NAME} busy onDelete={jest.fn()} onCancel={jest.fn()} />)
    expect(screen.getByRole('button', { name: '삭제' }).props.accessibilityState.disabled).toBe(true)
  })

  const radio = (policy) => screen.getByRole('radio', { name: dbPolicyLabel(policy) })

  test('오류가 있으면 삭제 버튼 위에 보이고 방식을 바꾸면 onPolicyChange 가 불린다', async () => {
    const onPolicyChange = jest.fn()
    await render(<DeleteDbPanel deploy={deploy} name={NAME} error="DB 삭제 확인이 필요합니다" onDelete={jest.fn()} onCancel={jest.fn()} onPolicyChange={onPolicyChange} />)
    expect(screen.getByText('DB 삭제 확인이 필요합니다')).toBeTruthy()
    await fireEvent.press(radio('keep'))
    expect(onPolicyChange).toHaveBeenCalledWith('keep')
  })

  test('busy 이면 [그대로 두기]도 잠긴다', async () => {
    const onCancel = jest.fn()
    await render(<DeleteDbPanel deploy={deploy} name={NAME} busy onDelete={jest.fn()} onCancel={onCancel} />)
    expect(screen.getByRole('button', { name: '그대로 두기' }).props.accessibilityState.disabled).toBe(true)
  })

  test('긴 이름·설명도 줄바꿈된다 (말줄임 없음)', async () => {
    await render(<DeleteDbPanel deploy={deploy} name={NAME} onDelete={jest.fn()} onCancel={jest.fn()} />)
    await fireEvent.press(screen.getByRole('radio', { name: dbPolicyLabel('drop') }))
    for (const node of [screen.getByText(dbPolicyHelp('drop')), screen.getByText(NAME)]) {
      expect(node.props.numberOfLines).toBeUndefined()
      expect(StyleSheet.flatten(node.props.style).flexShrink === 0).toBe(false)
    }
  })
})

describe('StepProgress showDb', () => {
  test('기본은 DB 준비 칸이 있다', async () => {
    await render(<StepProgress status="building" errorStep={null} />)
    expect(screen.getByTestId('step-provisioning_db')).toBeTruthy()
  })

  test('showDb=false 면 DB 준비 칸을 뺀다 (나머지는 그대로)', async () => {
    await render(<StepProgress status="needs_input" errorStep={null} showDb={false} />)
    expect(screen.queryByTestId('step-provisioning_db')).toBeNull()
    expect(screen.getByLabelText('배포 입력 대기')).toBeTruthy()
    expect(screen.getByLabelText('푸시 완료')).toBeTruthy()
  })

  test('DB 준비 단계에 있으면 칸이 진행 중으로 보이고 이름이 막대 아래에 나온다', async () => {
    await render(<StepProgress status="provisioning_db" errorStep={null} />)
    expect(screen.getByLabelText('DB 준비 진행 중')).toBeTruthy()
    expect(screen.getByText('DB 준비')).toBeTruthy()
  })
})
