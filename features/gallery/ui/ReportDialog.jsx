import { useState } from 'react'

import FormModal from '@features/accounts/ui/FormModal.jsx'

import { REPORT_REASON_MAX } from './constants.js'
import { validateReportReason } from './logic.js'

// 신고 사유 창 - 사유는 비워도 된다(보내지 않음). 요청 중에는 닫기·보내기가 막힌다
export default function ReportDialog({ dialogRef, title, busy, error, onSubmit, onClose }) {
  const [reason, setReason] = useState('')
  const [localError, setLocalError] = useState('')

  // 보내기 - 글자 수가 넘으면 요청 없이 안내한다
  const submit = (e) => {
    e.preventDefault()
    if (busy) return
    const problem = validateReportReason(reason)
    setLocalError(problem || '')
    if (!problem) onSubmit(reason)
  }

  // 닫힐 때 입력을 비운다
  const closed = () => {
    setReason('')
    setLocalError('')
    onClose()
  }

  const shown = localError || error
  return (
    <FormModal dialogRef={dialogRef} title={title} closeLabel="신고 창 닫기" busy={busy} onSubmit={submit} onClose={closed}>
      <label htmlFor="report-reason" className="muted small">신고 사유 (선택)</label>
      <textarea
        id="report-reason" className="fb-textarea" rows={4} value={reason} data-autofocus
        onChange={(e) => setReason(e.target.value)} disabled={busy} aria-describedby="report-reason-count"
      />
      <p id="report-reason-count" className="muted small fb-count">{`${[...reason].length}/${REPORT_REASON_MAX}`}</p>
      {shown && <p className="notice err" role="alert">{shown}</p>}
      <div className="row" style={{ marginTop: 12 }}>
        <button type="submit" className="primary" disabled={busy}>{busy ? '보내는 중…' : '신고하기'}</button>
        <button type="button" onClick={() => dialogRef.current?.close()} disabled={busy}>취소</button>
      </div>
    </FormModal>
  )
}
