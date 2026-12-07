import {
  DB_POLICIES, dbPolicyLabel, dbPolicyHelp, dbDeleteResult, dbStateLabel, dbStatusBadge, dbNeedsQuestion, dbAnswerPayload,
  dbDropConfirmOk, dbCardSummary, dbCostLines, dbLeftoverItems, dbLeftoverText, dbLeftoverNotice, dbHasLive, dbCanRetryStop,
  dbAdviceCreatable, dbCreateOptions, dbDeleteQuery, dbShowsStep, dbDeleteChoice, withoutDbComponents, formatUsd,
} from '../databaseLogic'
import { STATUS_LABEL, STEPS, PROGRESS } from '../constants'

// 웹 tests/web/databaseLogic.test.js 와 같은 문구·같은 값을 단언한다 (어긋나면 databaseLogic.drift.test.js 도 알린다)

describe('삭제 방식 문구', () => {
  test('dbPolicyLabel: 세 방식과 모르는 값', () => {
    expect(DB_POLICIES).toEqual(['snapshot', 'keep', 'drop'])
    expect(dbPolicyLabel('snapshot')).toBe('스냅샷 남기고 삭제 (기본)')
    expect(dbPolicyLabel('keep')).toBe('DB 그대로 두기 (요금 계속)')
    expect(dbPolicyLabel('drop')).toBe('DB와 데이터 모두 삭제 (되돌릴 수 없음)')
    expect(dbPolicyLabel('nope')).toBe('알 수 없는 삭제 방식')
    expect(dbPolicyLabel(null)).toBe('알 수 없는 삭제 방식')
    expect(dbPolicyLabel(undefined)).toBe('알 수 없는 삭제 방식')
  })

  test('dbPolicyHelp: 요금과 되돌릴 수 없음을 적는다', () => {
    expect(dbPolicyHelp('snapshot')).toMatch(/스냅샷 보관 요금/)
    expect(dbPolicyHelp('keep')).toMatch(/DB 요금이 계속/)
    expect(dbPolicyHelp('drop')).toMatch(/영구 삭제/)
    expect(dbPolicyHelp('drop')).toMatch(/스냅샷도 남지 않/)
    expect(dbPolicyHelp('zzz')).toBe('')
  })

  test('dbDeleteChoice: 기록된 방식, 모르면 snapshot', () => {
    expect(dbDeleteChoice({ delete_policy: 'keep' })).toBe('keep')
    expect(dbDeleteChoice({ delete_policy: 'weird' })).toBe('snapshot')
    expect(dbDeleteChoice(null)).toBe('snapshot')
  })
})

describe('삭제 결과 문장', () => {
  test('snapshot·keep·drop·모르는 방식·비어 있음', () => {
    const snap = dbDeleteResult({ policy: 'snapshot', deleted: ['db'], kept: ['snapshot'], snapshot_id: 'dw-final-7-20261207' })
    expect(snap).toMatch(/dw-final-7-20261207/)
    expect(snap).toMatch(/스냅샷 보관 요금이 계속/)

    const noId = dbDeleteResult({ policy: 'snapshot', deleted: ['db'], kept: [], snapshot_id: null })
    expect(noId).toMatch(/DB를 지웠습니다/)
    expect(noId).not.toMatch(/null/)

    const keep = dbDeleteResult({ policy: 'keep', deleted: [], kept: ['db', 'snapshot', 'secret'], snapshot_id: null })
    expect(keep).toMatch(/그대로 두었습니다/)
    expect(keep).toMatch(/DB 요금이 계속/)

    const drop = dbDeleteResult({ policy: 'drop', deleted: ['db', 'snapshot', 'secret'], kept: [], snapshot_id: null })
    expect(drop).toMatch(/모두 삭제/)
    expect(drop).not.toMatch(/계속 나옵니다 —/)

    // 서버가 DB 삭제를 시작만 했을 때 - 끝났다고 쓰지 않는다 (keep 은 지우지 않으니 그대로)
    expect(dbDeleteResult({ state: 'deleting', policy: 'snapshot' })).toMatch(/삭제를 시작했습니다.*최종 스냅샷/)
    expect(dbDeleteResult({ state: 'deleting', policy: 'drop' })).toMatch(/삭제를 시작했습니다/)
    expect(dbDeleteResult({ state: 'deleting', policy: 'drop' })).not.toMatch(/삭제했습니다|요금은 더 나오지 않습니다/)
    expect(dbDeleteResult({ state: 'deleting', policy: 'keep' })).toMatch(/그대로 두었습니다/)
    expect(dbDeleteResult({ policy: 'weird' })).toMatch(/AWS 콘솔/)
    expect(dbDeleteResult(null)).toBe('')
    expect(dbDeleteResult(undefined)).toBe('')
    expect(dbDeleteResult('x')).toBe('')
  })
})

