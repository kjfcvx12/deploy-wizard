import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import HelpButton from '@shared/ui/HelpButton.jsx'

import { useAuth } from '@features/auth/ui/AuthProvider.jsx'

import { galleryApi } from './api.js'
import { DEFAULT_SORT, SEARCH_DEBOUNCE_MS, SEARCH_MAX, SORTS } from './constants.js'
import ScreenshotView from './ScreenshotView.jsx'
import { HELP_TOPICS } from './helpTopics.js'
import { applyLikeResult, authorText, canLike, canLoadMore, canOpen, clipSearch, emptyListText, errorText, feedbackCountText, likeCountText, likeErrorText, listingPath, mergeCards, nextPage, normalizeSort, optimisticLike, publishedText, replaceCard, stateBadgeClass, stateLabel, viewCountText } from './logic.js'

// 공개 갤러리 목록 (로그인 없이 열린다) - 카드마다 제목·소개·언어·상태·의견 수, 운영 중이면 [열기], 누르면 상세. [더 보기]는 마지막 카드 번호를 커서로 쓴다
export default function GalleryListPage() {
  const { status } = useAuth()
  const signedIn = status === 'signed_in'
  const [cards, setCards] = useState(null)
  const [sort, setSort] = useState(DEFAULT_SORT)
  const [text, setText] = useState('')
  const [q, setQ] = useState('')
  const [likeError, setLikeError] = useState('')
  const likeBusy = useRef(new Set())
  const [more, setMore] = useState(false)
  const [error, setError] = useState('')
  const [moreError, setMoreError] = useState('')
  const [moreBusy, setMoreBusy] = useState(false)
  const alive = useRef(true)
  const loadSeq = useRef(0)
  const moreRef = useRef(false)
  const cardsRef = useRef(null)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 검색칸 입력을 멈추고 잠시 뒤에만 목록에 반영한다
  useEffect(() => {
    const next = text.trim()
    if (next === q) return undefined
    const timer = setTimeout(() => setQ(next), SEARCH_DEBOUNCE_MS)
    return () => clearTimeout(timer)
  }, [text, q])

  // 처음 쪽을 받는다 - 늦게 온 응답은 버린다
  const load = async () => {
    const id = ++loadSeq.current
    setError('')
    try {
      const page = await galleryApi.list(undefined, { sort, q })
      if (!alive.current || id !== loadSeq.current) return
      cardsRef.current = page
      setCards(page)
      setMore(canLoadMore(page))
      setMoreError('')
    } catch (e) {
      if (!alive.current || id !== loadSeq.current) return
      setError(errorText(e))
    }
  }

  // 정렬·검색어가 바뀌면 처음 쪽부터 다시 받는다 (로그인 상태가 바뀌면 내 좋아요 표시도 달라진다)
  useEffect(() => { load() }, [sort, q, signedIn])

  // 다음 쪽을 이어 붙인다 - 두 번 누르거나 새로 받는 중이면 건너뛴다
  const loadMore = async () => {
    const next = nextPage(cardsRef.current, sort)
    if (moreRef.current || next === null) return
    moreRef.current = true
    setMoreBusy(true)
    setMoreError('')
    const id = loadSeq.current
    try {
      const page = await galleryApi.list(next.after, { sort, q, offset: next.offset })
      if (!alive.current || id !== loadSeq.current) return
      const merged = mergeCards(cardsRef.current, page)
      cardsRef.current = merged
      setCards(merged)
      setMore(canLoadMore(page))
    } catch (e) {
      if (alive.current && id === loadSeq.current) setMoreError(errorText(e))
    } finally {
      moreRef.current = false
      if (alive.current) setMoreBusy(false)
    }
  }

  // 좋아요 - 먼저 화면에 반영하고, 서버가 거절하면 되돌린다. 같은 카드는 한 번에 하나만
  const like = async (card) => {
    if (likeBusy.current.has(card.g_l_id)) return
    likeBusy.current.add(card.g_l_id)
    setLikeError('')
    const before = card
    const swap = (next) => {
      const merged = replaceCard(cardsRef.current, next)
      cardsRef.current = merged
      setCards(merged)
    }
    swap(optimisticLike(before))
    const seq = loadSeq.current
    try {
      const result = await galleryApi.like(card.g_l_id)
      if (alive.current && seq === loadSeq.current) swap(applyLikeResult(optimisticLike(before), result))
    } catch (e) {
      if (alive.current && seq === loadSeq.current) {
        swap(before)
        setLikeError(likeErrorText(e))
      }
    } finally {
      likeBusy.current.delete(card.g_l_id)
    }
  }

  return (
    <>
      <div className="title-row">
        <h1 className="page-title">갤러리</h1>
        <HelpButton topics={HELP_TOPICS} topicKey="list" />
      </div>

      <div className="gallery-tools">
        <input
          type="search" className="gallery-search" value={text} maxLength={SEARCH_MAX} placeholder="제목·소개 검색" aria-label="갤러리 검색"
          onChange={(e) => setText(clipSearch(e.target.value))} autoComplete="off"
        />
        <select className="gallery-sort" value={sort} aria-label="정렬" onChange={(e) => setSort(normalizeSort(e.target.value))}>
          {SORTS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
        </select>
      </div>
      {likeError && <p className="notice err" role="alert">{likeError}</p>}

      {!cards && !error && <p className="muted">불러오는 중…</p>}
      {!cards && error && (
        <div className="gallery-error">
          <p className="notice err" role="alert">{error}</p>
          <button type="button" onClick={() => { load() }}>다시 시도</button>
        </div>
      )}
      {cards && cards.length === 0 && <p className="muted gallery-empty">{emptyListText(q)}</p>}

      {cards && cards.length > 0 && (
        <ul className="gallery-list">
          {cards.map((card) => (
            <li key={card.g_l_id} className="card gallery-card">
              <ScreenshotView url={card.screenshot_url} title={card.title} />
              <h2 className="gallery-title"><Link to={listingPath(card)} className="gallery-stretch">{card.title}</Link></h2>
              <p className="gallery-desc">{card.description}</p>
              <div className="row gallery-meta gallery-social">
                <span className="small">{authorText(card.author_nick)}</span>
                {publishedText(card.published_at) && <span className="muted small">{publishedText(card.published_at)}</span>}
                <span className="muted small">{viewCountText(card.view_count)}</span>
                {signedIn
                  ? (
                    <button
                      type="button" className={`gallery-like${card.liked_by_me ? ' on' : ''}`} onClick={() => { like(card) }}
                      aria-pressed={card.liked_by_me === true} disabled={!canLike(card, signedIn)} aria-label={`${card.title} 좋아요`}
                    >
                      {`${card.liked_by_me ? '♥' : '♡'} ${card.like_count ?? 0}`}
                    </button>
                  )
                  : <span className="muted small">{likeCountText(card.like_count)}</span>}
              </div>
              <div className="row gallery-meta">
                <span className={`badge ${stateBadgeClass(card.state)}`}>{stateLabel(card.state)}</span>
                {card.language && <span className="muted small">{card.language}</span>}
                <span className="muted small">{feedbackCountText(card.feedback_count)}</span>
                {canOpen(card) && (
                  <a className="link-button gallery-open" href={card.url} target="_blank" rel="noopener noreferrer nofollow" aria-label={`${card.title} 열기 (새 탭)`}>열기</a>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}

      {cards && more && (
        <div className="gallery-more">
          {moreError && <p className="notice err" role="alert">{moreError}</p>}
          <button type="button" onClick={() => { loadMore() }} disabled={moreBusy}>{moreBusy ? '불러오는 중…' : '더 보기'}</button>
        </div>
      )}
    </>
  )
}
