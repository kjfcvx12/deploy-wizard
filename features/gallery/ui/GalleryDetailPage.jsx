import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'

import { authNavLinkView, copyText } from '@features/auth/ui/authLogic.js'
import { useAuth } from '@features/auth/ui/AuthProvider.jsx'
import { openModal } from '@features/accounts/ui/modal.js'
import HelpButton from '@shared/ui/HelpButton.jsx'
import { isValidId } from '@shared/ui/isValidId.js'
import NotFoundNotice from '@shared/ui/NotFoundNotice.jsx'

import { galleryApi } from './api.js'
import { RECAPTURE_POLL_MS } from './constants.js'
import FeedbackForm from './FeedbackForm.jsx'
import FeedbackItem from './FeedbackItem.jsx'
import ScreenshotView from './ScreenshotView.jsx'
import HideDialog from './HideDialog.jsx'
import OwnerTools from './OwnerTools.jsx'
import { HELP_TOPICS } from './helpTopics.js'
import { applyLikeResult, authorText, canLike, canOpen, canOwnerEdit, canReportListing, canWrite, errorText, feedbackCountText, likeErrorText, likeCountText, listingUrl, optimisticLike, publishedText, screenshotChanged, shouldPollRecapture, stateBadgeClass, stateLabel, viewCountText } from './logic.js'
import ReportDialog from './ReportDialog.jsx'

const NOT_FOUND_TEXT = '공개된 서비스가 없습니다. 주인이 공개를 껐거나 신고로 가려졌을 수 있습니다.'

// 신고가 접수됐다는 안내 - 같은 사람의 두 번째 신고는 세지 않는다
const reportedText = (counted) => (counted ? '신고했습니다. 여러 사람이 신고하면 자동으로 가려집니다.' : '이미 신고한 항목입니다.')

// 공개 상세 (로그인 없이 열린다) - 번호가 바뀌면 안쪽 화면을 key 로 새로 만든다: 같은 Route 라 컴포넌트가 그대로 남으면
// 옛 번호를 붙든 요청(다시 받기·신고·숨기기)이 새 번호 화면에 옛 내용을 덮어쓰고 쓰던 답글 글도 남기 때문이다. 번호가 이상하면 요청 없이 안내
export default function GalleryDetailPage() {
  const { g_l_id } = useParams()
  if (!isValidId(g_l_id)) return <NotFoundNotice text={NOT_FOUND_TEXT} />
  return <GalleryDetailInner key={g_l_id} g_l_id={g_l_id} />
}

