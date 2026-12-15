import { useRef, useState } from 'react'

import { galleryApi } from './api.js'
import PublishCard from './PublishCard.jsx'
import { recaptureErrorText } from './logic.js'

// 상세의 주인 도구 - [화면 다시 찍기]와 기존 공개 카드(제목·소개 수정, 화면 직접 올리기, 공개 끄기)를 같은 화면에 둔다. 서버가 owner_deploy_id 를 준 주인에게만 그려진다
export default function OwnerTools({ detail, waiting, onNotice, onError, onChanged, onRecapture }) {
  const [busy, setBusy] = useState(false)
  const sending = useRef(false)

  // 화면 다시 찍기 - 서버는 바로 202 를 주고 캡처는 뒤에서 돈다. 429·409 는 한국어 문구로
  const recapture = async () => {
    if (sending.current) return
    sending.current = true
    setBusy(true)
    onError('')
    onNotice('')
    try {
      await galleryApi.recapture(detail.g_l_id)
      onNotice('화면을 다시 찍고 있습니다. 잠시 뒤 새 화면이 보입니다.')
      onRecapture()
    } catch (e) {
      onError(recaptureErrorText(e))
    } finally {
      sending.current = false
      setBusy(false)
    }
  }

  return (
    <section className="owner-tools" aria-label="내 서비스 관리">
      <h2>내 서비스 관리</h2>
      <div className="row gallery-actions">
        <button type="button" onClick={() => { recapture() }} disabled={busy || waiting}>{busy || waiting ? '화면 찍는 중…' : '화면 다시 찍기'}</button>
      </div>
      <PublishCard deploy={{ d_id: detail.owner_deploy_id, status: detail.state === 'running' ? 'running' : 'stopped' }} onChanged={onChanged} />
    </section>
  )
}
