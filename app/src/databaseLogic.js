// 웹 features/deploys/ui/databaseLogic.js 와 같은 의미·같은 문구 (앱은 app/ 밖을 가져오지 않는다 - 한쪽을 고치면 다른 쪽도 고친다, 어긋나면 databaseLogic.drift.test.js 가 알린다)
// DB(RDS) 화면의 순수 로직 - 라벨·문구·요청 모양. 비밀번호·비밀 ARN·접속 주소 전체는 서버가 주지 않고, 혹시 와도 여기서 걸러 화면에 쓰지 않는다 (docs/api-spec.md "DB(RDS)")

// 금액 표기 - USD 는 $12.34, 그 외 통화는 12.34 KRW (웹 features/pricing/ui/costLogic.js 의 formatUsd 와 같다)
export function formatUsd(value, digits = 2, currency = 'USD') {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '-'
  const rounded = value.toFixed(digits)
  const text = Number(rounded) === 0 ? (0).toFixed(digits) : rounded
  return currency === 'USD' ? `$${text}` : `${text} ${currency}`
}

export const DB_POLICIES = ['snapshot', 'keep', 'drop']
const DEFAULT_POLICY = 'snapshot'

const POLICY_LABEL = {
  snapshot: '스냅샷 남기고 삭제 (기본)',
  keep: 'DB 그대로 두기 (요금 계속)',
  drop: 'DB와 데이터 모두 삭제 (되돌릴 수 없음)',
}

const POLICY_HELP = {
  snapshot: 'DB는 지우고 마지막 모습(스냅샷)을 남깁니다. 스냅샷 보관 요금이 계속 나옵니다.',
  keep: 'DB·스냅샷·비밀을 그대로 둡니다. DB 요금이 계속 나오며, AWS 콘솔의 RDS 에서 직접 지워야 멈춥니다.',
  drop: 'DB와 스냅샷·비밀까지 영구 삭제합니다. 스냅샷도 남지 않아 되돌릴 수 없습니다.',
}

const STATE_LABEL = {
  detected: '아직 안 만듦',
  creating: '만드는 중',
  available: '사용 가능',
  snapshotting: '스냅샷 만드는 중',
  snapshotted: '멈춤 (스냅샷만 남음)',
  restoring: '복원 중',
  deleting: '삭제 중',
  deleted: '삭제됨',
  failed: '실패',
  kept: '그대로 둠',
}

const STATE_TONE = {
  available: 'ok', creating: 'run', snapshotting: 'run', restoring: 'run', deleting: 'run', failed: 'err', detected: 'exp', kept: 'exp',
}

const LEFTOVER_GUIDE = 'AWS 콘솔의 RDS·Secrets Manager 에서 직접 확인하고 지워 주세요. 지우기 전까지 DB·스냅샷 요금이 계속 나올 수 있습니다.'

// 문자열이고 비어 있지 않은 값만
const text = (value) => (typeof value === 'string' && value.trim() ? value.trim() : null)

// 알려진 삭제 방식인지
const isPolicy = (policy) => DB_POLICIES.includes(policy)

// 삭제 방식 이름 - 모르는 값은 알 수 없다고
export const dbPolicyLabel = (policy) => POLICY_LABEL[policy] ?? '알 수 없는 삭제 방식'

// 삭제 방식 설명 한두 문장 - 모르는 값은 빈 글
export const dbPolicyHelp = (policy) => POLICY_HELP[policy] ?? ''

// 기록된 삭제 방식 - 모르거나 없으면 snapshot
export const dbDeleteChoice = (database) => (isPolicy(database?.delete_policy) ? database.delete_policy : DEFAULT_POLICY)

