import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'

import { useAuth } from './AuthProvider.jsx'
import MeGuard from './MeGuard.jsx'
import { authApi } from './api.js'
import { NICK_MAX, exportErrorText, exportFileName, logoutFailedFromState, nickErrorText, nickToSend, retryLogoutDisabled, safePictureUrl, validateNick } from './authLogic.js'
import { useLogout } from './useLogout.js'

const LOGOUT_FAILED_TEXT = '서버에서 로그아웃하지 못했습니다. 연결되면 다시 로그아웃해 주세요.'
const LOGOUT_RETRY_FAILED_TEXT = '다시 로그아웃하지 못했습니다. 연결을 확인한 뒤 다시 시도해 주세요.'

// 내 정보의 메뉴 - 누르면 그 화면으로 간다
const ME_MENU = [
  { to: '/gallery?scope=mine', label: '내 갤러리 글' },
  { to: '/me/gallery-stats', label: '갤러리 통계' },
  { exportRow: true },
  { to: '/notification-settings', label: '알림 설정' },
  { to: '/me/sessions', label: '로그인 기기' },
  { to: '/me/tokens', label: '개인 토큰 (MCP)' },
  { to: '/me/delete', label: '계정 삭제' },
]

// 내 정보 (S-15) - 프로필과 메뉴(갤러리 글·통계·데이터 내려받기·알림 설정·로그인 기기·개인 토큰·계정 삭제). 상단 바 로그아웃이 서버에서 못 끝났으면 실패 화면을 세션 없이도 보인다
export default function MePage() {
  const { config, status, user } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const { retryLogout, retrying, retryFailed, leave } = useLogout()
  // 상단 바 로그아웃이 넘긴 주소 상태 - 받은 즉시 이 화면의 상태로 옮기고 주소에서는 지운다 (새로고침하면 다시 뜨지 않게)
  const failedFromState = logoutFailedFromState(location.state)
  const [logoutFailed, setLogoutFailed] = useState(failedFromState)
  const ended = logoutFailed || failedFromState

  // 주소 상태를 화면 상태로 옮긴다 - 같은 차례에 바뀌어 그 사이 로그인 화면으로 튕기지 않는다
  useEffect(() => {
    if (!failedFromState) return
    setLogoutFailed(true)
    navigate(location.pathname, { replace: true, state: null })
  }, [failedFromState, location.pathname, navigate])

  return (
    <MeGuard path="/me" ended={ended}>
      {ended ? (
        <section className="card me-result">
          <h1 className="page-title">이 브라우저 로그아웃 완료</h1>
          <div className="notice warn" role="alert">{LOGOUT_FAILED_TEXT}</div>
          {retryFailed && <div className="notice err" role="alert">{LOGOUT_RETRY_FAILED_TEXT}</div>}
          <div className="row" style={{ marginTop: 16 }}>
            <button onClick={retryLogout} disabled={retryLogoutDisabled({ retrying, status })}>{retrying ? '로그아웃하는 중…' : '다시 로그아웃'}</button>
            <button className="primary" onClick={leave} disabled={retrying}>
              {config?.auth_required ? '로그인 화면으로' : '처음으로'}
            </button>
          </div>
        </section>
      ) : (
        <MeMenu user={user} />
      )}
    </MeGuard>
  )
}

// 프로필 + 메뉴 줄들 - 긴 이름·이메일은 줄을 바꿔 다 보인다
function MeMenu({ user }) {
  const picture = safePictureUrl(user?.picture_url)
  return (
    <>
      <h1 className="page-title">내 정보</h1>

      <section className="card me-profile">
        <div className="me-who">
          {picture && <img className="me-photo" src={picture} alt="" width="48" height="48" referrerPolicy="no-referrer" />}
          <div className="me-id">
            {user?.name && <div className="me-name">{user.name}</div>}
            {user?.email && <div className="me-email muted">{user.email}</div>}
          </div>
        </div>
      </section>

      <nav className="card me-menu" aria-label="내 정보 메뉴">
        <NickRow />
        {ME_MENU.map((item) => (item.exportRow ? <ExportRow key="export" /> : (
          <Link key={item.to} className="me-menu-item" to={item.to}>
            <span>{item.label}</span>
            <span className="me-menu-arrow" aria-hidden="true">›</span>
          </Link>
        )))}
      </nav>
    </>
  )
}