describe('DB 상태 라벨', () => {
  test('dbStateLabel: 모든 상태와 모르는 값', () => {
    const expected = {
      detected: '아직 안 만듦', creating: '만드는 중', available: '사용 가능', snapshotting: '스냅샷 만드는 중',
      snapshotted: '멈춤 (스냅샷만 남음)', restoring: '복원 중', deleting: '삭제 중', deleted: '삭제됨', failed: '실패', kept: '그대로 둠',
    }
    for (const [state, label] of Object.entries(expected)) expect(dbStateLabel(state)).toBe(label)
    expect(dbStateLabel('mystery')).toBe('mystery')
    expect(dbStateLabel(null)).toBe('알 수 없음')
    expect(dbStateLabel(undefined)).toBe('알 수 없음')
  })

  test('dbStatusBadge: 라벨과 톤', () => {
    expect(dbStatusBadge('available')).toEqual({ label: '사용 가능', tone: 'ok' })
    expect(dbStatusBadge('creating')).toEqual({ label: '만드는 중', tone: 'run' })
    expect(dbStatusBadge('failed')).toEqual({ label: '실패', tone: 'err' })
    expect(dbStatusBadge('detected')).toEqual({ label: '아직 안 만듦', tone: 'exp' })
    expect(dbStatusBadge('deleted')).toEqual({ label: '삭제됨', tone: '' })
    expect(dbStatusBadge(null).tone).toBe('')
  })
})

describe('provisioning_db 단계', () => {
  test('상태 라벨·단계가 있고, 단계 칸은 db_mode 가 create 일 때만 보인다', () => {
    expect(STATUS_LABEL.provisioning_db).toBe('DB 준비 중')
    expect(STEPS.some((step) => step.key === 'provisioning_db' && step.label === 'DB 준비')).toBe(true)
    expect(PROGRESS).toContain('provisioning_db')
    expect(dbShowsStep({ db_mode: 'create' })).toBe(true)
    expect(dbShowsStep({ db_mode: 'none' })).toBe(false)
    expect(dbShowsStep({ db_mode: null })).toBe(false)
    expect(dbShowsStep({})).toBe(false)
    expect(dbShowsStep(null)).toBe(false)
    expect(dbShowsStep({ db_mode: null, status: 'provisioning_db' })).toBe(true)
    expect(dbShowsStep({ db_mode: 'none', status: 'failed', error_step: 'provisioning_db' })).toBe(true)
  })
})

describe('입력 대기 질문', () => {
  test('dbNeedsQuestion: 입력 대기 + 감지만 된 DB + 아직 답하지 않음(db_mode null)', () => {
    expect(dbNeedsQuestion({ status: 'needs_input', database: { state: 'detected' } })).toBe(true)
    expect(dbNeedsQuestion({ status: 'needs_input', db_mode: null, database: { state: 'detected' } })).toBe(true)
    expect(dbNeedsQuestion({ status: 'needs_input', db_mode: undefined, database: { state: 'detected' } })).toBe(true)
    expect(dbNeedsQuestion({ status: 'needs_input', database: { state: 'available' } })).toBe(false)
    // none·create 로 답한 뒤 환경변수 때문에 다시 입력 대기가 돼도 DB 를 또 묻지 않는다
    expect(dbNeedsQuestion({ status: 'needs_input', db_mode: 'none', database: { state: 'detected' } })).toBe(false)
    expect(dbNeedsQuestion({ status: 'needs_input', db_mode: 'create', database: { state: 'detected' } })).toBe(false)
    expect(dbNeedsQuestion({ status: 'needs_input', database: null })).toBe(false)
    expect(dbNeedsQuestion({ status: 'running', database: { state: 'detected' } })).toBe(false)
    expect(dbNeedsQuestion(null)).toBe(false)
    expect(dbNeedsQuestion({})).toBe(false)
  })

  test('dbAnswerPayload: create 만 삭제 방식을 싣는다', () => {
    expect(dbAnswerPayload('create', 'keep')).toEqual({ mode: 'create', delete_policy: 'keep' })
    expect(dbAnswerPayload('create')).toEqual({ mode: 'create', delete_policy: 'snapshot' })
    expect(dbAnswerPayload('create', 'bogus')).toEqual({ mode: 'create', delete_policy: 'snapshot' })
    expect(dbAnswerPayload('none', 'drop')).toEqual({ mode: 'none' })
    expect(dbAnswerPayload('cancel', 'drop')).toEqual({ mode: 'cancel' })
    expect(() => dbAnswerPayload('later', 'snapshot')).toThrow()
  })
})

