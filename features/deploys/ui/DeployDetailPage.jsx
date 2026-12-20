import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'

import ExplainCard from '@features/explains/ui/ExplainCard.jsx'
import EnvVarsCard from '@features/envvars/ui/EnvVarsCard.jsx'
import PublishCard from '@features/gallery/ui/PublishCard.jsx'
import IncidentCard from '@features/incidents/ui/IncidentCard.jsx'
import HelpButton from '@shared/ui/HelpButton.jsx'
import { isValidId } from '@shared/ui/isValidId.js'
import NotFoundNotice from '@shared/ui/NotFoundNotice.jsx'
import { describeDeployPlan } from '@features/pricing/ui/costLogic.js'
import { pricingApi } from '@features/pricing/ui/api.js'

import { deployApi } from './api.js'
import { DEPLOY_NOT_FOUND_TEXT, HEALTH_STATE_LABEL, isProgress, repoName, showsEnvCard, showsPublishCard } from './constants.js'
import DatabaseCard from './DatabaseCard.jsx'
import DatabaseQuestionCard from './DatabaseQuestionCard.jsx'
import { dbHasResources, dbDeleteQuery, dbDeleteResult, dbNeedsQuestion, dbShowsStep } from './databaseLogic.js'
import DeleteDialog from './DeleteDialog.jsx'
import { HELP_TOPICS, STOPPED_COST_LINE } from './helpTopics.js'
import StatusBadge from './StatusBadge.jsx'
import StopDialog from './StopDialog.jsx'
import StepProgress from './StepProgress.jsx'
import LogTerminal from './LogTerminal.jsx'
import IssueHistory from './IssueHistory.jsx'

// 떠 있는 배포를 다시 보는 간격(ms)
const RUNNING_POLL_MS = 15000

// 진행 중에 읽기가 실패했을 때 다시 시도하는 간격(ms)
const RETRY_POLL_MS = 3000

// 남은 시간 표시를 새로 그리는 간격(ms)
const PLAN_TICK_MS = 60000

