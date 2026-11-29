import { AWS_STATUS_LABEL, GITHUB_CALLBACK_OK, GITHUB_CALLBACK_ERROR_TEXT } from './constants.js'

// 설치 콜백이 돌려보낸 주소(?connected=…)를 읽는다 - connected: 연결 성공, error: 보일 안내 글(없으면 null), known: 우리가 아는 값인가 (주소를 정리할지 정한다)
export function githubCallbackResult(search) {
  const value = new URLSearchParams(search || '').get('connected')
  const connected = value === GITHUB_CALLBACK_OK
  const error = Object.hasOwn(GITHUB_CALLBACK_ERROR_TEXT, value) ? GITHUB_CALLBACK_ERROR_TEXT[value] : null
  return { connected, error, known: connected || error !== null }
}


// 스택 생성 주소에서 스택 목록 주소를 만든다 - 같은 콘솔·리전의 목록 화면 (이미 있는 스택을 업데이트할 때)
export function stackListUrl(setup) {
  return String((setup && setup.stack_create_url) || '').replace(/#\/stacks\/create$/, '#/stacks')
}

// 퀵 생성 연결 확인 (빠른 방법) - 확인 간격·제한 시간 (명세: 5초마다 5분까지)
export const CONNECT_POLL_INTERVAL_MS = 5000
export const CONNECT_POLL_TIMEOUT_MS = 5 * 60 * 1000
export const CONNECT_REQUEST_TIMEOUT_MS = 15000
export const CONNECT_REQUEST_TIMEOUT_TEXT = '서버 응답이 늦습니다'
export const CONNECT_WAITING_TEXT = '스택이 만들어지길 기다리는 중…'
export const CONNECT_TIMEOUT_TEXT = '5분이 지나도 연결을 확인하지 못했습니다. AWS 콘솔에서 스택 상태가 CREATE_COMPLETE 인지, 입력한 계정 번호가 맞는지 확인한 뒤 [연결 확인]을 다시 눌러 주세요. 이미 있던 스택이면 "이미 deploy-wizard 스택이 있으면 (업데이트)" 안내로 ExternalId 를 바꾸세요'

// 입력한 AWS 계정 번호에서 공백·하이픈만 걷어 낸다 (콘솔 오른쪽 위에 "1234-5678-9012" 로 보인다). 다른 글자는 그대로 둬서 검증에서 걸리게 한다
export function normalizeAccountNumber(raw) {
  return String(raw ?? '').replace(/[\s\u00a0-]+/g, '')
}

// 정확히 숫자 12자리인가
export function isValidAccountNumber(raw) {
  return /^\d{12}$/.test(normalizeAccountNumber(raw))
}

// 계정 번호 입력 안내 - 올바르면 빈 글, 아니면 보일 한국어 안내 (아직 아무것도 안 넣었으면 빈 글)
export function accountNumberHint(raw) {
  const value = normalizeAccountNumber(raw)
  if (value === '' || /^\d{12}$/.test(value)) return ''
  if (/\D/.test(value)) return '계정 번호는 숫자 12자리입니다 (공백·하이픈은 알아서 뺍니다)'
  return `숫자 12자리여야 합니다 (지금 ${value.length}자리)`
}

// 번호 조회 (이미 연결한 내 계정 알림) - 번호가 12자리가 되고 이만큼 가만히 있으면 한 번 묻는다
export const LOOKUP_DEBOUNCE_MS = 400

// 이미 연결한 계정이 있을 때 보일 안내 글 - existing: 서버가 돌려준 { a_id, label, status }, 없으면 빈 글. 입력한 번호는 글에 넣지 않는다
// currentAId: 지금 이 안내가 다루는 계정(setup.a_id) - 조회 결과가 바로 그 계정이면 새로 만드는 것과 무관하니 안내하지 않는다
export function existingAccountNotice(existing, currentAId) {
  if (!existing || typeof existing.label !== 'string') return ''
  if (currentAId !== undefined && currentAId !== null && existing.a_id === currentAId) return ''
  const state = Object.hasOwn(AWS_STATUS_LABEL, existing.status) ? ` (${AWS_STATUS_LABEL[existing.status]})` : ''
  return `이 AWS 계정은 이미 '${existing.label}' 으로 연결되어 있습니다${state}. 새로 만들면 AWS 의 역할이 새 ExternalId 로 바뀌어 기존 연결이 끊어집니다. 기존 연결을 쓰려면 이 창을 닫고 계정 화면에서 [선택]하세요. 그래도 새로 연결하려면 계속하세요.`
}

// 번호 조회 관리자 - schedule(입력값): 입력이 바뀔 때마다 부른다. 12자리가 되면 delayMs 뒤 lookup(번호) 를 한 번 부르고 결과를 onResult(existing|null) 로 알린다
// 입력이 바뀌면 이전 안내는 곧바로 지우고(onResult(null)), 늦게 온 이전 응답은 버린다. 같은 번호(공백·하이픈만 다른 것 포함)로 다시 불러도 다시 묻지 않는다. 조회 오류는 조용히 안내 없음으로 본다
// cancel(): 예약과 진행 중인 응답을 버린다 (안내 창이 닫히거나 화면이 사라질 때)
export function createAccountLookup({ lookup, onResult, setTimer = setTimeout, clearTimer = clearTimeout, delayMs = LOOKUP_DEBOUNCE_MS }) {
  let seq = 0
  let timer = null
  let key = null

  const drop = () => {
    seq += 1
    if (timer !== null) clearTimer(timer)
    timer = null
  }

  return {
    schedule(raw) {
      const number = isValidAccountNumber(raw) ? normalizeAccountNumber(raw) : null
      if (number === key) return
      drop()
      key = number
      onResult(null)
      if (number === null) return
      const mine = seq
      timer = setTimer(async () => {
        timer = null
        let existing = null
        try {
          const result = await lookup(number)
          existing = result && result.existing ? result.existing : null
        } catch {
          existing = null
        }
        if (mine === seq) onResult(existing)
      }, delayMs)
    },
    cancel() {
      drop()
      key = null
    },
  }
}

// 새 탭으로 열어도 되는 주소인가 - https 만 (서버가 준 값이어도 한 번 더 거른다). 아니면 null
export function safeHttpsUrl(value) {
  if (typeof value !== 'string' || value === '') return null
  try {
    return new URL(value).protocol === 'https:' ? value : null
  } catch {
    return null
  }
}

// 설치 시작 주소(서버가 준 값)로 이동해도 되는가 - 우리 서버의 /api/accounts/github/start?t=... 상대 주소(D7: 이 브라우저가 서버에서 nonce 쿠키를 받아야 한다)이거나 https. 아니면 null
export const GITHUB_START_PATH = '/api/accounts/github/start'
export function githubInstallTarget(value) {
  if (typeof value !== 'string' || value === '') return null
  if (value.startsWith(GITHUB_START_PATH + '?t=') && !/[\s\\]/.test(value)) return value
  return safeHttpsUrl(value)
}

// 연결 확인 한 번의 결과로 다음 행동을 정한다 - account: 서버가 돌려준 행, error: 던져진 오류(status 가 있다), elapsedMs: 시작한 뒤 흐른 시간
// action: done(연결됨) | continue(5초 뒤 다시) | stop(고쳐야 할 오류) | timeout(제한 시간 지남)
export function decideConnectPoll({ account = null, error = null, elapsedMs = 0 } = {}) {
  let step
  if (error) {
    const status = Number(error.status)
    // 503(일시 오류)·연결 끊김(status 0)은 다음 확인 때 다시 해 본다. 그 밖의 오류는 사용자가 고쳐야 하므로 멈춘다
    if (status === 503 || status === 0) step = { action: 'continue', message: `${error.message} — 5초 뒤 다시 확인합니다` }
    else step = { action: 'stop', message: error.message || '연결을 확인하지 못했습니다' }
  } else if (account && account.status === 'verified') {
    return { action: 'done', message: '' }
  } else {
    // 200 으로 온 invalid 는 확인 요청이 남긴 예전 행뿐이다 (확정 실패는 400) - 계속 기다린다
    step = { action: 'continue', message: CONNECT_WAITING_TEXT }
  }

  if (step.action === 'continue' && elapsedMs >= CONNECT_POLL_TIMEOUT_MS) return { action: 'timeout', message: CONNECT_TIMEOUT_TEXT }
  return step
}

// 연결 확인을 바로 한 번 하고, 기다려야 하면 5초마다 이어서 한다 - 멈추는 함수를 돌려준다 (멈춘 뒤 도착한 응답은 버린다)
// connect: () => Promise<행>, onStep(step, account): 매 응답마다 결과를 알린다 (done 이면 account 는 연결된 행)
export function startConnectPolling({ connect, onStep, now = Date.now, setTimer = setTimeout, clearTimer = clearTimeout, intervalMs = CONNECT_POLL_INTERVAL_MS, requestTimeoutMs = CONNECT_REQUEST_TIMEOUT_MS }) {
  let stopped = false
  let timer = null
  let requestTimer = null
  const startedAt = now()

  const tick = async () => {
    timer = null
    let account = null
    let error = null
    try {
      // 요청이 걸려 멈춰도 확인이 조용히 서지 않게 제한 시간이 지나면 연결 끊김(status 0)으로 본다
      account = await new Promise((resolve, reject) => {
        requestTimer = setTimer(() => {
          requestTimer = null
          reject(Object.assign(new Error(CONNECT_REQUEST_TIMEOUT_TEXT), { status: 0 }))
        }, requestTimeoutMs)
        try {
          Promise.resolve(connect()).then(resolve, reject)
        } catch (e) {
          reject(e)
        }
      })
    } catch (e) {
      error = e
    } finally {
      if (requestTimer !== null) clearTimer(requestTimer)
      requestTimer = null
    }
    if (stopped) return

    const step = decideConnectPoll({ account, error, elapsedMs: now() - startedAt })
    if (step.action !== 'continue') stopped = true
    onStep(step, account)
    if (step.action === 'continue' && !stopped) timer = setTimer(tick, intervalMs)
  }

  tick()
  return () => {
    stopped = true
    if (timer !== null) clearTimer(timer)
    timer = null
    if (requestTimer !== null) clearTimer(requestTimer)
    requestTimer = null
  }
}


// 이름 입력 창(블록 추가 / AWS 새 계정)의 글 - addTarget 이 null 이면 블록, c_id 면 그 블록의 AWS [계정 추가]. 닫기 버튼 이름은 앱과 같다
export function addModalView(addTarget, blockLabel) {
  if (addTarget === null || addTarget === undefined) {
    return {
      title: '연결 블록 추가',
      description: '이 블록을 구분할 이름을 정하세요 (서비스 이름이 아닙니다). 블록이 만들어지면 그 안에서 AWS와 GitHub를 하나씩 연결합니다.',
      submitText: '추가',
      closeLabel: '블록 추가 닫기',
    }
  }

  return {
    title: 'AWS 계정 추가',
    description: '새로 연결할 AWS 계정을 구분할 이름을 정하세요. [다음]을 누르면 안내 창이 뜹니다. 연결을 마친 뒤 상자에서 화살표로 찾아 [선택]하면 이 블록에 이어집니다.',
    submitText: '다음',
    closeLabel: `${blockLabel || ''} AWS 계정 추가 닫기`.trim(),
  }
}

// 이름 창의 [추가]/[다음]을 누를 수 있는가 - 요청 중이거나 이름이 비었으면 잠근다
export function canSubmitAddModal(label, busy) {
  return !busy && String(label ?? '').trim() !== ''
}
