import fs from 'fs'
import path from 'path'
import * as appLogic from '../databaseLogic'

// 앱 databaseLogic.js 는 웹 features/deploys/ui/databaseLogic.js 를 옮겨 적은 것이다 (앱은 app/ 밖을 가져오지 않는다)
// 웹 파일을 글로 읽어 같은 입력에 같은 출력을 내는지 겨룬다 - 한쪽만 고치면 여기서 실패한다
// 웹 파일이 없으면(app 폴더만 따로 쓸 때) 건너뛴다
const WEB_FILE = path.resolve(__dirname, '..', '..', '..', 'features', 'deploys', 'ui', 'databaseLogic.js')
const APP_ONLY = ['dbLeftoverNotice']
const hasWeb = fs.existsSync(WEB_FILE)

// 웹 모듈을 불러온다 - import 줄을 떼고 formatUsd 는 앱 것으로 대신 넣는다 (formatUsd 는 아래에서 따로 겨룬다)
function loadWeb() {
  const source = fs.readFileSync(WEB_FILE, 'utf8')
  const names = [...source.matchAll(/^export (?:const|function) (\w+)/gm)].map((m) => m[1])
  const body = source
    .replace(/^import .*$/gm, '')
    .replace(/^export (const|function) /gm, '$1 ')
  const factory = new Function('formatUsd', `${body}\nreturn { ${names.join(', ')} }`)
  return factory(appLogic.formatUsd)
}

const describeIf = hasWeb ? describe : describe.skip

