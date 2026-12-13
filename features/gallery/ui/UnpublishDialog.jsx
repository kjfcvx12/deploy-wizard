import { shouldBlockCancel } from '@features/accounts/ui/modal.js'

import { unpublishConfirmText } from './logic.js'

// 공개 끄기 확인 창 - 의견·신고가 함께 지워진다고 알린다. 기본 초점은 안전한 [그대로 두기], 요청 중에는 닫기·Esc 가 막힌다
export default function UnpublishDialog({ dialogRef, feedbackCount, busy, onConfirm }) {
  return (
    <dialog ref={dialogRef} onCancel={(e) => { if (shouldBlockCancel(busy)) e.preventDefault() }}>
      <h2 style={{ marginTop: 0 }}>갤러리 공개를 끌까요?</h2>
      <p>{unpublishConfirmText(feedbackCount)}</p>
      <div className="row" style={{ justifyContent: 'flex-end' }}>
        {/* React 의 autoFocus 는 닫힌 창에서 먹지 않아 showModal 이 첫 선택지에 초점을 준다 - 속성을 직접 달아 안전한 버튼에 둔다 */}
        <button type="button" ref={(el) => el?.setAttribute('autofocus', '')} onClick={() => dialogRef.current?.close()} disabled={busy}>그대로 두기</button>
        <button type="button" className="danger" onClick={onConfirm} disabled={busy}>{busy ? '끄는 중…' : '공개 끄기'}</button>
      </div>
    </dialog>
  )
}