describe('삭제 확인', () => {
  test('dbDropConfirmOk: 이름을 똑같이 쳐야 (앞뒤 공백만 무시, 대소문자 구분)', () => {
    expect(dbDropConfirmOk('owner/repo', 'owner/repo')).toBe(true)
    expect(dbDropConfirmOk('  owner/repo  ', 'owner/repo')).toBe(true)
    expect(dbDropConfirmOk('Owner/Repo', 'owner/repo')).toBe(false)
    expect(dbDropConfirmOk('owner/rep', 'owner/repo')).toBe(false)
    expect(dbDropConfirmOk('', 'owner/repo')).toBe(false)
    expect(dbDropConfirmOk('', '')).toBe(false)
    expect(dbDropConfirmOk(null, 'owner/repo')).toBe(false)
    expect(dbDropConfirmOk('owner/repo', null)).toBe(false)
  })

  test('dbDeleteQuery: 지울 DB 가 있을 때만 방식, drop 이면 confirm_drop 도', () => {
    expect(dbDeleteQuery(false, 'drop')).toBe('')
    expect(dbDeleteQuery(true, 'snapshot')).toBe('?db_policy=snapshot')
    expect(dbDeleteQuery(true, 'keep')).toBe('?db_policy=keep')
    expect(dbDeleteQuery(true, 'drop')).toBe('?db_policy=drop&confirm_drop=true')
    expect(dbDeleteQuery(true, 'bogus')).toBe('?db_policy=snapshot')
  })

  test('dbHasLive / dbCanRetryStop', () => {
    expect(dbHasLive({ state: 'available' })).toBe(true)
    expect(dbHasLive({ state: 'snapshotted' })).toBe(true)
    expect(dbHasLive({ state: 'failed' })).toBe(true)
    expect(dbHasLive({ state: 'detected' })).toBe(false)
    expect(dbHasLive({ state: 'deleted' })).toBe(false)
    expect(dbHasLive(null)).toBe(false)
    expect(dbCanRetryStop({ status: 'stopped', database: { state: 'available' } })).toBe(true)
    expect(dbCanRetryStop({ status: 'stopped', database: { state: 'snapshotting' } })).toBe(true)
    expect(dbCanRetryStop({ status: 'stopped', database: { state: 'snapshotted' } })).toBe(false)
    expect(dbCanRetryStop({ status: 'running', database: { state: 'available' } })).toBe(false)
    expect(dbCanRetryStop({ status: 'stopped', database: null })).toBe(false)
    expect(dbCanRetryStop(null)).toBe(false)
  })
})

describe('카드 요약 - 비밀을 내지 않는다', () => {
  test('엔진·호스트·포트·상태·삭제 방식만, 비밀번호·ARN·URL·need_json 은 없다', () => {
    const hostile = {
      d_id: 2, engine: 'postgres', state: 'available', endpoint: 'dw-db-2.abc.ap-northeast-2.rds.amazonaws.com', port: 5432,
      delete_policy: 'snapshot', snapshot_id: null, env_names: ['DATABASE_URL'],
      password: 'hunter2', secret_arn: 'arn:aws:secretsmanager:ap-northeast-2:123456789012:secret:dw-db-2-abc',
      database_url: 'postgres://app:hunter2@dw-db-2.abc.rds.amazonaws.com:5432/app', url: 'postgres://x', need_json: '{"a":1}',
      security_group: 'sg-0123', subnet_group: 'dw-subnets',
    }
    const out = dbCardSummary(hostile)
    expect(out.engine).toBe('PostgreSQL')
    expect(out.host).toBe('dw-db-2.abc.ap-northeast-2.rds.amazonaws.com')
    expect(out.port).toBe(5432)
    expect(out.hostPort).toBe('dw-db-2.abc.ap-northeast-2.rds.amazonaws.com:5432')
    expect(out.stateLabel).toBe('사용 가능')
    expect(out.policyLabel).toBe('스냅샷 남기고 삭제 (기본)')
    const text = JSON.stringify(out)
    for (const bad of ['hunter2', 'arn:', 'secretsmanager', 'postgres://', 'need_json', 'sg-0123', 'dw-subnets', 'DATABASE_URL']) {
      expect(text).not.toContain(bad)
    }
  })

  test('주소가 URL 이면 호스트만, 이상한 값은 버린다', () => {
    const out = dbCardSummary({ engine: 'postgres', state: 'available', endpoint: 'postgres://app:hunter2@db.example.com:5432/app', port: 5432, delete_policy: 'keep' })
    expect(out.host).toBe('db.example.com')
    expect(JSON.stringify(out)).not.toContain('hunter2')
    const junk = dbCardSummary({ engine: 'postgres', state: 'available', endpoint: 'arn:aws:rds:x', port: 'abc', delete_policy: 'keep' })
    expect(junk.host).toBeNull()
    expect(junk.port).toBeNull()
    expect(junk.hostPort).toBeNull()
    expect(dbCardSummary({ engine: 'postgres', state: 'creating', endpoint: null, port: null }).hostPort).toBeNull()
    expect(dbCardSummary(null)).toBeNull()
    expect(dbCardSummary('x')).toBeNull()
  })

  test('스냅샷 이름은 평범한 이름일 때만', () => {
    expect(dbCardSummary({ state: 'snapshotted', snapshot_id: 'dw-stop-7-20261207010101' }).snapshotId).toBe('dw-stop-7-20261207010101')
    expect(dbCardSummary({ state: 'snapshotted', snapshot_id: 'arn:aws:rds:ap-northeast-2:1:snapshot:x' }).snapshotId).toBeNull()
    expect(dbCardSummary({ state: 'available' }).snapshotId).toBeNull()
  })
})