describeIf('웹 databaseLogic.js 와 같은 동작', () => {
  const web = hasWeb ? loadWeb() : {}

  test('웹이 내보내는 이름을 앱도 모두 내보낸다 (앱 전용 이름만 더 있다)', () => {
    const appNames = Object.keys(appLogic).filter((name) => name !== 'formatUsd' && !APP_ONLY.includes(name)).sort()
    expect(appNames).toEqual(Object.keys(web).sort())
  })

  test('라벨·설명·상태 이름이 같다', () => {
    expect(appLogic.DB_POLICIES).toEqual(web.DB_POLICIES)
    const states = ['detected', 'creating', 'available', 'snapshotting', 'snapshotted', 'restoring', 'deleting', 'deleted', 'failed', 'kept', 'mystery', null, undefined, 3]
    for (const state of states) {
      expect(appLogic.dbStateLabel(state)).toBe(web.dbStateLabel(state))
      expect(appLogic.dbStatusBadge(state)).toEqual(web.dbStatusBadge(state))
    }
    for (const policy of [...web.DB_POLICIES, 'zzz', null, undefined]) {
      expect(appLogic.dbPolicyLabel(policy)).toBe(web.dbPolicyLabel(policy))
      expect(appLogic.dbPolicyHelp(policy)).toBe(web.dbPolicyHelp(policy))
      expect(appLogic.dbDeleteChoice({ delete_policy: policy })).toBe(web.dbDeleteChoice({ delete_policy: policy }))
      expect(appLogic.dbDeleteQuery(true, policy)).toBe(web.dbDeleteQuery(true, policy))
      expect(appLogic.dbCreateOptions(true, 'create', policy)).toEqual(web.dbCreateOptions(true, 'create', policy))
      expect(appLogic.dbAnswerPayload('create', policy)).toEqual(web.dbAnswerPayload('create', policy))
    }
  })

  test('삭제 결과·남은 자원 안내 문장이 같다', () => {
    const results = [
      { policy: 'snapshot', snapshot_id: 'dw-final-7-1' }, { policy: 'snapshot', snapshot_id: null }, { policy: 'keep' },
      { policy: 'drop' }, { policy: 'weird' }, null, undefined, 'x',
      { state: 'deleting', policy: 'snapshot' }, { state: 'deleting', policy: 'drop' }, { state: 'deleting', policy: 'keep' }, { state: 'deleting' },
    ]
    for (const result of results) expect(appLogic.dbDeleteResult(result)).toBe(web.dbDeleteResult(result))
    const lines = [['a', 'a', ' ', 3], [], undefined, 'x']
    for (const list of lines) {
      expect(appLogic.dbLeftoverItems(list)).toEqual(web.dbLeftoverItems(list))
      expect(appLogic.dbLeftoverText(list)).toBe(web.dbLeftoverText(list))
    }
  })

  test('판단 함수가 같은 답을 낸다', () => {
    const statuses = ['needs_input', 'running', 'stopped', 'provisioning_db', 'failed']
    const modes = [null, undefined, 'none', 'create']
    const states = ['detected', 'available', 'snapshotting', 'snapshotted', 'deleted', 'failed']
    for (const status of statuses) {
      for (const db_mode of modes) {
        for (const state of states) {
          const deploy = { status, db_mode, error_step: 'provisioning_db', database: { state } }
          expect(appLogic.dbNeedsQuestion(deploy)).toBe(web.dbNeedsQuestion(deploy))
          expect(appLogic.dbCanRetryStop(deploy)).toBe(web.dbCanRetryStop(deploy))
          expect(appLogic.dbShowsStep(deploy)).toBe(web.dbShowsStep(deploy))
          expect(appLogic.dbHasLive(deploy.database)).toBe(web.dbHasLive(deploy.database))
        }
      }
    }
    // 만들지 않는 답(none·cancel)은 방식이 없고, 알 수 없는 답은 둘 다 던진다
    for (const mode of ['none', 'cancel']) expect(appLogic.dbAnswerPayload(mode)).toEqual(web.dbAnswerPayload(mode))
    expect(() => appLogic.dbAnswerPayload('later')).toThrow()
    expect(() => web.dbAnswerPayload('later')).toThrow()
    // 지울 DB 가 없으면 쿼리도 없다
    for (const policy of ['snapshot', 'drop', 'bogus', undefined]) expect(appLogic.dbDeleteQuery(false, policy)).toBe(web.dbDeleteQuery(false, policy))
    expect(web.dbDeleteQuery(false, 'drop')).toBe('')
    for (const typed of ['a/b', ' a/b ', 'A/B', '', null]) expect(appLogic.dbDropConfirmOk(typed, 'a/b')).toBe(web.dbDropConfirmOk(typed, 'a/b'))
    const advice = { needs: [{ kind: 'database', supported: true }] }
    expect(appLogic.dbAdviceCreatable(advice)).toBe(web.dbAdviceCreatable(advice))
  })

  test('카드 요약과 비용 줄이 같다', () => {
    const databases = [
      { engine: 'postgres', state: 'available', endpoint: 'db.example.com', port: 5432, delete_policy: 'keep', password: 'x' },
      { engine: 'postgres', state: 'snapshotted', endpoint: 'postgres://u:p@h.example.com:5432/d', snapshot_id: 'dw-stop-7-1' },
      { engine: 'postgres', state: 'available', endpoint: 'arn:aws:rds:x', port: 'abc', snapshot_id: 'arn:aws:rds:x' },
      null, 'x',
    ]
    // postgres 가 아닌 엔진 이름과 엔진이 없는 경우
    databases.push({ engine: 'mysql', state: 'available', endpoint: 'db.example.com', port: 3306 }, { state: 'creating' })
    expect(appLogic.dbCardSummary({ engine: 'mysql', state: 'available' }).engine).toBe('데이터베이스')
    for (const database of databases) expect(appLogic.dbCardSummary(database)).toEqual(web.dbCardSummary(database))
    const estimates = [
      null, {},
      { currency: 'USD', total_is_partial: true, stopped_monthly_usd: null, components: [
        { name: 'RDS (PostgreSQL)', hourly_usd: null, monthly_usd: null }, { name: 'Fargate vCPU', hourly_usd: 0.01 },
        { name: 'DB 스냅샷(멈춤 중)', hourly_usd: null, monthly_usd: 1.9, stopped_only: true, note: '20GB 상한' },
      ] },
      { currency: 'KRW', stopped_monthly_usd: 2.12, components: [{ name: 'RDS 저장소', hourly_usd: 0.0032, monthly_usd: 2.3 }] },
    ]
    for (const estimate of estimates) {
      expect(appLogic.dbCostLines(estimate)).toEqual(web.dbCostLines(estimate))
      expect(appLogic.withoutDbComponents(estimate)).toEqual(web.withoutDbComponents(estimate))
    }
  })

  test('formatUsd 는 웹 costLogic.js 의 것과 같은 모양을 낸다', () => {
    const costFile = path.resolve(__dirname, '..', '..', '..', 'features', 'pricing', 'ui', 'costLogic.js')
    if (!fs.existsSync(costFile)) return
    const source = fs.readFileSync(costFile, 'utf8')
    const match = source.match(/export function formatUsd[\s\S]*?\r?\n}\r?\n/)
    const isNum = (value) => typeof value === 'number' && Number.isFinite(value)
    const webFormat = new Function('isNum', `${match[0].replace('export ', '')}\nreturn formatUsd`)(isNum)
    for (const [value, digits, currency] of [[1.234, 2], [0.016, 4], [-0.001, 2], [5, 2, 'KRW'], [null, 2], ['3', 2], [0, 4]]) {
      expect(appLogic.formatUsd(value, digits, currency)).toBe(webFormat(value, digits, currency))
    }
  })
})

describeIf('웹 databaseLogic.js 와 같은 삭제 안내·정리 대상', () => {
  const web = hasWeb ? loadWeb() : {}

  test('삭제 창 첫 문장과 정리할 자원 판단이 같다', () => {
    for (const hasLive of [true, false]) {
      for (const policy of [...(web.DB_POLICIES ?? []), 'zzz', null]) {
        expect(appLogic.dbDeleteLead(hasLive, policy)).toBe(web.dbDeleteLead(hasLive, policy))
      }
    }
    for (const deploy of [{}, null, { image_uri: 'i' }, { service_arn: 's' }, { database: { state: 'failed' } }, { database: { state: 'detected' } }]) {
      expect(appLogic.dbHasResources(deploy)).toBe(web.dbHasResources(deploy))
    }
  })
})
