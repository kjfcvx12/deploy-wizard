import { useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'

import HelpButton from '@shared/ui/HelpButton.jsx'

import { useAuth } from './AuthProvider.jsx'
import { loginErrorText, safeNext } from './authLogic.js'
import { loadGoogleIdentity, renderGoogleButton, watchGoogleButtonWidth } from './googleIdentity.js'
import { HELP_TOPICS, loginHelpLines } from './helpTopics.js'
import { createCredentialHandler, loginViewState } from './loginView.js'

// 로그인 화면 (S-01) - 상단 바 없이 카드 하나. Google 버튼으로만 로그인한다
export default function LoginPage() {
  const { config, configError, status, retryConfig, signInWithCredential } = useAuth()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  // URLSearchParams 가 이미 한 번 풀어 준 값 그대로 쓴다 (다시 풀지 않는다)
  const next = searchParams.get('next')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [gisError, setGisError] = useState('')
  // 스크립트를 못 불러왔을 때 [다시 시도] 가 올린다 - 효과를 다시 돌려 새로 불러온다
  const [gisAttempt, setGisAttempt] = useState(0)
  const buttonBox = useRef(null)
  const latest = useRef({})
  const handler = useRef(null)

  latest.current = { signIn: signInWithCredential, navigate, next }
  // 처리기는 한 번만 만든다 - Google 콜백이 몇 번 와도 로그인은 하나씩만
  if (!handler.current) {
    handler.current = createCredentialHandler({
      signIn: (credential) => latest.current.signIn(credential),
      onStart: () => { setBusy(true); setError('') },
      onSuccess: () => latest.current.navigate(safeNext(latest.current.next), { replace: true }),
      onError: (e) => { setError(loginErrorText(e)); setBusy(false) },
    })
  }

  const view = loginViewState({ config, configError, status })
  const clientId = config?.google_client_id_web ?? null
  // 소개 글은 "?" 뒤로 - 로그인 단추가 있을 때는 소개, 로그인 없이도 되는 서버면 안내 한 줄이 더해진다
  const helpLines = loginHelpLines(view.kind === 'ready', Boolean(view.offNote))

  // 이미 로그인한 사람은 가려던 곳으로 바로 보낸다
  useEffect(() => {
    if (view.kind === 'redirect') navigate(safeNext(next), { replace: true })
  }, [view.kind, next, navigate])

  // 버튼을 그릴 수 있을 때 Google 스크립트를 불러와 버튼을 그린다
  useEffect(() => {
    if (view.kind !== 'ready' || !clientId) return undefined
    let cancelled = false
    let stopWatching = null
    setGisError('')
    loadGoogleIdentity()
      .then((gisId) => {
        if (cancelled || !buttonBox.current) return
        const draw = () => renderGoogleButton(gisId, buttonBox.current, { client_id: clientId, onCredential: (credential) => handler.current(credential) })
        draw()
        // 창 크기를 바꾸면 버튼도 새 너비로 다시 그린다 (처음 너비 그대로면 좁은 화면에서 넘친다)
        stopWatching = watchGoogleButtonWidth(buttonBox.current, () => { if (!cancelled && buttonBox.current) draw() })
      })
      .catch((e) => { if (!cancelled) setGisError(e.message) })
    return () => { cancelled = true; stopWatching?.() }
  }, [view.kind, clientId, gisAttempt])

  return (
    <main className="login-page">
      <div className="card login-card">
        <div className="title-row login-title-row">
          <h1 className="login-title"><img className="brand-mark" src="/favicon.png" alt="" width="22" height="22" /> AWS 자동 배포 마법사</h1>
          {helpLines.length > 0 && <HelpButton topics={HELP_TOPICS} topicKey="login" lines={helpLines} />}
        </div>

        {view.kind === 'loading' && <p className="muted">불러오는 중…</p>}
        {view.kind === 'redirect' && <p className="muted">이동하는 중…</p>}

        {view.kind === 'error' && (
          <>
            <div className="notice err" role="alert">서버에 연결할 수 없습니다</div>
            <div className="row login-actions">
              <button onClick={retryConfig}>다시 시도</button>
            </div>
          </>
        )}

        {(view.kind === 'ready' || view.kind === 'unavailable') && (
          <>
            {view.kind === 'ready' && (
              <>
                <div className="login-gis" ref={buttonBox} hidden={busy} />
                {busy && <button className="login-wait" disabled>로그인하는 중…</button>}
                {error && <div className="notice err" role="alert">{error}</div>}
                {gisError && (
                  <>
                    <div className="notice err" role="alert">{gisError}</div>
                    <div className="row login-actions">
                      <button onClick={() => setGisAttempt((n) => n + 1)}>다시 시도</button>
                    </div>
                  </>
                )}
              </>
            )}

            {view.kind === 'unavailable' && (
              <div className="notice warn">이 서버는 아직 로그인이 설정되지 않았습니다 (GOOGLE_CLIENT_ID_WEB·AUTH_JWT_KEY).</div>
            )}

            {view.offNote && (
              <div className="row login-actions">
                <button onClick={() => navigate('/')}>로그인하지 않고 계속</button>
              </div>
            )}
          </>
        )}

        <p className="muted small login-legal"><a href="/privacy.html">개인정보처리방침</a> · <a href="/terms.html">서비스 약관</a></p>
      </div>
    </main>
  )
}
