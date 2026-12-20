import { useCallback, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import AccountPicker from '@features/accounts/ui/AccountPicker.jsx'
import { NEED_AWS_LINK_TEXT, deployBlockedText } from '@features/accounts/ui/serverAws.js'
import AdvicePanel from '@features/advice/ui/AdvicePanel.jsx'
import { adviceApi } from '@features/advice/ui/api.js'
import { fullstackCanDeploy, fullstackInitial, fullstackOptions } from '@features/stacks/ui/fullstackLogic.js'

import HelpButton from '@shared/ui/HelpButton.jsx'

import { deployApi } from './api.js'
import { dbAdviceCreatable, dbCreateOptions } from './databaseLogic.js'
import { HELP_TOPICS, repoInputHelpLines } from './helpTopics.js'

// 비용 패널 선택의 처음 상태 - 옵션 없음, 올바름, 금액 모르는 상태
const INITIAL_COST_STATE = { valid: true, hourly: null, options: {} }

// 분석이 찾은 DB 선택의 처음 상태 - 배포 중에 묻고, 삭제할 때는 스냅샷을 남긴다
const INITIAL_DB_CHOICE = { mode: 'ask', policy: 'snapshot' }

// 위: 연결 블록 고르기 (M6, 연결해 둔 것이 있을 때만). 아래: GitHub 주소 하나 - 직접 입력하거나, GitHub 연결을 골랐으면 그 계정의 레포 목록에서 고른다
// 브랜치는 고르고 싶을 때만 불러온다
// 두 단계: [분석](읽기만 함) -> 결과를 보고 [이 레포로 배포]. 입력이 바뀌면 이전 분석 결과는 지운다
export default function DeployForm() {
  const navigate = useNavigate()
  const [repoUrl, setRepoUrl] = useState('')
  const [branch, setBranch] = useState('')
  const [remote, setRemote] = useState(null)
  const [awsAccountId, setAwsAccountId] = useState('')
  const [githubInstallationId, setGithubInstallationId] = useState('')
  const [repositories, setRepositories] = useState([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [advice, setAdvice] = useState(null)
  const [analyzing, setAnalyzing] = useState(false)
  // 분석 요청 번호 - 입력이 바뀐 뒤 늦게 도착한 결과를 버리고, 같은 순간의 두 번째 클릭을 막는다
  // 비용 패널에서 고른 옵션 - valid 가 false 면 배포 버튼을 막고, options 는 배포 요청에 실을 값 (고른 것만)
  const [costState, setCostState] = useState(INITIAL_COST_STATE)
  const [dbChoice, setDbChoice] = useState(INITIAL_DB_CHOICE)
  // "화면 + API" 선택 - 분석 결과마다 새로 정한다 (다른 레포의 선택이 실리지 않게)
  const [appMode, setAppMode] = useState('')
  // 연결 없이 서버 AWS 계정으로 배포해도 되는 사용자인가 - 아니면 AWS 계정을 연결해야 배포할 수 있다
  const [serverAllowed, setServerAllowed] = useState(true)
  const blockedText = deployBlockedText(serverAllowed, awsAccountId)
  const analysisId = useRef(0)
  const inflight = useRef(false)

  // 입력이 바뀌면 이전 분석 결과를 지운다 (낡은 결과로 배포하지 않게). 진행 중인 분석 결과도 버린다
  const invalidate = () => {
    analysisId.current += 1
    inflight.current = false
    setAdvice(null)
    setAnalyzing(false)
    setCostState(INITIAL_COST_STATE)
    setDbChoice(INITIAL_DB_CHOICE)
    setAppMode('')
    setError('')
  }

  // 비용 패널이 현재 선택을 알려 온다
  const handleCostChange = useCallback((selection, valid, extra) => {
    setCostState({ valid, hourly: extra?.hourly ?? null, options: extra?.options ?? {} })
  }, [])

  const loadBranches = async () => {
    setError('')
    setBusy(true)
    try {
      const data = await deployApi.getRemote(repoUrl.trim(), githubInstallationId)
      setRemote(data)
      setBranch(data.default_branch || '')
      invalidate()
    } catch (e) {
      setRemote(null)
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  // 분석 - 레포를 읽기만 한다 (AWS 에 아무것도 만들지 않는다)
  const submit = async (event) => {
    event.preventDefault()
    if (busy || analyzing || inflight.current) return
    inflight.current = true
    const id = ++analysisId.current
    setError('')
    setAdvice(null)
    setCostState(INITIAL_COST_STATE)
    setDbChoice(INITIAL_DB_CHOICE)
    setAppMode('')
    setAnalyzing(true)
    try {
      const data = await adviceApi.analyze({
        repo_url: repoUrl.trim(), branch, aws_account_id: awsAccountId, github_installation_id: githubInstallationId,
      })
      if (id === analysisId.current) { setAdvice(data); setAppMode(fullstackInitial(data.fullstack)) }
    } catch (e) {
      if (id === analysisId.current) setError(e.message)
    } finally {
      if (id === analysisId.current) { inflight.current = false; setAnalyzing(false) }
    }
  }

  // 분석 결과를 본 뒤 배포 - 입력이 바뀌면 결과가 지워지므로 분석한 그대로의 입력으로 만든다
  const deploy = async () => {
    if (busy || analyzing || blockedText || !costState.valid || !fullstackCanDeploy(advice?.fullstack, appMode)) return
    setError('')
    setBusy(true)
    try {
      const created = await deployApi.create(repoUrl.trim(), branch, awsAccountId, githubInstallationId, {
        ...costState.options, ...dbCreateOptions(dbAdviceCreatable(advice), dbChoice.mode, dbChoice.policy),
        ...fullstackOptions(advice?.fullstack, appMode),
      })
      navigate(`/deploys/${created.d_id}`)
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }

  return (
    <>
    <form className="card" onSubmit={submit}>
      <div className="title-row">
        <h2>새 배포</h2>
        <HelpButton topics={HELP_TOPICS} topicKey="repoInput" lines={repoInputHelpLines(Boolean(githubInstallationId), repositories.length)} />
      </div>
      <AccountPicker
        awsAccountId={awsAccountId} onAwsAccountChange={(value) => { setAwsAccountId(value); invalidate() }}
        githubInstallationId={githubInstallationId} onGithubInstallationChange={(value) => { setGithubInstallationId(value); invalidate() }}
        onRepositoriesChange={setRepositories}
        onServerAwsChange={setServerAllowed}
      />
      {blockedText && (
        <div className="notice warn" role="status">
          {blockedText} <Link to="/accounts">{NEED_AWS_LINK_TEXT}</Link>
        </div>
      )}

      <div className="row">
        <input
          className="grow"
          list="deploy-repo-options"
          placeholder={repositories.length > 0 ? '레포를 고르거나 주소를 입력하세요' : 'https://github.com/소유자/레포'}
          value={repoUrl}
          onChange={(e) => { setRepoUrl(e.target.value); setRemote(null); setBranch(''); invalidate() }}
          required
        />
        <datalist id="deploy-repo-options">
          {repositories.map((repo) => (
            <option key={repo.full_name} value={repo.html_url}>{repo.private ? 'private' : 'public'}</option>
          ))}
        </datalist>
        {remote ? (
          <select value={branch} onChange={(e) => { setBranch(e.target.value); invalidate() }}>
            {remote.branches.map((name) => (
              <option key={name} value={name}>
                {name}{name === remote.default_branch ? ' (기본)' : ''}
              </option>
            ))}
          </select>
        ) : (
          <button type="button" onClick={loadBranches} disabled={busy || analyzing || !repoUrl.trim()}>브랜치 고르기</button>
        )}
        <button type="submit" className="primary" disabled={busy || analyzing || !repoUrl.trim()}>{analyzing ? '분석 중...' : '분석'}</button>
      </div>

      {error && !advice && <div className="notice err">{error}</div>}
    </form>
    <AdvicePanel advice={advice} busy={busy || analyzing} costState={costState} onCostChange={handleCostChange} dbChoice={dbChoice} onDbChange={setDbChoice} appMode={appMode} onAppModeChange={setAppMode} blockedText={blockedText} onDeploy={deploy} onReset={invalidate} />
    {advice && error && <div className="notice err advice-error">{error}</div>}
    </>
  )
}