// 한 서비스의 상세 - 소개·상태·[열기]와 의견·답글. 로그인하면 쓰기·신고, 주인이면 숨기기·답글. 화면이 사라지면(alive=false) 늦게 온 응답은 버린다
function GalleryDetailInner({ g_l_id }) {
  const location = useLocation()
  const { config, status } = useAuth()
  const signedIn = status === 'signed_in'

  const [detail, setDetail] = useState(null)
  const [notFound, setNotFound] = useState(false)
  const [error, setError] = useState('')
  const [actionError, setActionError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [target, setTarget] = useState(null)
  const [reportError, setReportError] = useState('')
  const [hideTarget, setHideTarget] = useState(null)
  // 화면 다시 찍기를 기다리는 중이면 { before(처음 화면 주소), tries } - 아니면 null
  const [recap, setRecap] = useState(null)
  // 링크 복사 결과 - ok(복사함) · fail(클립보드를 못 써서 선택 가능한 입력칸을 보임) · null
  const [linkCopy, setLinkCopy] = useState(null)
  const likeRef = useRef(false)
  const alive = useRef(true)
  const loadSeq = useRef(0)
  const busyRef = useRef(false)
  const dialog = useRef(null)
  const hideDialog = useRef(null)
  const noticeRef = useRef(null)
  const actionErrorRef = useRef(null)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 상세를 받는다 - 늦게 온 응답은 버리고, 이미 받은 것은 그대로 둔 채 갈아 끼운다. 없는 목록(404)이면 안내 화면
  const load = async () => {
    const id = ++loadSeq.current
    try {
      const data = await galleryApi.detail(g_l_id)
      if (!alive.current || id !== loadSeq.current) return
      setDetail(data)
      setNotFound(false)
      setError('')
    } catch (e) {
      if (!alive.current || id !== loadSeq.current) return
      if (e?.status === 404) {
        setNotFound(true)
        setDetail(null)
      } else {
        setError(errorText(e))
      }
    }
  }

  // 처리 결과 안내가 새로 뜨면 그곳으로 초점과 화면을 옮긴다 (긴 의견 목록 아래에서 눌러도 결과를 놓치지 않게)
  useEffect(() => { if (notice) noticeRef.current?.focus() }, [notice, notFound])
  useEffect(() => { if (actionError) actionErrorRef.current?.focus() }, [actionError])

  // 처음 열 때와 로그인 상태가 바뀔 때 받는다 (내 의견·주인 표시가 달라진다)
  useEffect(() => { load() }, [signedIn])

  // 다시 찍은 화면이 왔는지 3초 간격으로 몇 번 다시 받아 본다 (약 30초) - 오면 안내하고 멈춘다
  useEffect(() => {
    if (!recap || !detail) return undefined
    if (screenshotChanged(recap.before, detail.screenshot_url)) {
      setRecap(null)
      setNotice('새 화면이 올라왔습니다.')
      return undefined
    }
    if (!shouldPollRecapture(recap.before, detail.screenshot_url, recap.tries)) {
      setRecap(null)
      setNotice('아직 새 화면이 오지 않았습니다. 잠시 뒤 새로고침해 주세요.')
      return undefined
    }
    const timer = setTimeout(() => {
      setRecap((r) => (r ? { ...r, tries: r.tries + 1 } : r))
      load()
    }, RECAPTURE_POLL_MS)
    return () => clearTimeout(timer)
  }, [recap, detail])

  // 링크 복사 - 이 주소의 절대 경로를 클립보드에 넣고, 못 하면 선택 가능한 입력칸을 보인다
  const copyLink = async () => {
    const url = listingUrl(window.location.origin, g_l_id)
    if (!url) return
    const ok = await copyText(url, typeof navigator === 'undefined' ? undefined : navigator.clipboard)
    if (alive.current) setLinkCopy(ok ? 'ok' : 'fail')
  }

  // 좋아요 - 먼저 화면에 반영하고 서버가 거절하면 되돌린다. 연타는 한 번만
  const like = async () => {
    if (likeRef.current || !detail) return
    likeRef.current = true
    setActionError('')
    const before = detail
    setDetail(optimisticLike(before))
    try {
      const result = await galleryApi.like(g_l_id)
      if (alive.current) setDetail((d) => (d ? applyLikeResult(d, result) : d))
    } catch (e) {
      if (alive.current) {
        setDetail((d) => (d ? { ...d, liked_by_me: before.liked_by_me, like_count: before.like_count } : d))
        setActionError(likeErrorText(e))
      }
    } finally {
      likeRef.current = false
    }
  }

  // 한 번에 하나만 보내는 요청 틀 - 끝나면 상세를 다시 받는다
  const run = async (action) => {
    if (busyRef.current) return null
    busyRef.current = true
    setBusy(true)
    setActionError('')
    setNotice('')
    try {
      return await action()
    } finally {
      busyRef.current = false
      if (alive.current) setBusy(false)
    }
  }

  // 의견·답글 쓰기 - 실패하면 던져 폼이 오류를 보이게 한다
  const create = async ({ kind, body }, parentId = null) => {
    await galleryApi.feedbackCreate(g_l_id, { kind, body, parent_id: parentId })
    await load()
  }

  // 신고 창을 연다 - 대상은 의견 또는 서비스
  const askReport = (next) => {
    if (busyRef.current) return
    setReportError('')
    setTarget(next)
    openModal(dialog.current)
  }

  // 신고를 보낸다 - 성공하면 창을 닫고 안내, 실패하면 창 안에 오류
  const sendReport = async (reason) => {
    if (!target) return
    await run(async () => {
      setReportError('')
      try {
        const result = target.kind === 'listing' ? await galleryApi.listingReport(g_l_id, reason) : await galleryApi.feedbackReport(target.f_id, reason)
        if (!alive.current) return
        dialog.current?.close()
        setNotice(reportedText(result?.counted))
        await load()
      } catch (e) {
        if (alive.current) setReportError(errorText(e))
      }
    })
  }

  // 숨기기 확인 창을 연다 - 되돌릴 수 없는 일이라 바로 숨기지 않는다
  const askHide = (item) => {
    if (busyRef.current) return
    setHideTarget(item)
    openModal(hideDialog.current)
  }

  // 확인 창의 [숨기기] - 창은 안내·오류를 띄우기 전에 닫는다 (열린 모달 밖은 초점이 가지 않아 안내로 초점을 옮길 수 없다). 요청이 실제로 돌았을 때만 닫는다
  const hide = async () => {
    const item = hideTarget
    if (!item) return
    await run(async () => {
      let failure = ''
      try {
        await galleryApi.feedbackHide(item.f_id)
      } catch (e) {
        failure = errorText(e)
      }
      hideDialog.current?.close()
      if (!alive.current) return
      if (failure) {
        setActionError(failure)
        return
      }
      setNotice('의견을 숨겼습니다.')
      await load()
    })
  }

  // 주인의 답글 - 폼이 오류를 보이도록 던진다
  const reply = async (item, values) => {
    await create(values, item.f_id)
  }

  // 목록 신고가 3번째 신고라 목록이 가려지면 다시 받기가 404 가 된다 - 신고했다는 안내는 그대로 보인다
  if (notFound) {
    return (
      <>
        {notice && <p className="notice ok" role="status" tabIndex={-1} ref={noticeRef}>{notice}</p>}
        <NotFoundNotice text={NOT_FOUND_TEXT} />
      </>
    )
  }
  if (!detail) {
    return error
      ? <div className="gallery-error"><p className="notice err" role="alert">{error}</p><button type="button" onClick={() => { load() }}>다시 시도</button></div>
      : <p className="muted">불러오는 중…</p>
  }

  const feedbacks = Array.isArray(detail.feedbacks) ? detail.feedbacks : []
  const loginLink = authNavLinkView({ config, status, path: location.pathname + location.search })
  return (
    <>
      <p className="small back-link"><Link to="/gallery">← 갤러리</Link></p>

      <section className="card">
        <div className="title-row">
          <h1 className="page-title gallery-detail-title">{detail.title}</h1>
        </div>
        <ScreenshotView url={detail.screenshot_url} title={detail.title} />
        <p className="gallery-desc">{detail.description}</p>
        <div className="row gallery-meta">
          <span className={`badge ${stateBadgeClass(detail.state)}`}>{stateLabel(detail.state)}</span>
          {detail.language && <span className="muted small">{detail.language}</span>}
          <span className="muted small">{feedbackCountText(detail.feedback_count)}</span>
        </div>
        <div className="row gallery-meta gallery-social">
          <span className="small">{authorText(detail.author_nick)}</span>
          {publishedText(detail.published_at) && <span className="muted small">{publishedText(detail.published_at)}</span>}
          <span className="muted small">{viewCountText(detail.view_count)}</span>
          {signedIn
            ? (
              <button
                type="button" className={`gallery-like${detail.liked_by_me ? ' on' : ''}`} onClick={() => { like() }}
                aria-pressed={detail.liked_by_me === true} disabled={!canLike(detail, signedIn)} aria-label="좋아요"
                title={detail.is_owner ? '내 서비스에는 좋아요를 누를 수 없습니다' : undefined}
              >
                {`${detail.liked_by_me ? '♥' : '♡'} ${detail.like_count ?? 0}`}
              </button>
            )
            : <span className="muted small">{likeCountText(detail.like_count)}</span>}
        </div>
        <div className="row gallery-actions">
          {canOpen(detail) && (
            <a className="link-button" href={detail.url} target="_blank" rel="noopener noreferrer nofollow" aria-label={`${detail.title} 열기 (새 탭)`}>열기</a>
          )}
          <button type="button" onClick={() => { copyLink() }}>링크 복사</button>
          {canReportListing(detail, signedIn) && <button type="button" onClick={() => askReport({ kind: 'listing' })} disabled={busy}>이 서비스 신고</button>}
        </div>
        {linkCopy === 'ok' && <p className="notice ok gallery-link-note" role="status">링크를 복사했습니다.</p>}
        {linkCopy === 'fail' && (
          <div className="gallery-link-note" role="status">
            <p className="small muted">자동으로 복사하지 못했습니다. 아래 주소를 직접 선택해 복사해 주세요.</p>
            <input type="text" readOnly className="gallery-link-input" aria-label="갤러리 링크" value={listingUrl(window.location.origin, g_l_id) ?? ''} onFocus={(e) => e.target.select()} />
          </div>
        )}
      </section>

      {canOwnerEdit(detail, signedIn) && (
        <OwnerTools
          detail={detail} waiting={recap !== null} onNotice={setNotice} onError={setActionError}
          onChanged={() => { load() }} onRecapture={() => setRecap({ before: detail.screenshot_url, tries: 0 })}
        />
      )}

      {error && <p className="notice err" role="alert">{`새로 받지 못했습니다: ${error}`}</p>}
      {actionError && <p className="notice err" role="alert" tabIndex={-1} ref={actionErrorRef}>{actionError}</p>}
      {notice && <p className="notice ok" role="status" tabIndex={-1} ref={noticeRef}>{notice}</p>}

      <section className="card">
        <div className="title-row">
          <h2>의견</h2>
          <HelpButton topics={HELP_TOPICS} topicKey="detail" />
        </div>
        {feedbacks.length === 0 && <p className="muted">아직 의견이 없습니다.</p>}
        {feedbacks.length > 0 && (
          <ul className="fb-list">
            {feedbacks.map((item) => (
              <FeedbackItem
                key={item.f_id} item={item} detail={detail} signedIn={signedIn} isTop busy={busy}
                onReport={(it) => askReport({ kind: 'feedback', f_id: it.f_id })} onHide={askHide} onReply={reply}
              />
            ))}
          </ul>
        )}
      </section>

      <section className="card">
        <h2>의견 쓰기</h2>
        {canWrite({ signedIn })
          ? <FeedbackForm idPrefix="new" onSubmit={(values) => create(values)} />
          : status === 'signed_out' && (
            <p className="muted">로그인하면 의견을 쓸 수 있습니다.{loginLink && <> <Link to={loginLink.to}>{loginLink.label}</Link></>}</p>
          )}
      </section>

      <HideDialog dialogRef={hideDialog} busy={busy} onConfirm={hide} onClose={() => setHideTarget(null)} />

      <ReportDialog
        dialogRef={dialog} title={target?.kind === 'listing' ? '서비스 신고' : '의견 신고'} busy={busy} error={reportError}
        onSubmit={sendReport} onClose={() => setTarget(null)}
      />
    </>
  )
}
