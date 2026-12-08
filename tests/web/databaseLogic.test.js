import test from 'node:test'
import assert from 'node:assert/strict'
import './useAlias.mjs'

const {
  dbPolicyLabel, dbPolicyHelp, dbDeleteResult, dbStateLabel, dbStatusBadge, dbNeedsQuestion, dbAnswerPayload,
  dbDropConfirmOk, dbCardSummary, dbCostLines, dbLeftoverItems, dbLeftoverText, dbHasLive, dbCanRetryStop,
  dbAdviceCreatable, dbCreateOptions, dbDeleteQuery, dbShowsStep, dbDeleteChoice, withoutDbComponents,
  dbDeleteLead, dbHasResources,
} = await import('../../features/deploys/ui/databaseLogic.js')
const { STATUS_LABEL, STEPS, PROGRESS, failedStepTitle } = await import('../../features/deploys/ui/constants.js')

test('dbPolicyLabel: three policies and unknown values', () => {
  assert.equal(dbPolicyLabel('snapshot'), '스냅샷 남기고 삭제 (기본)')
  assert.equal(dbPolicyLabel('keep'), 'DB 그대로 두기 (요금 계속)')
  assert.equal(dbPolicyLabel('drop'), 'DB와 데이터 모두 삭제 (되돌릴 수 없음)')
  assert.equal(dbPolicyLabel('nope'), '알 수 없는 삭제 방식')
  assert.equal(dbPolicyLabel(null), '알 수 없는 삭제 방식')
  assert.equal(dbPolicyLabel(undefined), '알 수 없는 삭제 방식')
})

test('dbPolicyHelp: billing and irreversibility are spelled out', () => {
  assert.match(dbPolicyHelp('snapshot'), /스냅샷 보관 요금/)
  assert.match(dbPolicyHelp('keep'), /DB 요금이 계속/)
  assert.match(dbPolicyHelp('drop'), /영구 삭제/)
  assert.match(dbPolicyHelp('drop'), /스냅샷도 남지 않/)
  assert.equal(dbPolicyHelp('zzz'), '')
})

test('dbDeleteResult: snapshot kept, kept running, dropped, unknown, empty', () => {
  const snap = dbDeleteResult({ policy: 'snapshot', deleted: ['db'], kept: ['snapshot'], snapshot_id: 'dw-final-7-20261207' })
  assert.match(snap, /dw-final-7-20261207/)
  assert.match(snap, /스냅샷 보관 요금이 계속/)

  const snapNoId = dbDeleteResult({ policy: 'snapshot', deleted: ['db'], kept: [], snapshot_id: null })
  assert.match(snapNoId, /DB를 지웠습니다/)
  assert.doesNotMatch(snapNoId, /null/)

  const keep = dbDeleteResult({ policy: 'keep', deleted: [], kept: ['db', 'snapshot', 'secret'], snapshot_id: null })
  assert.match(keep, /그대로 두었습니다/)
  assert.match(keep, /DB 요금이 계속/)

  const drop = dbDeleteResult({ policy: 'drop', deleted: ['db', 'snapshot', 'secret'], kept: [], snapshot_id: null })
  assert.match(drop, /모두 삭제/)
  assert.doesNotMatch(drop, /계속 나옵니다 —/)

  // 서버가 DB 삭제를 시작만 했을 때 - 끝났다고 쓰지 않는다 (keep 은 지우지 않으니 그대로)
  const pendingSnap = dbDeleteResult({ state: 'deleting', policy: 'snapshot' })
  assert.match(pendingSnap, /삭제를 시작했습니다/)
  assert.match(pendingSnap, /최종 스냅샷/)
  assert.doesNotMatch(pendingSnap, /지웠습니다|삭제했습니다/)
  const pendingDrop = dbDeleteResult({ state: 'deleting', policy: 'drop' })
  assert.match(pendingDrop, /삭제를 시작했습니다/)
  assert.doesNotMatch(pendingDrop, /삭제했습니다|요금은 더 나오지 않습니다/)
  assert.match(dbDeleteResult({ state: 'deleting', policy: 'keep' }), /그대로 두었습니다/)
  assert.match(dbDeleteResult({ policy: 'weird' }), /AWS 콘솔/)
  assert.equal(dbDeleteResult(null), '')
  assert.equal(dbDeleteResult(undefined), '')
  assert.equal(dbDeleteResult('x'), '')
})

