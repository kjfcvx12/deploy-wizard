import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'

import { authNavLinkView } from '@features/auth/ui/authLogic.js'
import { useAuth } from '@features/auth/ui/AuthProvider.jsx'
import HelpButton from '@shared/ui/HelpButton.jsx'

import { galleryMine, galleryPrefill, galleryPublish, galleryScreenshotUpload, galleryUnpublish } from './api.js'
import { DESCRIPTION_MAX, SCREENSHOT_POLL_MS, SCREENSHOT_TYPES, TITLE_MAX } from './constants.js'
import { HELP_TOPICS } from './helpTopics.js'
import { errorText, feedbackCountText, listingPath, prefillToForm, publishCardState, publishFormChanged, screenshotErrorText, shouldApplyPrefill, shouldPollScreenshot, stateBadgeClass, stateLabel, trimmedLength, validatePublish, validateScreenshotFile } from './logic.js'
import ScreenshotView from './ScreenshotView.jsx'
import UnpublishDialog from './UnpublishDialog.jsx'

// 배포 상세의 갤러리 공개 카드 - 공개 켜기·수정·끄기. 로그인하지 않았으면 서버를 부르지 않는다
// 내 공개 상태는 열릴 때와 로그인 상태가 바뀔 때 한 번만 받는다(폴링 없음). 부모가 배포 번호를 key 로 걸어 번호가 바뀌면 새로 만든다
export default function PublishCard({ deploy, onChanged }) {
  const d_id = deploy.d_id
  const location = useLocation()
  const { config, status } = useAuth()
  const signedIn = status === 'signed_in'
  const [mine, setMine] = useState(null)
  const [loadError, setLoadError] = useState('')
  const [editing, setEditing] = useState(false)
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  // 게시 직후 자동 캡처를 기다리며 다시 받은 횟수 - null 이면 기다리지 않는다
  const [pollTries, setPollTries] = useState(null)
  const dialog = useRef(null)
  const alive = useRef(true)
  const sending = useRef(false)
  // 가장 최근에 시작한 읽기 번호 - 늦게 도착한 옛 응답이 새 상태를 덮어쓰지 않게
  const loadSeq = useRef(0)
  // 폼에 지금 적힌 글과 초안을 이미 받았는지 - 늦게 온 초안이 적던 글을 덮지 않게
  const typed = useRef({ title: '', description: '' })
  typed.current = { title, description }
  const prefilled = useRef(false)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 내 공개 상태를 받는다 - 늦게 끝난 옛 읽기와 사라진 카드의 응답은 버린다
  const load = useCallback(async () => {
    loadSeq.current += 1
    const seq = loadSeq.current
    try {
      const data = await galleryMine(d_id)
      if (!alive.current || seq !== loadSeq.current) return
      setMine(data)
      setLoadError('')
    } catch (e) {
      if (!alive.current || seq !== loadSeq.current) return
      setLoadError(errorText(e))
    }
  }, [d_id])

  // 로그인했을 때만 받고, 로그인 상태가 바뀌거나 카드가 사라지면 진행 중인 읽기를 버린다
  useEffect(() => {
    setMine(null)
    setLoadError('')
    setEditing(false)
    if (!signedIn) return undefined
    load()
    return () => { loadSeq.current += 1 }
  }, [signedIn, load])

  // 배포 상태가 바뀌면(멈춤·다시 켜기 등) 카드의 상태 배지가 달라지므로 한 번 다시 받는다 - 처음 그릴 때는 위 효과가 이미 받는다
  const lastStatus = useRef(deploy.status)
  useEffect(() => {
    if (lastStatus.current === deploy.status) return
    lastStatus.current = deploy.status
    if (signedIn) load()
  }, [deploy.status, signedIn, load])

  const view = publishCardState({ deployStatus: deploy.status, mine, signedIn })

  // 공개 폼이 처음 열릴 때 README 초안으로 채운다 - 받지 못하면 빈 채로 두고 오류도 띄우지 않는다
  useEffect(() => {
    if (!view.canPublish || prefilled.current) return
    prefilled.current = true
    galleryPrefill(d_id).then((draft) => {
      if (!alive.current || !shouldApplyPrefill(typed.current)) return
      const values = prefillToForm(draft)
      setTitle(values.title)
      setDescription(values.description)
    }).catch(() => {})
  }, [view.canPublish, d_id])

  // 게시 뒤 자동 캡처가 끝났는지 몇 번 다시 받아 본다 (약 30초) - 화면이 오거나 횟수를 넘기면 멈춘다
  useEffect(() => {
    if (pollTries === null || !shouldPollScreenshot(mine, pollTries)) return undefined
    const timer = setTimeout(() => {
      setPollTries((n) => (n === null ? n : n + 1))
      load()
    }, SCREENSHOT_POLL_MS)
    return () => clearTimeout(timer)
  }, [pollTries, mine, load])
  const length = { title: trimmedLength(title), description: trimmedLength(description) }

  // 수정 시작 - 공개 중인 값을 폼에 채운다
  const startEdit = () => {
    setTitle(mine?.title ?? '')
    setDescription(mine?.description ?? '')
    setError('')
    setNotice('')
    setEditing(true)
  }

  // 서버를 부르는 일을 한 번에 하나만 - 끝나면 상태를 다시 받는다 (409·404 는 숨김·삭제로 상태가 달라졌을 수 있어 다시 받는다)
  const run = async (action, done, toText = errorText) => {
    if (sending.current) return null
    sending.current = true
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await action()
      if (alive.current) done()
      await load()
      if (alive.current) onChanged?.()
      return true
    } catch (e) {
      if (alive.current) setError(toText(e))
      if (e?.status === 409 || e?.status === 404) await load()
      return false
    } finally {
      sending.current = false
      if (alive.current) setBusy(false)
    }
  }

  // 켜기·수정 저장 - 검사에 걸리면 요청 없이 안내한다
  const save = async (e) => {
    e.preventDefault()
    if (sending.current) return
    const problem = validatePublish({ title, description })
    if (problem) {
      setNotice('')
      setError(problem)
      return
    }
    const wasPublic = mine?.is_public === true
    await run(
      () => galleryPublish(d_id, { title: title.trim(), description: description.trim() }),
      () => {
        setEditing(false)
        setTitle('')
        setDescription('')
        setNotice(wasPublic ? '수정했습니다.' : '갤러리에 공개했습니다.')
        if (!wasPublic) setPollTries(0)
      },
    )
  }

  // [화면 직접 올리기] - 종류·크기를 먼저 보고, 서버 오류는 종류별 한국어 문구로
  const upload = async (e) => {
    const input = e.target
    const file = input.files?.[0]
    input.value = ''
    if (!file || sending.current) return
    const problem = validateScreenshotFile(file)
    if (problem) {
      setNotice('')
      setError(problem)
      return
    }
    await run(
      () => galleryScreenshotUpload(mine.g_l_id, file),
      () => { setPollTries(null); setNotice('화면을 올렸습니다.') },
      screenshotErrorText,
    )
  }

  // 끄기 확인 창의 [공개 끄기]
  const unpublish = async () => {
    const ran = await run(
      () => galleryUnpublish(d_id),
      () => {
        setEditing(false)
        prefilled.current = false
        setNotice('공개를 껐습니다.')
      },
    )
    // 요청이 실제로 돌았을 때만 닫는다 (이미 가고 있는 요청이 있어 건너뛰었다면 창을 둔다)
    if (ran !== null) dialog.current?.close()
  }

  const loginLink = authNavLinkView({ config, status, path: location.pathname + location.search })
  const head = (
    <div className="row publish-head">
      <h3 style={{ margin: 0 }}>갤러리 공개</h3>
      <HelpButton topics={HELP_TOPICS} topicKey="publish" />
    </div>
  )

  if (status === 'unknown' || (view.mode === 'loading' && !loadError)) {
    return <section className="card publish-card" aria-label="갤러리 공개">{head}<p className="muted small">불러오는 중…</p></section>
  }

  if (view.mode === 'login') {
    return (
      <section className="card publish-card" aria-label="갤러리 공개">
        {head}
        <p className="muted small">{view.reason}{loginLink && <> <Link to={loginLink.to}>{loginLink.label}</Link></>}</p>
      </section>
    )
  }

  // 내 공개 상태를 받지 못했다 - 켜기 폼을 보이면 이미 공개 중인 배포를 잘못 다룰 수 있어 다시 받기만 둔다
  if (view.mode === 'loading') {
    return (
      <section className="card publish-card" aria-label="갤러리 공개">
        {head}
        <p className="notice err" role="alert">{loadError}</p>
        <div className="row"><button type="button" onClick={load}>다시 시도</button></div>
      </section>
    )
  }

  const form = (view.canPublish || (view.canEdit && editing)) && (
    <form className="publish-form" onSubmit={save}>
      <label htmlFor={`publish-title-${d_id}`}>제목</label>
      <input id={`publish-title-${d_id}`} type="text" value={title} disabled={busy} onChange={(e) => setTitle(e.target.value)} aria-describedby={`publish-title-count-${d_id}`} autoComplete="off" />
      <p id={`publish-title-count-${d_id}`} className={`small fb-count${length.title > TITLE_MAX ? ' over' : ' muted'}`}>{`${length.title}/${TITLE_MAX}`}</p>
      <label htmlFor={`publish-desc-${d_id}`}>소개</label>
      <textarea id={`publish-desc-${d_id}`} className="fb-textarea" rows={3} value={description} disabled={busy} onChange={(e) => setDescription(e.target.value)} aria-describedby={`publish-desc-count-${d_id}`} />
      <p id={`publish-desc-count-${d_id}`} className={`small fb-count${length.description > DESCRIPTION_MAX ? ' over' : ' muted'}`}>{`${length.description}/${DESCRIPTION_MAX}`}</p>
      <div className="row" style={{ marginTop: 8 }}>
        {view.canPublish
          ? <button type="submit" className="primary" disabled={busy}>{busy ? '공개하는 중…' : '갤러리에 공개'}</button>
          : <button type="submit" className="primary" disabled={busy || !publishFormChanged(mine, { title, description })}>{busy ? '저장하는 중…' : '저장'}</button>}
        {view.canEdit && <button type="button" onClick={() => { setEditing(false); setError('') }} disabled={busy}>취소</button>}
      </div>
    </form>
  )

  return (
    <section className="card publish-card" aria-label="갤러리 공개">
      {head}

      {view.mode === 'cannot' && <p className="muted small">{view.reason}</p>}
      {view.mode === 'hidden' && <p className="notice warn" role="status">{view.reason}</p>}

      {(view.mode === 'published' || view.mode === 'hidden') && mine && (
        <div className="publish-state">
          <div className="row gallery-meta">
            <span className={`badge ${stateBadgeClass(mine.state)}`}>{stateLabel(mine.state)}</span>
            <span className="muted small">{feedbackCountText(mine.feedback_count)}</span>
          </div>
          <p className="publish-title">{mine.title}</p>
          <p className="gallery-desc">{mine.description}</p>
          <div className="publish-shot"><ScreenshotView url={mine.screenshot_url} title={mine.title} /></div>
        </div>
      )}

      {view.mode === 'published' && !editing && (
        <div className="publish-upload">
          <label htmlFor={`publish-shot-${d_id}`} className="small muted">화면 직접 올리기 (PNG·JPEG·WebP, 1MB 이하)</label>
          <input id={`publish-shot-${d_id}`} type="file" accept={SCREENSHOT_TYPES.join(',')} disabled={busy} onChange={upload} />
        </div>
      )}

      {view.mode === 'published' && !editing && (
        <div className="row gallery-actions">
          <Link className="link-button" to={listingPath(mine)}>갤러리에서 보기</Link>
          {view.canEdit && <button type="button" onClick={startEdit} disabled={busy}>수정</button>}
          {view.canUnpublish && <button type="button" className="danger" onClick={() => dialog.current?.showModal()} disabled={busy}>공개 끄기</button>}
        </div>
      )}

      {form}

      {notice && <p className="notice ok" role="status">{notice}</p>}
      {error && <p className="notice err" role="alert">{error}</p>}

      <UnpublishDialog dialogRef={dialog} feedbackCount={mine?.feedback_count} busy={busy} onConfirm={unpublish} />
    </section>
  )
}