const ESTIMATE = {
  currency: 'USD',
  total_is_partial: false,
  stopped_monthly_usd: 2.12,
  components: [
    { name: 'Fargate vCPU', hourly_usd: 0.0123, monthly_usd: null, stopped_only: false, note: null },
    { name: 'RDS (PostgreSQL)', hourly_usd: 0.016, monthly_usd: 11.68, stopped_only: false, note: null },
    { name: 'RDS 저장소', hourly_usd: 0.0032, monthly_usd: 2.3, stopped_only: false, note: null },
    { name: 'DB 스냅샷(멈춤 중)', hourly_usd: null, monthly_usd: 1.9, stopped_only: true, note: '20GB 상한' },
    { name: '비밀 저장(Secrets Manager)', hourly_usd: 0.000548, monthly_usd: 0.4, stopped_only: false, note: null },
  ],
}

describe('비용 줄', () => {
  test('formatUsd', () => {
    expect(formatUsd(1.234)).toBe('$1.23')
    expect(formatUsd(0.016, 4)).toBe('$0.0160')
    expect(formatUsd(-0.001)).toBe('$0.00')
    expect(formatUsd(5, 2, 'KRW')).toBe('5.00 KRW')
    expect(formatUsd(null)).toBe('-')
    expect(formatUsd('3')).toBe('-')
  })

  test('DB 줄만, 멈춤 전용 줄 표시, 멈춰 있는 동안 월 금액', () => {
    const out = dbCostLines(ESTIMATE)
    expect(out.rows.map((r) => r.name)).toEqual(['RDS (PostgreSQL)', 'RDS 저장소', 'DB 스냅샷(멈춤 중)', '비밀 저장(Secrets Manager)'])
    expect(out.rows[0].price).toMatch(/\$0\.0160/)
    expect(out.rows[0].price).toMatch(/\$11\.68/)
    expect(out.rows[2].stoppedOnly).toBe(true)
    expect(out.rows[2].price).toMatch(/멈춰 있는 동안/)
    expect(out.rows[2].price).toMatch(/\$1\.90/)
    expect(out.partialText).toBeNull()
    expect(out.stoppedText).toMatch(/\$2\.12/)
  })

  test('가격을 모르면 "가격 미확인", 합계는 일부 금액이라고', () => {
    const out = dbCostLines({
      ...ESTIMATE,
      total_is_partial: true,
      stopped_monthly_usd: null,
      components: [
        { name: 'RDS (PostgreSQL)', hourly_usd: null, monthly_usd: null, stopped_only: false, note: '가격 미확인 (가격 파일에 항목 없음)' },
        { name: 'DB 스냅샷(멈춤 중)', hourly_usd: null, monthly_usd: null, stopped_only: true, note: null },
        { name: '비밀 저장(Secrets Manager)', hourly_usd: 0.000548, monthly_usd: 0.4, stopped_only: false, note: null },
      ],
    })
    expect(out.rows[0].price).toBe('가격 미확인')
    expect(out.rows[1].price).toBe('가격 미확인')
    expect(JSON.stringify(out.rows[0])).not.toMatch(/\$0\.00|\$-|NaN|null/)
    expect(out.partialText).toMatch(/일부/)
    expect(out.stoppedText).toMatch(/스냅샷 가격 미확인/)
  })

  test('DB 줄은 구조 표시 먼저, 없으면 서버가 붙이는 정확한 이름으로', () => {
    expect(dbCostLines({ components: [{ name: 'x', hourly_usd: 0.01, monthly_usd: 7.3, stopped_only: false }] }).rows).toHaveLength(1)
    expect(dbCostLines({ components: [{ name: 'y', hourly_usd: null, stopped_only: true }] }).rows).toHaveLength(1)
    expect(dbCostLines({ components: [{ name: 'RDS (PostgreSQL)', hourly_usd: null, monthly_usd: null, stopped_only: false }] }).rows).toHaveLength(1)
    expect(dbCostLines({ components: [{ name: 'RDS proxy', hourly_usd: 0.01 }, { name: 'DB 문서', hourly_usd: 0.01 }] }).rows).toHaveLength(0)
    const kept = withoutDbComponents({ hourly_usd: 1, components: [{ name: 'Fargate vCPU', hourly_usd: 0.01 }, { name: 'RDS (PostgreSQL)', hourly_usd: null }, { name: 'RDS proxy', hourly_usd: 0.01 }] })
    expect(kept.components.map((c) => c.name)).toEqual(['Fargate vCPU', 'RDS proxy'])
    expect(kept.hourly_usd).toBe(1)
    expect(withoutDbComponents(null)).toBeNull()
  })

  test('DB 줄이 없거나 응답이 비어도 깨지지 않는다, 다른 통화는 그대로', () => {
    const none = dbCostLines({ components: [{ name: 'Fargate vCPU', hourly_usd: 0.01 }] })
    expect(none.rows).toEqual([])
    expect(none.partialText).toBeNull()
    expect(none.stoppedText).toBeNull()
    expect(dbCostLines(null).rows).toEqual([])
    expect(dbCostLines({}).rows).toEqual([])
    expect(dbCostLines({ currency: 'KRW', components: [{ name: 'RDS (PostgreSQL)', hourly_usd: 20, monthly_usd: 14600 }] }).rows[0].price).toMatch(/KRW/)
  })
})