test('dbStateLabel: every state and unknown', () => {
  const expected = {
    detected: '아직 안 만듦', creating: '만드는 중', available: '사용 가능', snapshotting: '스냅샷 만드는 중',
    snapshotted: '멈춤 (스냅샷만 남음)', restoring: '복원 중', deleting: '삭제 중', deleted: '삭제됨', failed: '실패', kept: '그대로 둠',
  }
  for (const [state, label] of Object.entries(expected)) assert.equal(dbStateLabel(state), label)
  assert.equal(dbStateLabel('mystery'), 'mystery')
  assert.equal(dbStateLabel(null), '알 수 없음')
  assert.equal(dbStateLabel(undefined), '알 수 없음')
})

test('dbStatusBadge: label and tone', () => {
  assert.deepEqual(dbStatusBadge('available'), { label: '사용 가능', tone: 'ok' })
  assert.deepEqual(dbStatusBadge('creating'), { label: '만드는 중', tone: 'run' })
  assert.deepEqual(dbStatusBadge('failed'), { label: '실패', tone: 'err' })
  assert.deepEqual(dbStatusBadge('detected'), { label: '아직 안 만듦', tone: 'exp' })
  assert.deepEqual(dbStatusBadge('deleted'), { label: '삭제됨', tone: '' })
  assert.equal(dbStatusBadge(null).tone, '')
})

test('provisioning_db has a status label and a step; the step hides unless db_mode is create', () => {
  assert.equal(STATUS_LABEL.provisioning_db, 'DB 준비 중')
  assert.ok(STEPS.some((step) => step.key === 'provisioning_db' && step.label === 'DB 준비'))
  assert.ok(PROGRESS.includes('provisioning_db'))
  assert.equal(dbShowsStep({ db_mode: 'create' }), true)
  assert.equal(dbShowsStep({ db_mode: 'none' }), false)
  assert.equal(dbShowsStep({ db_mode: null }), false)
  assert.equal(dbShowsStep({}), false)
  assert.equal(dbShowsStep(null), false)
  // 이미 DB 단계에 와 있거나 DB 단계에서 실패했으면 항상 보인다
  assert.equal(dbShowsStep({ db_mode: null, status: 'provisioning_db' }), true)
  assert.equal(dbShowsStep({ db_mode: 'none', status: 'failed', error_step: 'provisioning_db' }), true)
})

test('dbNeedsQuestion: only needs_input with a detected database', () => {
  assert.equal(dbNeedsQuestion({ status: 'needs_input', database: { state: 'detected' } }), true)
  assert.equal(dbNeedsQuestion({ status: 'needs_input', database: { state: 'available' } }), false)
  assert.equal(dbNeedsQuestion({ status: 'needs_input', db_mode: null, database: { state: 'detected' } }), true)
  assert.equal(dbNeedsQuestion({ status: 'needs_input', database: { state: 'detected' }, db_mode: undefined }), true)
  // 'none'·'create' 로 답한 뒤 환경변수 때문에 다시 입력 대기가 돼도 DB 를 또 묻지 않는다 (환경변수 카드가 보여야 한다)
  assert.equal(dbNeedsQuestion({ status: 'needs_input', db_mode: 'none', database: { state: 'detected' } }), false)
  assert.equal(dbNeedsQuestion({ status: 'needs_input', db_mode: 'create', database: { state: 'detected' } }), false)
  assert.equal(dbNeedsQuestion({ status: 'needs_input', database: null }), false)
  assert.equal(dbNeedsQuestion({ status: 'running', database: { state: 'detected' } }), false)
  assert.equal(dbNeedsQuestion(null), false)
  assert.equal(dbNeedsQuestion({}), false)
})

test('dbAnswerPayload: create carries the policy, none and cancel do not', () => {
  assert.deepEqual(dbAnswerPayload('create', 'keep'), { mode: 'create', delete_policy: 'keep' })
  assert.deepEqual(dbAnswerPayload('create'), { mode: 'create', delete_policy: 'snapshot' })
  assert.deepEqual(dbAnswerPayload('create', 'bogus'), { mode: 'create', delete_policy: 'snapshot' })
  assert.deepEqual(dbAnswerPayload('none', 'drop'), { mode: 'none' })
  assert.deepEqual(dbAnswerPayload('cancel', 'drop'), { mode: 'cancel' })
  assert.throws(() => dbAnswerPayload('later', 'snapshot'))
})