// 삭제 응답의 database 를 사용자 문장으로 - 없으면 빈 글
export function dbDeleteResult(result) {
  if (!result || typeof result !== 'object') return ''
  const snapshotId = text(result.snapshot_id)
  // 서버가 DB 처리를 백그라운드로 시작만 했다 (몇 분 걸린다) - 끝난 것처럼 쓰지 않는다. keep 은 아무것도 지우지 않으니 아래 문장 그대로
  if (result.state === 'deleting' && result.policy !== 'keep') {
    return result.policy === 'drop'
      ? 'DB 삭제를 시작했습니다. DB와 스냅샷·비밀을 모두 지우며 몇 분 걸립니다. 진행 상황은 배포 로그에서 볼 수 있습니다.'
      : 'DB 삭제를 시작했습니다. 최종 스냅샷을 남기고 지우며 몇 분 걸립니다. 스냅샷 보관 요금은 계속 나옵니다.'
  }
  if (result.policy === 'snapshot') {
    return snapshotId
      ? `DB를 지우고 스냅샷 ${snapshotId} 을(를) 남겼습니다. 스냅샷 보관 요금이 계속 나옵니다.`
      : 'DB를 지웠습니다. 스냅샷이 남았다면 보관 요금이 계속 나오니 AWS 콘솔의 RDS 에서 확인해 주세요.'
  }
  if (result.policy === 'keep') return 'DB를 그대로 두었습니다. DB 요금이 계속 나옵니다 — AWS 콘솔의 RDS 에서 직접 지워야 멈춥니다.'
  if (result.policy === 'drop') return 'DB와 스냅샷·비밀까지 모두 삭제했습니다. 이 DB의 요금은 더 나오지 않습니다.'
  return 'DB를 처리했습니다. 남은 것이 있는지 AWS 콘솔에서 확인해 주세요.'
}

// DB 상태 이름 - 모르는 문자열은 그대로, 문자열이 아니면 알 수 없음
export const dbStateLabel = (state) => STATE_LABEL[state] ?? (typeof state === 'string' && state ? state : '알 수 없음')

// DB 상태 배지 - { label, tone } (tone 은 ok·run·err·exp 또는 빈 글)
export const dbStatusBadge = (state) => ({ label: dbStateLabel(state), tone: STATE_TONE[state] ?? '' })

// 지금 DB 를 만들지 물어야 하는 배포인가 - 입력 대기 중이고, 감지만 된 DB 가 있고, 아직 답하지 않았을 때 (db_mode 가 null)
// 'none' 으로 답해도 DB 줄은 detected 로 남고 환경변수 때문에 다시 입력 대기가 될 수 있으니 db_mode 를 꼭 본다 (서버의 services_database_step 과 같은 조건)
export const dbNeedsQuestion = (deploy) => deploy?.status === 'needs_input' && deploy?.database?.state === 'detected' && (deploy.db_mode ?? null) === null

// 만들어져 있거나 흔적이 있는 DB 인가 - 감지만 됐거나 이미 지워진 것은 아니다 (삭제 때 방식을 묻는 기준)
export const dbHasLive = (database) => Boolean(database) && !['detected', 'deleted'].includes(database.state)

// 멈춘 배포인데 DB 가 아직 켜져 있어 [DB 멈춤 다시 시도]를 보일 때
export const dbCanRetryStop = (deploy) => deploy?.status === 'stopped' && ['available', 'snapshotting'].includes(deploy?.database?.state)

// DB 선택 요청 본문 - 만들 때만 삭제 방식을 싣는다 (모르는 값은 snapshot)
export function dbAnswerPayload(mode, policy) {
  if (mode === 'create') return { mode, delete_policy: isPolicy(policy) ? policy : DEFAULT_POLICY }
  if (mode === 'none' || mode === 'cancel') return { mode }
  throw new Error(`알 수 없는 DB 선택: ${mode}`)
}

// drop 은 이름을 똑같이 쳐야 열린다 (앞뒤 공백만 무시, 대소문자는 구분)
export const dbDropConfirmOk = (typed, name) => typeof typed === 'string' && typeof name === 'string' && name !== '' && typed.trim() === name

// 삭제 요청 쿼리 - 지울 DB 가 있을 때만 방식을 보내고, drop 이면 확인도 같이 (없으면 빈 글)
export function dbDeleteQuery(hasLive, policy) {
  if (!hasLive) return ''
  const chosen = isPolicy(policy) ? policy : DEFAULT_POLICY
  return `?db_policy=${chosen}${chosen === 'drop' ? '&confirm_drop=true' : ''}`
}