describe('남은 DB 자원', () => {
  const line = '#7 https://github.com/o/r DB(snapshotted, 스냅샷 dw-stop-7-20261207010101, 비밀 남음)'

  test('dbLeftoverItems / dbLeftoverText', () => {
    expect(dbLeftoverItems([line, line, ' ', 3, null])).toEqual([line])
    expect(dbLeftoverItems('x')).toEqual([])
    expect(dbLeftoverItems(undefined)).toEqual([])
    expect(dbLeftoverText([])).toBe('')
    expect(dbLeftoverText(undefined)).toBe('')
    expect(dbLeftoverText([line])).toMatch(/RDS/)
    expect(dbLeftoverText([line])).toMatch(/Secrets Manager/)
    expect(dbLeftoverText([line])).toMatch(/요금/)
  })

  test('dbLeftoverNotice (앱 전용): 줄 목록 + 안내, 없으면 빈 글', () => {
    expect(dbLeftoverNotice([])).toBe('')
    expect(dbLeftoverNotice(undefined)).toBe('')
    const text = dbLeftoverNotice([line, line])
    expect(text.startsWith('남아 있는 DB 자원\n')).toBe(true)
    expect(text.split(line)).toHaveLength(2)
    expect(text).toContain(dbLeftoverText([line]))
  })
})

describe('분석·생성 옵션', () => {
  test('dbAdviceCreatable / dbCreateOptions', () => {
    expect(dbAdviceCreatable({ needs: [{ kind: 'database', supported: true }] })).toBe(true)
    expect(dbAdviceCreatable({ needs: [{ kind: 'database', supported: false }] })).toBe(false)
    expect(dbAdviceCreatable({ needs: [{ kind: 'cache', supported: true }] })).toBe(false)
    expect(dbAdviceCreatable({})).toBe(false)
    expect(dbAdviceCreatable(null)).toBe(false)
    expect(dbCreateOptions(true, 'create', 'keep')).toEqual({ db_mode: 'create', db_delete_policy: 'keep' })
    expect(dbCreateOptions(true, 'create', 'bogus')).toEqual({ db_mode: 'create', db_delete_policy: 'snapshot' })
    expect(dbCreateOptions(true, 'none', 'keep')).toEqual({ db_mode: 'none' })
    expect(dbCreateOptions(true, 'ask', 'keep')).toEqual({})
    expect(dbCreateOptions(false, 'create', 'keep')).toEqual({})
  })
})
