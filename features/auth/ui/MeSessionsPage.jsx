import { useEffect, useRef, useState } from 'react'

import { formatTime } from '@shared/ui/time.js'

import MeGuard from './MeGuard.jsx'
import { authApi } from './api.js'
import { readSessions, sessionDetail, sessionRevokeResult, sessionTitle } from './authLogic.js'

// 내 정보 > 로그인 기기 (/me/sessions) - 로그인한 기기 목록과 [끊기]. 어느 줄이 지금 기기인지는 서버가 알리지 않으므로 끊기 전에 확인 문구를 보인다
export default function MeSessionsPage() {
  return (
    <MeGuard path="/me/sessions">
      <Sessions />
    </MeGuard>
  )
}

// 기기 목록 - 늦게 온 응답은 버리고, 끊는 중에는 같은 줄을 다시 누를 수 없다
function Sessions() {
  const [items, setItems] = useState(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [confirmId, setConfirmId] = useState(null)
  const [busyId, setBusyId] = useState(null)
  const alive = useRef(true)
  const seq = useRef(0)
  const sending = useRef(false)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 목록을 받는다
  const load = async () => {
    const id = ++seq.current
    setError('')
    try {
      const data = await authApi.listSessions()
      if (alive.current && id === seq.current) setItems(readSessions(data))
    } catch (e) {
      if (alive.current && id === seq.current) setError(e?.status === 0 ? e.message : '기기 목록을 불러오지 못했습니다.')
    }
  }

  useEffect(() => { load() }, [])

  // 한 기기를 끊는다 - 404 는 목록을 새로 받는다
  const revoke = async (id) => {
    if (sending.current) return
    sending.current = true
    setBusyId(id)
    setNotice('')
    try {
      await authApi.deleteSession(id)
      if (!alive.current) return
      setConfirmId(null)
      setNotice('기기를 끊었습니다.')
      await load()
    } catch (e) {
      if (!alive.current) return
      const result = sessionRevokeResult(e)
      setConfirmId(null)
      setNotice(result.text)
      if (result.refresh) await load()
    } finally {
      sending.current = false
      if (alive.current) setBusyId(null)
    }
  }

  return (
    <>
      <h1 className="page-title">로그인 기기</h1>
      <p className="small muted">이 계정으로 로그인한 기기입니다. 끊으면 그 기기는 다시 로그인해야 합니다. 지금 쓰는 기기를 끊으면 로그아웃됩니다.</p>
      {notice && <p className="notice ok" role="status">{notice}</p>}
      {!items && !error && <p className="muted">불러오는 중…</p>}
      {!items && error && (
        <div className="gallery-error">
          <p className="notice err" role="alert">{error}</p>
          <button type="button" onClick={() => { load() }}>다시 시도</button>
        </div>
      )}
      {items && items.length === 0 && <p className="muted gallery-empty">로그인한 기기가 없습니다.</p>}
      {items && items.length > 0 && (
        <ul className="session-list">
          {items.map((item) => (
            <li key={item.id} className="card session-row">
              <div className="session-info">
                <div className="session-title">{sessionTitle(item)}</div>
                <div className="small muted">{sessionDetail(item, formatTime)}</div>
              </div>
              {confirmId === item.id ? (
                <div className="row session-confirm">
                  <button type="button" onClick={() => setConfirmId(null)} disabled={busyId === item.id}>그대로 두기</button>
                  <button type="button" className="danger" onClick={() => { revoke(item.id) }} disabled={busyId === item.id} aria-label={`${sessionTitle(item)} 끊기 확인`}>{busyId === item.id ? '끊는 중…' : '끊기'}</button>
                </div>
              ) : (
                <button type="button" onClick={() => setConfirmId(item.id)} disabled={busyId !== null} aria-label={`${sessionTitle(item)} 끊기`}>끊기</button>
              )}
            </li>
          ))}
        </ul>
      )}
    </>
  )
}
