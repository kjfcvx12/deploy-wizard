import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import HelpButton from '@shared/ui/HelpButton.jsx'

import { galleryApi } from './api.js'
import ScreenshotView from './ScreenshotView.jsx'
import { HELP_TOPICS } from './helpTopics.js'
import { canLoadMore, canOpen, errorText, feedbackCountText, listingPath, mergeCards, nextCursor, stateBadgeClass, stateLabel } from './logic.js'

// 공개 갤러리 목록 (로그인 없이 열린다) - 카드마다 제목·소개·언어·상태·의견 수, 운영 중이면 [열기], 누르면 상세. [더 보기]는 마지막 카드 번호를 커서로 쓴다
export default function GalleryListPage() {
  const [cards, setCards] = useState(null)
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

  // 처음 쪽을 받는다 - 늦게 온 응답은 버린다
  const load = async () => {
    const id = ++loadSeq.current
    setError('')
    try {
      const page = await galleryApi.list()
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

  useEffect(() => { load() }, [])

  // 다음 쪽을 이어 붙인다 - 두 번 누르거나 새로 받는 중이면 건너뛴다
  const loadMore = async () => {
    const after = nextCursor(cardsRef.current)
    if (moreRef.current || after === null) return
    moreRef.current = true
    setMoreBusy(true)
    setMoreError('')
    const id = loadSeq.current
    try {
      const page = await galleryApi.list(after)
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

  return (
    <>
      <div className="title-row">
        <h1 className="page-title">갤러리</h1>
        <HelpButton topics={HELP_TOPICS} topicKey="list" />
      </div>

      {!cards && !error && <p className="muted">불러오는 중…</p>}
      {!cards && error && (
        <div className="gallery-error">
          <p className="notice err" role="alert">{error}</p>
          <button type="button" onClick={() => { load() }}>다시 시도</button>
        </div>
      )}
      {cards && cards.length === 0 && <p className="muted gallery-empty">아직 공개된 서비스가 없습니다.</p>}

      {cards && cards.length > 0 && (
        <ul className="gallery-list">
          {cards.map((card) => (
            <li key={card.g_l_id} className="card gallery-card">
              <ScreenshotView url={card.screenshot_url} title={card.title} />
              <h2 className="gallery-title"><Link to={listingPath(card)} className="gallery-stretch">{card.title}</Link></h2>
              <p className="gallery-desc">{card.description}</p>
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