// 메뉴의 첫 줄 `갤러리 별명` - 줄에는 지금 별명(자동이면 (자동))이 보이고, 누르면 같은 카드 안에서 저장·초기화 입력이 펼쳐진다. 별명은 여기서만 고친다 (갤러리 화면에는 입력이 없다)
function NickRow() {
  const [open, setOpen] = useState(false)
  const [nick, setNick] = useState(null)
  const [isCustom, setIsCustom] = useState(false)
  const [value, setValue] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [loadFailed, setLoadFailed] = useState(false)
  const alive = useRef(true)
  const sending = useRef(false)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 서버가 준 별명을 화면에 반영한다 - 자동 별명이면 입력칸은 비워 둔다
  const apply = (data) => {
    setNick(data.nick)
    setIsCustom(data.is_custom === true)
    setValue(data.is_custom === true ? data.nick : '')
  }

  // 내 별명을 받는다
  const load = async () => {
    setLoadFailed(false)
    try {
      const data = await authApi.getNick()
      if (alive.current) apply(data)
    } catch (e) {
      if (alive.current) setLoadFailed(true)
    }
  }

  useEffect(() => { load() }, [])

  // 저장·초기화 - 한 번에 하나만. reset 이면 null 을 보내 자동 별명으로 되돌린다
  const send = async (reset) => {
    if (sending.current) return
    const problem = reset ? null : validateNick(value)
    if (problem) {
      setNotice('')
      setError(problem)
      return
    }
    sending.current = true
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const data = await authApi.putNick(reset ? null : nickToSend(value))
      if (!alive.current) return
      apply(data)
      setNotice(data.is_custom ? '별명을 저장했습니다.' : '자동 별명으로 되돌렸습니다.')
    } catch (e) {
      if (alive.current) setError(nickErrorText(e))
    } finally {
      sending.current = false
      if (alive.current) setBusy(false)
    }
  }

  const current = nick === null ? '' : `${nick}${isCustom ? '' : ' (자동)'}`
  return (
    <>
      <button type="button" className="me-menu-item me-nick-row" onClick={() => setOpen((v) => !v)} aria-expanded={open} aria-controls="me-nick-panel">
        <span>갤러리 별명</span>
        <span className="me-nick-current muted small">{current}</span>
        <span className="me-menu-arrow" aria-hidden="true">{open ? '⌄' : '›'}</span>
      </button>
      {open && (
        <div className="me-nick" id="me-nick-panel">
          {loadFailed && (
            <>
              <p className="notice err" role="alert">별명을 불러오지 못했습니다.</p>
              <div className="row"><button type="button" onClick={load}>다시 시도</button></div>
            </>
          )}
          {!loadFailed && nick === null && <p className="muted small">불러오는 중…</p>}
          {!loadFailed && nick !== null && (
            <form onSubmit={(e) => { e.preventDefault(); send(false) }}>
              <label htmlFor="me-nick-input" className="small muted">갤러리에 게시자로 보이는 이름 (2~20자, 비우면 자동 별명)</label>
              <div className="row">
                <input id="me-nick-input" type="text" value={value} maxLength={NICK_MAX} disabled={busy} autoComplete="off" onChange={(e) => setValue(e.target.value)} />
                <button type="submit" className="primary" disabled={busy}>{busy ? '저장하는 중…' : '저장'}</button>
                <button type="button" onClick={() => send(true)} disabled={busy || !isCustom}>초기화</button>
              </div>
            </form>
          )}
          {notice && <p className="notice ok" role="status">{notice}</p>}
          {error && <p className="notice err" role="alert">{error}</p>}
        </div>
      )}
    </>
  )
}

// 메뉴 줄 `내 데이터 내려받기` - 누르면 JSON 파일을 받아 저장한다 (토큰이 필요해 링크가 아니라 요청 뒤 Blob 으로). 분당 1회 제한의 429 는 서버 문구 그대로 줄 아래에 보인다
function ExportRow() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const alive = useRef(true)
  const sending = useRef(false)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 파일을 받아 이 브라우저의 다운로드로 저장한다 - 한 번에 하나만
  const download = async () => {
    if (sending.current) return
    sending.current = true
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const blob = await authApi.exportMe()
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = exportFileName()
      document.body.appendChild(link)
      link.click()
      link.remove()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
      if (alive.current) setNotice('내 데이터를 내려받았습니다.')
    } catch (e) {
      if (alive.current) setError(exportErrorText(e))
    } finally {
      sending.current = false
      if (alive.current) setBusy(false)
    }
  }

  return (
    <>
      <button type="button" className="me-menu-item me-nick-row" onClick={() => { download() }} disabled={busy}>
        <span>내 데이터 내려받기</span>
        <span className="me-nick-current muted small">{busy ? '받는 중…' : 'JSON 파일'}</span>
      </button>
      {(notice || error) && (
        <div className="me-nick">
          {notice && <p className="notice ok" role="status">{notice}</p>}
          {error && <p className="notice err" role="alert">{error}</p>}
        </div>
      )}
    </>
  )
}
