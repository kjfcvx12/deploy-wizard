import { useEffect, useId, useRef, useState } from 'react'

import { accountsApi } from './api.js'
import {
  CONNECT_WAITING_TEXT, accountNumberHint, createAccountLookup, existingAccountNotice, isValidAccountNumber, normalizeAccountNumber, safeHttpsUrl, stackListUrl, startConnectPolling,
} from './logic.js'
import { CONSOLE_ERRORS, CONSOLE_ERRORS_NOTE, CONSOLE_ERRORS_TITLE } from './consoleErrors.js'

const STACK_NAME = 'deploy-wizard'
const TEMPLATE_FILE = 'deploy_wizard_role.yaml'
const EXISTING_STACK_TITLE = `기존 ${STACK_NAME} 스택 (업데이트)`

// 값 하나를 클립보드로 - 콘솔 입력 칸에 그대로 붙여넣게 한다
function CopyButton({ value }) {
  const [done, setDone] = useState(false)
  const timer = useRef(null)

  useEffect(() => () => clearTimeout(timer.current), [])

  const copy = async (e) => {
    // 모달 밖(body)은 선택이 안 되므로 대화상자 안을 쓴다. await 뒤에는 이벤트 대상이 사라지므로 먼저 잡아 둔다
    const host = e.currentTarget.closest('dialog') || document.body

    try {
      await navigator.clipboard.writeText(value)
    } catch {
      // 클립보드 권한이 막힌 브라우저 - 임시 입력 칸으로 복사한다
      const area = document.createElement('textarea')
      area.value = value
      host.appendChild(area)
      area.select()
      document.execCommand('copy')
      area.remove()
    }
    setDone(true)
    clearTimeout(timer.current)
    timer.current = setTimeout(() => setDone(false), 1500)
  }

  return <button type="button" className={`copy ${done ? 'done' : ''}`} onClick={copy}>{done ? '복사됨' : '복사'}</button>
}

// 콘솔 화면을 단순하게 그린 그림 한 장
export function Shot({ title, children }) {
  return (
    <figure className="shot">
      <figcaption className="shot-bar">{title}</figcaption>
      <div className="shot-body">{children}</div>
    </figure>
  )
}

// 그림 속 입력 칸 - 넣을 값이 들어 있고 옆에서 바로 복사한다
function ShotField({ label, value }) {
  return (
    <div>
      <div className="shot-label">{label}</div>
      <div className="shot-line">
        <div className="shot-input shot-mark">{value}</div>
        <CopyButton value={value} />
      </div>
    </div>
  )
}

export function Step({ num, title, children }) {
  return (
    <div className="guide-step">
      <div className="guide-num">{num}</div>
      <div>
        <h3>{title}</h3>
        {children}
      </div>
    </div>
  )
}

