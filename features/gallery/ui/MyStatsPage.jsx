import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import MeGuard from '@features/auth/ui/MeGuard.jsx'

import { galleryApi } from './api.js'
import { GALLERY_PATH } from './constants.js'
import { errorText, listingPath, readStats, statsRowText, statsTotalText } from './logic.js'

// 내 정보 > 갤러리 통계 (/me/gallery-stats) - 합계 한 줄과 내 글별 좋아요·접속·의견 수. 숨김 글도 `숨김됨`으로 함께 보인다
export default function MyStatsPage() {
  return (
    <MeGuard path="/me/gallery-stats">
      <MyStats />
    </MeGuard>
  )
}

// 통계를 받아 보인다 - 늦게 온 응답은 버린다
function MyStats() {
  const [stats, setStats] = useState(null)
  const [error, setError] = useState('')
  const alive = useRef(true)
  const seq = useRef(0)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 통계를 받는다 - 다시 시도도 이 함수
  const load = async () => {
    const id = ++seq.current
    setError('')
    try {
      const data = await galleryApi.stats()
      if (alive.current && id === seq.current) setStats(readStats(data))
    } catch (e) {
      if (alive.current && id === seq.current) setError(errorText(e))
    }
  }

  useEffect(() => { load() }, [])

  return (
    <>
      <h1 className="page-title">갤러리 통계</h1>
      {!stats && !error && <p className="muted">불러오는 중…</p>}
      {!stats && error && (
        <div className="gallery-error">
          <p className="notice err" role="alert">{error}</p>
          <button type="button" onClick={() => { load() }}>다시 시도</button>
        </div>
      )}
      {stats && (
        <>
          <section className="card stats-total" aria-label="합계">
            <p className="stats-total-text">{statsTotalText(stats.total)}</p>
          </section>
          {stats.items.length === 0 && (
            <p className="muted gallery-empty">아직 공개한 서비스가 없습니다. 배포 상세에서 공개할 수 있습니다.</p>
          )}
          {stats.items.length > 0 && (
            <ul className="gallery-list">
              {stats.items.map((item) => (
                <li key={item.g_l_id} className="card stats-row">
                  <h2 className="gallery-title"><Link to={listingPath(item)}>{item.title}</Link></h2>
                  <div className="row gallery-meta">
                    <span className="small">{statsRowText(item)}</span>
                    {item.hidden === true && <span className="badge exp">숨김됨</span>}
                  </div>
                </li>
              ))}
            </ul>
          )}
          <p className="small"><Link to={`${GALLERY_PATH}?scope=mine`}>내 갤러리 글 보기</Link></p>
        </>
      )}
    </>
  )
}