// 엔드포인트에서 호스트만 - 주소 전체·사용자·경로·포트가 섞여 와도 호스트 모양일 때만 남긴다
function hostOnly(endpoint) {
  const raw = text(endpoint)
  if (!raw) return null
  const [host, port, ...rest] = raw.replace(/^[a-z][a-z0-9+.-]*:\/\//i, '').split('/')[0].split('@').pop().split(':')
  if (rest.length > 0 || (port !== undefined && !/^\d+$/.test(port))) return null
  return /^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$/.test(host) ? host : null
}

// 스냅샷 이름 - 평범한 이름일 때만 (ARN 같은 것은 버린다)
const snapshotName = (value) => (/^[A-Za-z][A-Za-z0-9-]*$/.test(text(value) ?? '') ? text(value) : null)

// 상세 카드에 그릴 요약 - 정해 둔 항목만 꺼내므로 다른 필드(비밀번호·ARN·URL 등)는 있어도 나오지 않는다
export function dbCardSummary(database) {
  if (!database || typeof database !== 'object') return null
  const host = hostOnly(database.endpoint)
  const port = Number.isInteger(database.port) && database.port > 0 ? database.port : null
  const badge = dbStatusBadge(database.state)
  return {
    engine: database.engine === 'postgres' ? 'PostgreSQL' : '데이터베이스',
    host,
    port,
    hostPort: host && port ? `${host}:${port}` : host,
    state: typeof database.state === 'string' ? database.state : null,
    stateLabel: badge.label,
    tone: badge.tone,
    policy: dbDeleteChoice(database),
    policyLabel: dbPolicyLabel(dbDeleteChoice(database)),
    snapshotId: snapshotName(database.snapshot_id),
  }
}

// 서버(features/pricing/services.py)가 DB 줄에 붙이는 이름 네 개 - 가격을 모르는 켜진 줄은 monthly_usd·stopped_only 가 모두 비어 구조로는 DB 줄을 알 수 없어 이름이 유일한 표시다 (docs/api-spec.md "이 이름 그대로")
const DB_COMPONENT_NAMES = ['RDS (PostgreSQL)', 'RDS 저장소', 'DB 스냅샷(멈춤 중)', '비밀 저장(Secrets Manager)']

// 추정 응답 줄 중 DB 줄인지 - 구조 표시(멈춤 전용·월 금액은 DB 줄에만 채운다)가 있으면 그것으로, 없으면 위 정확한 이름으로
const isDbComponent = (c) => Boolean(c) && (c.stopped_only === true || typeof c.monthly_usd === 'number' || DB_COMPONENT_NAMES.includes(c.name))

// 추정에서 DB 줄을 뺀 나머지 (기본 줄 표용) - 합계는 그대로 둔다
export const withoutDbComponents = (estimate) => (estimate ? { ...estimate, components: (estimate.components || []).filter((c) => !isDbComponent(c)) } : estimate)

// 추정 응답의 DB 줄을 화면 줄로 - 가격을 모르는 줄은 "가격 미확인", 멈춤 전용 줄은 따로 표시한다
export function dbCostLines(estimate) {
  const e = estimate || {}
  const currency = e.currency || 'USD'
  const dbRows = (e.components || []).filter(isDbComponent)
  const rows = dbRows.map((c) => {
    const hourlyKnown = typeof c.hourly_usd === 'number'
    const monthlyKnown = typeof c.monthly_usd === 'number'
    let price = '가격 미확인'
    if (c.stopped_only) {
      if (monthlyKnown) price = `멈춰 있는 동안 한 달 약 ${formatUsd(c.monthly_usd, 2, currency)}`
      else price = '가격 미확인'
    } else if (hourlyKnown) {
      price = `시간당 ${formatUsd(c.hourly_usd, 4, currency)}${monthlyKnown ? ` (한 달 약 ${formatUsd(c.monthly_usd, 2, currency)})` : ''}`
    }
    return { name: c.name, price, note: c.note ?? null, stoppedOnly: c.stopped_only === true }
  })
  const partialText = rows.length > 0 && e.total_is_partial
    ? '가격을 모르는 줄이 있어 합계는 아는 값만 더한 일부 금액입니다.'
    : null
  let stoppedText = null
  if (rows.length > 0) {
    stoppedText = typeof e.stopped_monthly_usd === 'number'
      ? `멈춰 있는 동안(스냅샷 + 비밀)은 한 달 약 ${formatUsd(e.stopped_monthly_usd, 2, currency)}입니다. 스냅샷 크기는 상한(20GB)으로 잡은 값입니다.`
      : '멈춰 있는 동안 금액: 스냅샷 가격 미확인'
  }
  return { rows, partialText, stoppedText }
}

// 남은 DB 자원 줄 목록 - 문자열만, 공백 정리, 같은 줄은 한 번만 (React key 가 겹치지 않게)
export const dbLeftoverItems = (list) => (Array.isArray(list) ? [...new Set(list.filter((line) => typeof line === 'string' && line.trim()).map((line) => line.trim()))] : [])

// 남은 DB 자원 안내 글 - 남은 것이 없으면 빈 글
export const dbLeftoverText = (list) => (dbLeftoverItems(list).length > 0 ? LEFTOVER_GUIDE : '')

// 분석이 "DB 를 만들 수 있다"고 했는가 (needs[] 의 database 가 supported)
export const dbAdviceCreatable = (advice) => Boolean((advice?.needs || []).some((need) => need.kind === 'database' && need.supported === true))

// 배포 만들기 본문에 더할 DB 옵션 - 'create'·'none' 을 골랐을 때만 (ask 는 배포 뒤 입력 대기에서 묻는다)
export function dbCreateOptions(creatable, mode, policy) {
  if (!creatable) return {}
  if (mode === 'create') return { db_mode: 'create', db_delete_policy: isPolicy(policy) ? policy : DEFAULT_POLICY }
  if (mode === 'none') return { db_mode: 'none' }
  return {}
}

// "DB 준비" 단계 칸을 보일 배포인가 - DB 를 만들기로 했거나, 이미 그 단계에 있을 때만
export function dbShowsStep(deploy) {
  if (!deploy) return false
  return deploy.db_mode === 'create' || deploy.status === 'provisioning_db' || (deploy.status === 'failed' && deploy.error_step === 'provisioning_db')
}

// (앱 전용) 남은 DB 자원을 알림 한 덩이 글로 - 줄마다 한 줄, 맨 아래에 안내. 남은 것이 없으면 빈 글
export function dbLeftoverNotice(list) {
  const items = dbLeftoverItems(list)
  return items.length > 0 ? `남아 있는 DB 자원\n${items.join('\n')}\n${dbLeftoverText(items)}` : ''
}

// 삭제 창 첫 문장 - DB 를 남기거나 스냅샷을 남기면 요금이 계속 나오니 "모두 멈춘다"고 하지 않는다
export function dbDeleteLead(hasLive, policy) {
  const removed = 'AWS에 만든 ECS 서비스와 ECR 이미지가 함께 지워져'
  if (!hasLive || policy === 'drop') return `${removed} 이 배포의 요금이 모두 멈춥니다. 되돌릴 수 없습니다.`
  const left = policy === 'keep' ? '남기는 DB·스냅샷의 요금' : '남기는 스냅샷·비밀의 보관 요금'
  return `${removed} 그 요금은 멈추지만, ${left}은 계속 나옵니다. 되돌릴 수 없습니다.`
}

// 지울 것이 남은 배포인가 - 서비스·이미지가 없어도 DB 가 남아 있으면 정리할 수 있어야 한다 (DB 삭제가 실패한 뒤 다시 지울 길)
export const dbHasResources = (deploy) => Boolean(deploy?.service_arn || deploy?.image_uri) || dbHasLive(deploy?.database)