// 이미 만든 deploy-wizard 스택을 업데이트하는 안내 (접힘) - 빠른 방법(standalone)과 직접 하기가 같은 글을 쓴다
// standalone(빠른 방법): 새 ExternalId 를 볼 곳이 이 안뿐이라 템플릿 받기 링크와 TrustedAwsAccountId·ExternalId 복사 칸을 같이 둔다
// 직접 하기: 같은 값이 바로 위 3단계에 있으므로 칸 없이 그 값을 쓰라고만 한다
function ExistingStackHelp({ setup, standalone }) {
  return (
    <details className="guide-exists">
      <summary className="small">{EXISTING_STACK_TITLE}</summary>
      <p className="small">
        "이미 존재합니다(already exists)" 오류가 나면 이 AWS 계정에 전에 만든 <b>{STACK_NAME}</b> 스택이 남아 있는 것입니다. 연결을 해제해도 사용자 계정의 스택은 지워지지 않고,
        IAM 역할 이름이 계정 전체에서 하나로 정해져 있어서 새 스택을 또 만들 수 없습니다. 새로 만들지 말고 <b>기존 스택을 업데이트</b>하세요.
      </p>
      <ol className="small">
        <li><a href={stackListUrl(setup)} target="_blank" rel="noreferrer">AWS 콘솔의 스택 목록 열기</a> (새 탭) → <b>{STACK_NAME}</b> 선택 → [업데이트] → "직접 업데이트"</li>
        <li>
          "기존 템플릿 교체" → "템플릿 파일 업로드"로 {standalone ? '' : '1단계에서 받은 '}{TEMPLATE_FILE} 올리기
          {standalone && <> (<a href={setup.template_download_url} target="_blank" rel="noreferrer">{TEMPLATE_FILE} 내려받기</a>)</>}
        </li>
        <li>
          파라미터의 TrustedAwsAccountId가 {standalone ? '아래 값' : '위 3단계의 값'}과 같은지 확인하고, <b>ExternalId를 {standalone ? '아래의 새 값' : '지금 보이는 새 값'}으로 바꿉니다</b> (예전 값이 남아 있으면 연결이 거절됩니다).
          {standalone && (
            <>
              <ShotField label="TrustedAwsAccountId" value={setup.our_account_id} />
              <ShotField label="ExternalId (새 값)" value={setup.external_id} />
            </>
          )}
        </li>
        <li>IAM 승인을 체크하고 [전송] → 상태가 UPDATE_COMPLETE 가 되면 {standalone ? '위의 "연결 확인"을 누릅니다' : '[출력] 탭의 RoleArn을 복사합니다'}</li>
      </ol>
      {standalone && <p className="muted small">ExternalId는 지금 한 번만 보여줍니다. 이 창을 닫으면 다시 볼 수 없으니, 예전 값을 새 값으로 꼭 바꾸세요. 바꾼 뒤 "연결 확인"을 누르세요.</p>}
      <p className="muted small">스택 목록에 {STACK_NAME} 이 안 보이면 다른 리전에 있는 것입니다. 오른쪽 위 리전을 바꿔 가며 찾으세요.</p>
    </details>
  )
}