// 사양·증설·사용 계획 한 줄 - 값이 모두 없으면 그리지 않고, 남은 시간은 1분마다 새로 센다
function DeployPlanLine({ deploy }) {
  const [options, setOptions] = useState(null)
  const [now, setNow] = useState(() => new Date())
  const needsOptions = Boolean(deploy.cpu || deploy.scale_metric)
  const counting = Boolean(deploy.planned_hours && deploy.running_since)

  // 사양 이름과 증설 기준 이름은 서버가 준 목록에서 - 못 받으면 값 그대로 보인다
  useEffect(() => {
    if (!needsOptions) return
    let alive = true
    pricingApi.getOptions().then((data) => alive && setOptions(data)).catch(() => {})
    return () => { alive = false }
  }, [needsOptions])

  // 1분마다 현재 시각을 바꾼다 - 숨겨진 탭에서는 갱신하지 않고 다시 보일 때 바로 맞춘다
  useEffect(() => {
    if (!counting) return
    let alive = true
    let timer = null
    const tick = () => {
      if (!alive) return
      if (!document.hidden) setNow(new Date())
      timer = setTimeout(tick, PLAN_TICK_MS)
    }
    const onVisible = () => { if (alive && !document.hidden) setNow(new Date()) }
    setNow(new Date())
    timer = setTimeout(tick, PLAN_TICK_MS)
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      alive = false
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [counting, deploy.running_since, deploy.planned_hours])

  const plan = describeDeployPlan(deploy, options, now)
  if (!plan) return null
  return (
    <p className="plan-line">
      <span>{plan.spec}</span>
      {plan.scaling && <span>{plan.scaling}</span>}
      {plan.plan && <span className={plan.over ? 'plan-over' : undefined}>{plan.plan}</span>}
    </p>
  )
}

// 배포 상세 화면 - 주소의 d_id 가 바뀌면 화면을 새로 만들고, 올바른 번호가 아니면 요청 없이 없는 배포 안내를 보인다
export default function DeployDetailPage() {
  const { d_id } = useParams()
  if (!isValidId(d_id)) return <NotFoundNotice text={DEPLOY_NOT_FOUND_TEXT} />
  return <DeployDetail key={d_id} d_id={d_id} />
}

// 단계별 진행률, 터미널형 로그, 완료 시 클릭 가능한 링크 (M4) + 실패 해설과 선택지 (M5)
function DeployDetail({ d_id }) {
  const navigate = useNavigate()
  const dialog = useRef(null)
  const stopDialog = useRef(null)

  const [deploy, setDeploy] = useState(null)
  const [logs, setLogs] = useState([])
  const [issues, setIssues] = useState([])
  const [health, setHealth] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [round, setRound] = useState(0)
  const [notFound, setNotFound] = useState(false)
  // DB 선택 뒤 서버가 준 안내 글, 삭제가 끝난 뒤 결과 - { message, database }
  const [dbNotice, setDbNotice] = useState('')
  const [removed, setRemoved] = useState(null)

  // 상태와 로그를 함께 폴링 - 로그는 마지막 d_l_id 이후 것만 받는다
  useEffect(() => {
    let alive = true
    let timer = null
    let after = 0
    let running = false
    let progressing = false
    setLogs([])
    setNotFound(false)

    const load = async () => {
      try {
        const [nextDeploy, nextLogs] = await Promise.all([deployApi.getOne(d_id), deployApi.getLogs(d_id, after)])
        if (!alive) return

        setDeploy(nextDeploy)
        setError('')
        if (nextLogs.length > 0) {
          after = nextLogs[nextLogs.length - 1].d_l_id
          setLogs((prev) => [...prev, ...nextLogs])
        }

        // 진행 중이거나 로그가 더 올 때는 자주, 떠 있는 동안은 새로 생기는 문제를 알아채도록 천천히 계속 본다
        running = nextDeploy.status === 'running'
        progressing = isProgress(nextDeploy.status)
        if (isProgress(nextDeploy.status) || nextLogs.length > 0) timer = setTimeout(load, 1500)
        else if (running) timer = setTimeout(load, RUNNING_POLL_MS)
      } catch (e) {
        if (!alive) return
        // 배포가 지워졌다 - 다시 부르지 않고 없는 배포 안내로 바꾼다
        if (e.status === 404) {
          setNotFound(true)
          return
        }
        setError(e.message)
        // 잠깐 끊겨도 멈추지 않는다 - 진행 중이던 배포가 낡은 화면에 굳지 않게 다시 시도한다
        if (progressing) timer = setTimeout(load, RETRY_POLL_MS)
        else if (running) timer = setTimeout(load, RUNNING_POLL_MS)
      }
    }

    load()
    return () => { alive = false; clearTimeout(timer) }
  }, [d_id, round])

  // 떠 있는 서비스만 헬스체크
  useEffect(() => {
    if (deploy?.status !== 'running') { setHealth(null); return }
    let alive = true
    deployApi.getHealth(d_id).then((data) => alive && setHealth(data)).catch(() => {})
    return () => { alive = false }
  }, [d_id, deploy?.status])

  // 문제 이력 - 다시 배포할 때, 실패가 막 쌓였을 때 새로 받는다
  useEffect(() => {
    let alive = true
    deployApi.getIssues(d_id).then((data) => alive && setIssues(data)).catch(() => {})
    return () => { alive = false }
  }, [d_id, round, deploy?.status])

  const redeploy = async () => {
    setBusy(true)
    setError('')
    try {
      await deployApi.redeploy(d_id)
      setRound((n) => n + 1)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  // 멈춤 - 요금이 나가는 서비스만 내린다. 이미지는 남아서 [다시 켜기]가 빌드 없이 끝난다
  const stop = async () => {
    stopDialog.current?.close()
    setBusy(true)
    setError('')
    try {
      await deployApi.stop(d_id)
      setRound((n) => n + 1)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  const start = async () => {
    setBusy(true)
    setError('')
    try {
      await deployApi.start(d_id)
      setRound((n) => n + 1)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  // DB 선택 응답 - 서버가 준 배포로 바로 바꾸고 안내를 보인 뒤 다시 읽기 시작
  const answeredDatabase = (nextDeploy, message) => {
    if (nextDeploy) setDeploy(nextDeploy)
    setDbNotice(message || '')
    setRound((n) => n + 1)
  }

  // policy 는 지울 DB 가 있을 때만 값이 있다 (없으면 null)
  const remove = async (policy) => {
    dialog.current?.close()
    setBusy(true)
    setError('')
    try {
      const result = await deployApi.remove(d_id, dbDeleteQuery(policy !== null && policy !== undefined, policy))
      // DB 를 처리했으면 결과 문장을 보여 주고, 아니면 바로 목록으로
      if (result?.database) setRemoved({ message: result.message, database: dbDeleteResult(result.database), pending: result.database.state === 'deleting' })
      else navigate('/')
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }

  if (removed) {
    return (
      <section className="card">
        <h2 style={{ marginTop: 0 }}>{removed.pending ? '삭제를 시작했습니다' : '삭제했습니다'}</h2>
        {removed.message && <p>{removed.message}</p>}
        {removed.database && <div className="notice warn" role="status">{removed.database}</div>}
        <div className="row" style={{ marginTop: 16 }}>
          <button className="primary" onClick={() => navigate('/')}>목록으로</button>
        </div>
      </section>
    )
  }

  if (notFound) return <NotFoundNotice text={DEPLOY_NOT_FOUND_TEXT} />

  if (!deploy) {
    return error ? <div className="notice err">{error}</div> : <p className="muted">불러오는 중...</p>
  }

  const hasResources = dbHasResources(deploy)

  return (
    <>
      <div className="row spread detail-top">
        <p className="small back-link"><Link to="/">← 목록</Link></p>
        {deploy.status !== 'deleting' && deploy.status !== 'deleted' && (
          <Link className="link-button" to={`/deploys/${d_id}/settings`}>설정</Link>
        )}
      </div>

      {deploy.status === 'needs_input' && (
        <div className="notice info" style={{ marginTop: 0, marginBottom: 16 }}>
          {dbNeedsQuestion(deploy)
            ? 'DB를 만들지 먼저 골라 주세요. 고른 뒤 이어서 배포합니다.'
            : '환경변수 입력이 필요합니다. 아래에서 값을 입력하거나 건너뛴 뒤 [이어서 배포]를 누르세요.'}
        </div>
      )}
      {dbNotice && <div className="notice ok" style={{ marginTop: 0, marginBottom: 16 }} role="status">{dbNotice}</div>}

      <section className="card">
        <div className="row spread" style={{ marginBottom: 16 }}>
          <div>
            <h2 style={{ margin: 0 }}>{repoName(deploy.repo_url)}</h2>
            <div className="deploy-meta">
              #{deploy.d_id}
              {deploy.branch && ` · ${deploy.branch}`}
              {deploy.commit_sha && ` · ${deploy.commit_sha}`}
              {deploy.language && ` · ${deploy.language}`}
              {deploy.app_dir && deploy.app_dir !== '.' && ` · ${deploy.app_dir}/`}
            </div>
          </div>
          <div className="row">
            {deploy.support_level === 'experimental' && <span className="badge exp">실험 지원</span>}
            {deploy.fix_count > 0 && <span className="badge exp">자가수정 {deploy.fix_count}회</span>}
            <StatusBadge status={deploy.status} />
          </div>
        </div>

        <DeployPlanLine deploy={deploy} />

        <StepProgress status={deploy.status} errorStep={deploy.error_step} showDb={dbShowsStep(deploy)} />
      </section>

      {dbNeedsQuestion(deploy) && <DatabaseQuestionCard deploy={deploy} onAnswered={answeredDatabase} />}

      {showsEnvCard(deploy.status) && !dbNeedsQuestion(deploy) && (
        <EnvVarsCard deploy={deploy} onContinued={() => setRound((n) => n + 1)} onRedeploy={redeploy} />
      )}

      <DatabaseCard deploy={deploy} onChanged={() => setRound((n) => n + 1)} />

      {deploy.open_incident_id && (
        <IncidentCard d_id={deploy.d_id} i_id={deploy.open_incident_id} refreshKey={`${deploy.open_incident_id}:${deploy.open_incident_status}`} />
      )}

      {deploy.status === 'running' && deploy.endpoint && (
        <section className="card">
          <div className="row spread">
            <a className="endpoint" href={deploy.endpoint} target="_blank" rel="noreferrer">{deploy.endpoint}</a>
            {health && <span className={`badge ${health.health === 'healthy' ? 'ok' : 'err'}`}>{HEALTH_STATE_LABEL[health.health] || health.health}</span>}
          </div>
          <p className="muted small" style={{ margin: '8px 0 0' }}>
            떠 있는 동안 로드밸런서와 컨테이너 요금이 계속 나옵니다. 잠시 안 쓸 거면 아래에서 [멈춤], 완전히 지울 거면 [삭제]를 누르세요.
          </p>
        </section>
      )}

      {deploy.status === 'stopped' && (
        <section className="card">
          <div className="row spread">
            <div>
              <div className="row">
                <strong>멈춘 상태입니다.</strong>
                <HelpButton topics={HELP_TOPICS} topicKey="stopped" />
              </div>
              <p className="muted small">{STOPPED_COST_LINE}</p>
            </div>
            <button className="primary" onClick={start} disabled={busy}>다시 켜기</button>
          </div>
        </section>
      )}

      {deploy.status === 'failed' && (
        <ExplainCard
          explain={deploy.explain}
          errorStep={deploy.error_step}
          errorMsg={deploy.error_msg}
          hasResources={hasResources}
          busy={busy}
          onRedeploy={redeploy}
          onCleanup={() => dialog.current?.showModal()}
        />
      )}

      {showsPublishCard(deploy.status) && <PublishCard key={deploy.d_id} deploy={deploy} />}

      {error && <div className="notice err" style={{ marginBottom: 16 }}>{error}</div>}

      <LogTerminal logs={logs} />

      {deploy.dockerfile && (
        <section className="card" style={{ marginTop: 16 }}>
          <details>
            <summary>
              Dockerfile <span className="muted small">({deploy.dockerfile_source} · 포트 {deploy.port})</span>
            </summary>
            <pre className="dockerfile">{deploy.dockerfile}</pre>
          </details>
        </section>
      )}

      <IssueHistory issues={issues} />

      {!isProgress(deploy.status) && deploy.status !== 'failed' && (
        <div className="row" style={{ marginTop: 16 }}>
          {deploy.status !== 'stopped' && deploy.status !== 'needs_input' && <button onClick={redeploy} disabled={busy}>다시 배포</button>}
          {deploy.status === 'running' && <button onClick={() => stopDialog.current?.showModal()} disabled={busy}>멈춤</button>}
          <button className="danger" onClick={() => dialog.current?.showModal()} disabled={busy}>삭제</button>
        </div>
      )}

      <StopDialog dialogRef={stopDialog} onStop={stop} />

      <DeleteDialog dialogRef={dialog} deploy={deploy} name={repoName(deploy.repo_url)} busy={busy} onDelete={remove} />
    </>
  )
}