test('dbDropConfirmOk: the exact name only', () => {
  assert.equal(dbDropConfirmOk('owner/repo', 'owner/repo'), true)
  assert.equal(dbDropConfirmOk('  owner/repo  ', 'owner/repo'), true)
  assert.equal(dbDropConfirmOk('Owner/Repo', 'owner/repo'), false)
  assert.equal(dbDropConfirmOk('owner/rep', 'owner/repo'), false)
  assert.equal(dbDropConfirmOk('', 'owner/repo'), false)
  assert.equal(dbDropConfirmOk('', ''), false)
  assert.equal(dbDropConfirmOk(null, 'owner/repo'), false)
  assert.equal(dbDropConfirmOk('owner/repo', null), false)
})

test('dbCardSummary: shows engine, host, port, state, policy and nothing secret', () => {
  const hostile = {
    d_id: 2, engine: 'postgres', state: 'available', endpoint: 'dw-db-2.abc.ap-northeast-2.rds.amazonaws.com', port: 5432,
    delete_policy: 'snapshot', snapshot_id: null, env_names: ['DATABASE_URL'],
    password: 'hunter2', secret_arn: 'arn:aws:secretsmanager:ap-northeast-2:123456789012:secret:dw-db-2-abc',
    database_url: 'postgres://app:hunter2@dw-db-2.abc.rds.amazonaws.com:5432/app', url: 'postgres://x', need_json: '{"a":1}',
    security_group: 'sg-0123', subnet_group: 'dw-subnets',
  }
  const out = dbCardSummary(hostile)
  assert.equal(out.engine, 'PostgreSQL')
  assert.equal(out.host, 'dw-db-2.abc.ap-northeast-2.rds.amazonaws.com')
  assert.equal(out.port, 5432)
  assert.equal(out.hostPort, 'dw-db-2.abc.ap-northeast-2.rds.amazonaws.com:5432')
  assert.equal(out.stateLabel, '사용 가능')
  assert.equal(out.policyLabel, '스냅샷 남기고 삭제 (기본)')
  const text = JSON.stringify(out)
  for (const bad of ['hunter2', 'arn:', 'secretsmanager', 'postgres://', 'need_json', 'sg-0123', 'dw-subnets', 'DATABASE_URL']) {
    assert.ok(!text.includes(bad), `leaked ${bad}`)
  }
})

test('dbCardSummary: an endpoint that is really a url is cut to the host; junk is dropped', () => {
  const out = dbCardSummary({ engine: 'postgres', state: 'available', endpoint: 'postgres://app:hunter2@db.example.com:5432/app', port: 5432, delete_policy: 'keep' })
  assert.equal(out.host, 'db.example.com')
  assert.ok(!JSON.stringify(out).includes('hunter2'))
  const junk = dbCardSummary({ engine: 'postgres', state: 'available', endpoint: 'arn:aws:rds:x', port: 'abc', delete_policy: 'keep' })
  assert.equal(junk.host, null)
  assert.equal(junk.port, null)
  assert.equal(junk.hostPort, null)
  const noEndpoint = dbCardSummary({ engine: 'postgres', state: 'creating', endpoint: null, port: null, delete_policy: 'snapshot' })
  assert.equal(noEndpoint.hostPort, null)
  assert.equal(dbCardSummary(null), null)
  assert.equal(dbCardSummary('x'), null)
})