// 빠른 방법 - 퀵 생성 링크로 스택을 만들고, 계정 번호만 알려 주면 서버가 역할을 찾아 연결한다 (5초마다 5분까지 확인)
// active 가 false 로 바뀌거나(대화상자 닫힘) 화면이 사라지면 확인을 멈춘다. 늦게 온 응답은 버린다
// 번호가 12자리가 되면 같은 번호로 이미 연결한 내 계정이 있는지 조용히 묻고, 있으면 막지 않는 안내를 보인다 (조회 오류는 안내 없음)
function QuickConnect({ setup, active, onConnected }) {
  const inputId = useId()
  const [number, setNumber] = useState('')
  const [state, setState] = useState({ phase: 'idle', message: '' })
  const [existing, setExisting] = useState(null)
  const stopRef = useRef(null)
  const lookupRef = useRef(null)
  const connectedRef = useRef(onConnected)
  const url = safeHttpsUrl(setup.quick_create_url)
  const existingText = existingAccountNotice(existing, setup.a_id)
  const waiting = state.phase === 'waiting'
  const hint = accountNumberHint(number)
  // 서버가 스택의 알림으로 번호를 저절로 받는 설정이면 번호 칸은 예비다 - 비워 두고 시작해도 된다
  const auto = setup.auto_connect === true
  const canStart = isValidAccountNumber(number) || (auto && number.trim() === '')

  useEffect(() => { connectedRef.current = onConnected })

  const halt = () => {
    stopRef.current?.()
    stopRef.current = null
  }

  useEffect(() => halt, [])

  if (!lookupRef.current) {
    lookupRef.current = createAccountLookup({ lookup: (aws_account_id) => accountsApi.lookupAws(aws_account_id), onResult: setExisting })
  }

  useEffect(() => () => lookupRef.current.cancel(), [])

  useEffect(() => {
    if (!active) {
      lookupRef.current.cancel()
      setExisting(null)
      return
    }
    lookupRef.current.schedule(number)
  }, [number, active])

  useEffect(() => {
    if (active) return
    halt()
    setState({ phase: 'idle', message: '' })
  }, [active])

  const start = () => {
    if (!canStart || stopRef.current) return
    const aws_account_id = number.trim() === '' ? null : normalizeAccountNumber(number)
    setState({ phase: 'waiting', message: CONNECT_WAITING_TEXT })

    stopRef.current = startConnectPolling({
      connect: () => accountsApi.connectAws(setup.a_id, aws_account_id),
      onStep: (step, account) => {
        if (step.action === 'continue') {
          setState({ phase: 'waiting', message: step.message })
          return
        }
        stopRef.current = null
        if (step.action === 'done') {
          setState({ phase: 'done', message: '연결을 확인했습니다' })
          connectedRef.current?.(account)
        } else {
          setState({ phase: 'error', message: step.message })
        }
      },
    })
  }

  const cancel = () => {
    halt()
    setState({ phase: 'idle', message: '' })
  }

  return (
    <section className="quick-connect">
      <h3 className="quick-title">빠른 방법</h3>
      <p className="muted small">AWS 콘솔의 스택 생성 화면이 값이 채워진 채로 열립니다. 파일을 올리거나 값을 복사할 필요가 없습니다.</p>

      <Step num={1} title={auto ? 'AWS 계정 번호 (비워 둬도 됩니다)' : 'AWS 계정 번호 넣기'}>
        <p className="small">{auto
          ? '스택이 만들어지면 서버가 번호를 알아서 받으니 비워 두세요. 자동으로 안 될 때만 AWS 콘솔 오른쪽 위 내 이름 밑의 12자리 숫자를 넣습니다.'
          : 'AWS 콘솔 오른쪽 위 내 이름을 누르면 보이는 12자리 숫자입니다. 공백이나 하이픈이 있어도 됩니다.'}</p>
        <div className="row">
          <label className="small" htmlFor={inputId}>AWS 계정 번호</label>
          <input
            id={inputId}
            className="grow"
            inputMode="numeric"
            autoComplete="off"
            placeholder="1234-5678-9012"
            value={number}
            disabled={waiting}
            onChange={(e) => setNumber(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); start() } }}
          />
        </div>
        {hint && <p className="small quick-hint">{hint}</p>}
        <div role="status" aria-live="polite">
          {existingText && <div className="notice warn quick-existing">{existingText}</div>}
        </div>
      </Step>

      <Step num={2} title="AWS에서 스택 만들기">
        {url
          ? <p className="small"><a className="button-link primary" href={url} target="_blank" rel="noreferrer" onClick={start}>AWS에서 만들기</a> (새 탭) - {auto ? '누르는 순간 연결 확인도 저절로 시작됩니다' : '위에 번호를 넣었다면 누르는 순간 연결 확인도 저절로 시작됩니다'}</p>
          : <p className="small muted">열 수 있는 주소가 아닙니다. 아래 "직접 하기"를 따라 주세요.</p>}
        <p className="small">열린 화면 맨 아래에서 <b>IAM 리소스 생성 승인</b>을 체크하고 <b>[스택 생성]</b>을 누릅니다. 이 승인은 링크로 미리 체크할 수 없어 직접 눌러야 합니다.</p>
        <p className="muted small">이미 만든 <b>{STACK_NAME}</b> 스택이 있어서 "이미 존재합니다" 오류가 나면 아래 "{EXISTING_STACK_TITLE}" 안내를 따르세요.</p>
        <p className="muted small">AWS 콘솔에 영어 오류가 나오면 아래 "{CONSOLE_ERRORS_TITLE}" 도움말에서 뜻과 할 일을 찾아보세요.</p>
      </Step>

      <Step num={3} title="연결 확인">
        <div className="row">
          <button type="button" className="primary" onClick={start} disabled={waiting || !canStart}>연결 확인</button>
          {waiting && <button type="button" onClick={cancel}>그만 기다리기</button>}
        </div>
        <p className="small muted">스택이 만들어지는 데 1~2분 걸립니다. 위에서 [AWS에서 만들기]를 누르면 이 확인이 저절로 시작되어 5초마다 최대 5분까지 기다립니다. 멈췄거나 번호를 나중에 넣었다면 여기서 직접 누르세요.</p>
        <div role="status" aria-live="polite">
          {state.phase === 'waiting' && <p className="small quick-status">{state.message}</p>}
          {state.phase === 'error' && <div className="notice err">{state.message}</div>}
          {state.phase === 'done' && <div className="notice ok">{state.message}</div>}
        </div>
      </Step>

      <ExistingStackHelp setup={setup} standalone />
    </section>
  )
}

