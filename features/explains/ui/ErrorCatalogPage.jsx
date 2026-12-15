import { useEffect, useRef, useState } from 'react'

import { explainApi } from './api.js'
import { errorText, filterCatalog } from './logic.js'

// 배포 오류 모음 (/errors) - 서버의 해설 규칙표를 그대로 보여 준다. 규칙이 늘면 서버만 고쳐도 목록이 늘어난다
export default function ErrorCatalogPage() {
  const [items, setItems] = useState(null)
  const [error, setError] = useState('')
  const [query, setQuery] = useState('')
  const alive = useRef(true)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 목록을 받는다
  const load = async () => {
    setError('')
    try {
      const list = await explainApi.catalog()
      if (alive.current) setItems(Array.isArray(list) ? list : [])
    } catch (e) {
      if (alive.current) setError(errorText(e))
    }
  }

  useEffect(() => { load() }, [])

  const shown = filterCatalog(items, query)

  return (
    <>
      <div className="title-row">
        <h1 className="page-title">배포 오류 모음</h1>
      </div>
      <p className="muted">배포 중에 만날 수 있는 오류와 원인·조치입니다. 항목을 누르면 펼쳐집니다.</p>

      {!items && !error && <p className="muted">불러오는 중…</p>}
      {!items && error && (
        <div className="error-catalog-error">
          <p className="notice err" role="alert">목록을 불러오지 못했습니다. {error}</p>
          <button type="button" onClick={() => { load() }}>다시 시도</button>
        </div>
      )}

      {items && (
        <>
          <input
            type="search"
            className="error-catalog-search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="오류 문구·원인·조치 검색"
            aria-label="오류 검색"
          />
          {items.length === 0 && <p className="muted">등록된 오류가 아직 없습니다.</p>}
          {items.length > 0 && shown.length === 0 && <p className="muted">검색어에 맞는 오류가 없습니다.</p>}
          <ul className="error-catalog-list">
            {shown.map((item) => (
              <li key={item.id} className="card error-catalog-item">
                <details>
                  <summary>{item.summary}</summary>
                  <p className="error-catalog-cause">{item.cause}</p>
                  {item.actions.length > 0 && (
                    <ol className="error-catalog-actions">
                      {item.actions.map((action, index) => <li key={index}>{action}</li>)}
                    </ol>
                  )}
                </details>
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  )
}