test('dbCardSummary: snapshot id is shown only when it is a plain name', () => {
  assert.equal(dbCardSummary({ state: 'snapshotted', snapshot_id: 'dw-stop-7-20261207010101' }).snapshotId, 'dw-stop-7-20261207010101')
  assert.equal(dbCardSummary({ state: 'snapshotted', snapshot_id: 'arn:aws:rds:ap-northeast-2:1:snapshot:x' }).snapshotId, null)
  assert.equal(dbCardSummary({ state: 'available' }).snapshotId, null)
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

test('dbCostLines: DB rows only, stopped-only rows labelled, stopped monthly shown', () => {
  const out = dbCostLines(ESTIMATE)
  assert.deepEqual(out.rows.map((r) => r.name), ['RDS (PostgreSQL)', 'RDS 저장소', 'DB 스냅샷(멈춤 중)', '비밀 저장(Secrets Manager)'])
  assert.match(out.rows[0].price, /\$0\.0160/)
  assert.match(out.rows[0].price, /\$11\.68/)
  assert.equal(out.rows[2].stoppedOnly, true)
  assert.match(out.rows[2].price, /멈춰 있는 동안/)
  assert.match(out.rows[2].price, /\$1\.90/)
  assert.equal(out.partialText, null)
  assert.match(out.stoppedText, /\$2\.12/)
})

test('dbCostLines: unknown price is "가격 미확인" and the total is flagged partial', () => {
  const estimate = {
    ...ESTIMATE,
    total_is_partial: true,
    stopped_monthly_usd: null,
    components: [
      { name: 'RDS (PostgreSQL)', hourly_usd: null, monthly_usd: null, stopped_only: false, note: '가격 미확인 (가격 파일에 항목 없음)' },
      { name: 'DB 스냅샷(멈춤 중)', hourly_usd: null, monthly_usd: null, stopped_only: true, note: null },
      { name: '비밀 저장(Secrets Manager)', hourly_usd: 0.000548, monthly_usd: 0.4, stopped_only: false, note: null },
    ],
  }
  const out = dbCostLines(estimate)
  assert.equal(out.rows[0].price, '가격 미확인')
  assert.equal(out.rows[1].price, '가격 미확인')
  assert.doesNotMatch(JSON.stringify(out.rows[0]), /\$0\.00|\$-|NaN|null/)
  assert.match(out.partialText, /일부/)
  assert.match(out.stoppedText, /스냅샷 가격 미확인/)
})

test('dbCostLines: DB rows are recognised by structure first, then by the exact server names', () => {
  // 구조 표시(월 금액·멈춤 전용)가 있으면 이름이 달라도 DB 줄
  assert.equal(dbCostLines({ components: [{ name: 'x', hourly_usd: 0.01, monthly_usd: 7.3, stopped_only: false }] }).rows.length, 1)
  assert.equal(dbCostLines({ components: [{ name: 'y', hourly_usd: null, stopped_only: true }] }).rows.length, 1)
  // 가격 미확인인 켜진 줄은 구조 표시가 없어 정확한 이름으로만 안다
  assert.equal(dbCostLines({ components: [{ name: 'RDS (PostgreSQL)', hourly_usd: null, monthly_usd: null, stopped_only: false }] }).rows.length, 1)
  // 이름이 비슷하기만 한 다른 줄은 DB 줄이 아니다
  assert.equal(dbCostLines({ components: [{ name: 'RDS proxy', hourly_usd: 0.01 }, { name: 'DB 문서', hourly_usd: 0.01 }] }).rows.length, 0)
  const kept = withoutDbComponents({ hourly_usd: 1, components: [{ name: 'Fargate vCPU', hourly_usd: 0.01 }, { name: 'RDS (PostgreSQL)', hourly_usd: null }, { name: 'RDS proxy', hourly_usd: 0.01 }] })
  assert.deepEqual(kept.components.map((c) => c.name), ['Fargate vCPU', 'RDS proxy'])
  assert.equal(kept.hourly_usd, 1)
  assert.equal(withoutDbComponents(null), null)
})

test('dbCostLines: no database rows, empty or broken estimate', () => {
  const none = dbCostLines({ components: [{ name: 'Fargate vCPU', hourly_usd: 0.01 }] })
  assert.deepEqual(none.rows, [])
  assert.equal(none.partialText, null)
  assert.equal(none.stoppedText, null)
  assert.deepEqual(dbCostLines(null).rows, [])
  assert.deepEqual(dbCostLines({}).rows, [])
})

test('dbCostLines: foreign currency keeps the estimate currency', () => {
  const out = dbCostLines({ currency: 'KRW', components: [{ name: 'RDS (PostgreSQL)', hourly_usd: 20, monthly_usd: 14600 }] })
  assert.match(out.rows[0].price, /KRW/)
})

test('dbLeftoverItems / dbLeftoverText', () => {
  const line = '#7 https://github.com/o/r DB(snapshotted, 스냅샷 dw-stop-7-20261207010101, 비밀 남음)'
  assert.deepEqual(dbLeftoverItems([line, line, ' ', 3, null]), [line])
  assert.deepEqual(dbLeftoverItems('x'), [])
  assert.deepEqual(dbLeftoverItems(undefined), [])
  assert.equal(dbLeftoverText([]), '')
  assert.equal(dbLeftoverText(undefined), '')
  assert.match(dbLeftoverText([line]), /RDS/)
  assert.match(dbLeftoverText([line]), /Secrets Manager/)
  assert.match(dbLeftoverText([line]), /요금/)
})

test('dbHasLive / dbCanRetryStop', () => {
  assert.equal(dbHasLive({ state: 'available' }), true)
  assert.equal(dbHasLive({ state: 'snapshotted' }), true)
  assert.equal(dbHasLive({ state: 'failed' }), true)
  assert.equal(dbHasLive({ state: 'detected' }), false)
  assert.equal(dbHasLive({ state: 'deleted' }), false)
  assert.equal(dbHasLive(null), false)
  assert.equal(dbCanRetryStop({ status: 'stopped', database: { state: 'available' } }), true)
  assert.equal(dbCanRetryStop({ status: 'stopped', database: { state: 'snapshotting' } }), true)
  assert.equal(dbCanRetryStop({ status: 'stopped', database: { state: 'snapshotted' } }), false)
  assert.equal(dbCanRetryStop({ status: 'running', database: { state: 'available' } }), false)
  assert.equal(dbCanRetryStop({ status: 'stopped', database: null }), false)
  assert.equal(dbCanRetryStop(null), false)
})

test('dbAdviceCreatable / dbCreateOptions', () => {
  assert.equal(dbAdviceCreatable({ needs: [{ kind: 'database', supported: true }] }), true)
  assert.equal(dbAdviceCreatable({ needs: [{ kind: 'database', supported: false }] }), false)
  assert.equal(dbAdviceCreatable({ needs: [{ kind: 'cache', supported: true }] }), false)
  assert.equal(dbAdviceCreatable({}), false)
  assert.equal(dbAdviceCreatable(null), false)
  assert.deepEqual(dbCreateOptions(true, 'create', 'keep'), { db_mode: 'create', db_delete_policy: 'keep' })
  assert.deepEqual(dbCreateOptions(true, 'create', 'bogus'), { db_mode: 'create', db_delete_policy: 'snapshot' })
  assert.deepEqual(dbCreateOptions(true, 'none', 'keep'), { db_mode: 'none' })
  assert.deepEqual(dbCreateOptions(true, 'ask', 'keep'), {})
  assert.deepEqual(dbCreateOptions(false, 'create', 'keep'), {})
})

test('dbDeleteQuery: only live databases send a policy, drop adds confirm_drop', () => {
  assert.equal(dbDeleteQuery(false, 'drop'), '')
  assert.equal(dbDeleteQuery(true, 'snapshot'), '?db_policy=snapshot')
  assert.equal(dbDeleteQuery(true, 'keep'), '?db_policy=keep')
  assert.equal(dbDeleteQuery(true, 'drop'), '?db_policy=drop&confirm_drop=true')
  assert.equal(dbDeleteQuery(true, 'bogus'), '?db_policy=snapshot')
})

test('dbDeleteChoice: the recorded policy or snapshot', () => {
  assert.equal(dbDeleteChoice({ delete_policy: 'keep' }), 'keep')
  assert.equal(dbDeleteChoice({ delete_policy: 'weird' }), 'snapshot')
  assert.equal(dbDeleteChoice(null), 'snapshot')
})

test('dbDeleteLead: never says every charge stops while something of the DB is kept', () => {
  assert.match(dbDeleteLead(false, 'snapshot'), /요금이 모두 멈춥니다/)
  assert.match(dbDeleteLead(true, 'drop'), /요금이 모두 멈춥니다/)
  for (const policy of ['keep', 'snapshot', 'zzz', null]) {
    assert.doesNotMatch(dbDeleteLead(true, policy), /모두 멈/)
    assert.match(dbDeleteLead(true, policy), /계속 나옵니다\. 되돌릴 수 없습니다\./)
  }
  assert.match(dbDeleteLead(true, 'keep'), /DB·스냅샷의 요금/)
  assert.match(dbDeleteLead(true, 'snapshot'), /스냅샷·비밀의 보관 요금/)
})

test('dbHasResources: a live database alone is something to clean up', () => {
  assert.equal(dbHasResources({ database: { state: 'failed' } }), true)
  assert.equal(dbHasResources({ image_uri: 'x' }), true)
  assert.equal(dbHasResources({ service_arn: 'x' }), true)
  assert.equal(dbHasResources({ database: { state: 'detected' } }), false)
  assert.equal(dbHasResources({}), false)
})

test('failedStepTitle: step labels, not internal names', () => {
  assert.equal(failedStepTitle('provisioning_db'), 'DB 준비 단계 실패')
  assert.equal(failedStepTitle('building'), '빌드 단계 실패')
  assert.equal(failedStepTitle('mystery'), 'mystery 단계 실패')
  assert.equal(failedStepTitle(null), '배포 실패')
})

test('createdResources: the database and its secret are listed when the estimate includes a database', async () => {
  const { createdResources, CREATED_RESOURCES } = await import('../../features/pricing/ui/constants.js')
  assert.deepEqual(createdResources(false), CREATED_RESOURCES)
  assert.equal(createdResources(true).length, CREATED_RESOURCES.length + 1)
  assert.match(createdResources(true).at(-1), /RDS PostgreSQL.*비밀/)
})