// AWS 콘솔에 영어로 나오는 오류의 뜻과 할 일 - 접힌 도움말. 빠른 방법과 직접 하기 어느 쪽에서든 보이도록 안내 맨 바깥에 둔다
function ConsoleErrorHelp() {
  return (
    <details className="console-errors">
      <summary className="small">{CONSOLE_ERRORS_TITLE}</summary>
      <p className="muted small">{CONSOLE_ERRORS_NOTE}</p>
      <ul className="console-error-list">
        {CONSOLE_ERRORS.map((item) => (
          <li key={item.id} className="console-error">
            {item.examples.map((text) => <code key={text}>{text}</code>)}
            <p className="small"><b>뜻</b> {item.meaning}</p>
            <p className="small"><b>할 일</b> {item.action}</p>
          </li>
        ))}
      </ul>
    </details>
  )
}

// 직접 하기 - 템플릿 파일을 내려받아 올리는 예전 안내 (M6). 템플릿 받기부터 RoleArn 복사까지, 콘솔 화면 순서 그대로
// quick: 빠른 방법 아래에 접혀 들어간 경우 - 기존 스택 업데이트 안내는 빠른 방법 쪽에 한 번만 두고 여기서는 가리키기만 한다
function ManualGuide({ setup, quick }) {
  return (
    <div>
      <p className="muted small">그림은 콘솔 화면을 단순하게 그린 것입니다. 실제 화면과 문구가 조금 다를 수 있습니다. 주황색 테두리가 직접 건드릴 곳입니다.</p>

      <Step num={1} title="템플릿 내려받기">
        <p className="small"><a href={setup.template_download_url} target="_blank" rel="noreferrer">{TEMPLATE_FILE} 내려받기</a> — 다운로드 폴더에 저장됩니다.</p>
      </Step>

      <Step num={2} title="스택 생성 화면에서 파일 올리기">
        <p className="small"><a href={setup.stack_create_url} target="_blank" rel="noreferrer">AWS 콘솔의 스택 생성 화면 열기</a> (새 탭)</p>
        <Shot title="CloudFormation › 스택 생성">
          <div className="shot-label">사전 조건 - 템플릿 준비</div>
          <div className="shot-line">
            <span className="shot-option on"><span className="shot-dot" />기존 템플릿 선택</span>
          </div>
          <div className="shot-label">템플릿 지정</div>
          <div className="shot-line">
            <span className="shot-option"><span className="shot-dot" />Amazon S3 URL</span>
            <span className="shot-option on shot-mark"><span className="shot-dot" />템플릿 파일 업로드</span>
          </div>
          <div className="shot-line">
            <span className="shot-option shot-mark">파일 선택</span>
            <span className="shot-file">{TEMPLATE_FILE}</span>
            <span className="shot-btn">다음</span>
          </div>
        </Shot>
      </Step>

      <Step num={3} title="스택 이름과 파라미터 넣기">
        <p className="small">값마다 [복사]를 눌러 같은 이름의 칸에 붙여넣습니다.</p>
        <Shot title="스택 세부 정보 지정">
          <ShotField label="스택 이름" value={STACK_NAME} />
          <div className="shot-label">파라미터</div>
          <ShotField label="TrustedAwsAccountId" value={setup.our_account_id} />
          <ShotField label="ExternalId" value={setup.external_id} />
          <div className="shot-line"><span className="shot-btn">다음</span></div>
        </Shot>
        <p className="muted small">ExternalId는 지금 한 번만 보여줍니다. 이 창을 닫으면 다시 볼 수 없습니다.</p>

        {quick
          ? <p className="muted small">이미 만든 {STACK_NAME} 스택이 있으면 위 "{EXISTING_STACK_TITLE}" 안내를 따르세요.</p>
          : <ExistingStackHelp setup={setup} />}
      </Step>

      <Step num={4} title="스택 옵션은 그대로 두고 [다음]">
        <p className="small">태그·권한·실패 옵션은 아무것도 바꾸지 않고 맨 아래 [다음]을 누릅니다.</p>
      </Step>

      <Step num={5} title="IAM 승인을 체크하고 [전송]">
        <Shot title="검토 및 생성 — 맨 아래">
          <div className="shot-label">기능</div>
          <div className="shot-line">
            <span className="shot-option on shot-mark"><span className="shot-box" />AWS CloudFormation에서 사용자 지정 이름으로 IAM 리소스를 생성할 수 있음을 승인합니다.</span>
          </div>
          <div className="shot-line"><span className="shot-btn">전송</span></div>
        </Shot>
        <p className="muted small">체크하지 않으면 생성이 거부됩니다. 만들어지는 것은 IAM 역할 3개뿐이고 비용은 없습니다.</p>
      </Step>

      <Step num={6} title="완료되면 [출력] 탭에서 RoleArn 복사">
        <p className="small">상태가 CREATE_COMPLETE 가 될 때까지 1~2분 기다립니다. 새로고침 버튼으로 확인합니다.</p>
        <Shot title={`스택 › ${STACK_NAME}`}>
          <div className="shot-line"><span className="badge ok">CREATE_COMPLETE</span></div>
          <div className="shot-tabs">
            <span>스택 정보</span><span>이벤트</span><span>리소스</span><span className="on shot-mark">출력</span>
          </div>
          <div className="shot-label">키 · 값</div>
          <div className="shot-line">
            <span>RoleArn</span>
            <div className="shot-input shot-mark">arn:aws:iam::…:role/DeployWizardCrossAccountRole</div>
          </div>
        </Shot>
        <p className="muted small">CREATE_FAILED 나 ROLLBACK 이 나오면 [이벤트] 탭의 빨간 줄 "상태 이유"를 확인하세요.</p>
      </Step>
    </div>
  )
}

// AWS 계정 연결 안내 - 서버가 퀵 생성 링크(quick_create_url)를 주면 "빠른 방법"이 맨 위에 오고 예전 안내는 접힌 "직접 하기" 안으로 들어간다
// children: 안내 뒤에 이어지는 RoleArn 붙여넣기 단계 (직접 하기 안으로 같이 들어간다). 링크가 없으면 예전과 똑같이 그린다
export default function AwsStackGuide({ setup, active = true, onConnected, children }) {
  if (!safeHttpsUrl(setup.quick_create_url)) {
    return (
      <>
        <ManualGuide setup={setup} />
        {children}
        <ConsoleErrorHelp />
      </>
    )
  }

  return (
    <>
      <QuickConnect key={setup.a_id} setup={setup} active={active} onConnected={onConnected} />
      <ConsoleErrorHelp />
      <details className="guide-manual">
        <summary>직접 하기 (파일 업로드)</summary>
        <ManualGuide setup={setup} quick />
        {children}
      </details>
    </>
  )
}
