import { shouldBlockCancel } from './modal.js'

// 이름 입력 같은 짧은 폼을 담는 대화상자 - <dialog> + showModal(Esc로 닫힘, 배경 어두움). 제목 줄 오른쪽 위에 [닫기](접근성 이름 closeLabel)
// 요청 중(busy)에는 닫기·Esc 가 막혀 창이 먼저 사라지지 않는다. 열 때는 openModal(dialogRef.current)로 연다 (data-autofocus 칸에 초점)
export default function FormModal({ dialogRef, title, closeLabel, busy, onSubmit, onClose, children }) {
  return (
    <dialog ref={dialogRef} onCancel={(e) => { if (shouldBlockCancel(busy)) e.preventDefault() }} onClose={onClose}>
      <form onSubmit={onSubmit}>
        <div className="modal-head">
          <h2>{title}</h2>
          <button type="button" className="modal-close" aria-label={closeLabel} onClick={() => dialogRef.current?.close()} disabled={busy}>닫기</button>
        </div>
        {children}
      </form>
    </dialog>
  )
}
