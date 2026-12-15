import { useEffect, useState } from 'react'

import { screenshotSrc } from './logic.js'

// 서비스 화면 이미지 - 가로세로 비율을 고정한 상자 안에 왜곡 없이 채운다. 없거나 불러오지 못하면 "화면 없음" 글자
export default function ScreenshotView({ url, title }) {
  const src = screenshotSrc(url)
  const [failed, setFailed] = useState(false)
  // 주소가 바뀌면(새 화면 올림) 실패 표시를 지우고 다시 시도한다
  useEffect(() => { setFailed(false) }, [src])
  return (
    <div className="shot">
      {src && !failed
        ? <img className="shot-img" src={src} alt={`${title ?? '서비스'} 화면`} loading="lazy" onError={() => setFailed(true)} />
        : <span className="shot-empty muted small">화면 없음</span>}
    </div>
  )
}
