import { shouldBlockCancel } from '@features/accounts/ui/modal.js'

import { HIDE_CONFIRM_TITLE, hideConfirmText } from './logic.js'

// 의견 숨기기 확인 창 - 주인이 되돌릴 수 없는 일이라 한 번 더 묻는다. 기본 초점은 안전한 [그대로 두기], 요청 중에는 닫기·Esc 가 막힌다
export default function HideDialog({ dialogRef, busy, onConfirm, onClose }) {
  return (
    <dialog ref={dialogRef} onCancel={(e) => { if (shouldBlockCancel(busy)) e.preventDefault() }} onClose={onClose}>
      <h2 style={{ marginTop: 0 }}>{HIDE_CONFIRM_TITLE}</h2>
      <p>{hideConfirmText()}</p>
      <div className="row" style={{ justifyContent: 'flex-end' }}>
        {/* React 의 autoFocus 는 닫힌 창에서 먹지 않아 showModal 이 첫 선택지에 초점을 준다 - 속성을 직접 달아 안전한 버튼에 둔다 */}
        <button type="button" ref={(el) => el?.setAttribute('autofocus', '')} onClick={() => dialogRef.current?.close()} disabled={busy}>그대로 두기</button>
        <button type="button" className="danger" onClick={onConfirm} disabled={busy}>{busy ? '숨기는 중…' : '숨기기'}</button>
      </div>
    </dialog>
  )
}
