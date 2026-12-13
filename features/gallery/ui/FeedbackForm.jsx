import { useEffect, useRef, useState } from 'react'

import { FEEDBACK_KINDS, FEEDBACK_MAX, KIND_LABEL } from './constants.js'
import { errorText, trimmedLength, validateFeedback } from './logic.js'

// 의견 쓰기 폼 - 종류(댓글·개선 제안)와 본문. 답글(fixedKind)에는 종류 선택이 없다. 보내는 중에는 다시 보낼 수 없다
// onSubmit({kind, body}) 는 Promise - 실패하면 이 폼이 오류를 보이고 내용을 남긴다
export default function FeedbackForm({ idPrefix, fixedKind = null, submitLabel = '의견 남기기', onSubmit, onCancel = null }) {
  const [kind, setKind] = useState(fixedKind || 'comment')
  const [body, setBody] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const alive = useRef(true)
  const sending = useRef(false)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 보내기 - 검사에 걸리면 요청 없이 안내, 성공하면 본문을 비운다
  const submit = async (e) => {
    e.preventDefault()
    if (sending.current) return
    const problem = validateFeedback({ kind, body })
    if (problem) {
      setError(problem)
      return
    }
    sending.current = true
    setBusy(true)
    setError('')
    try {
      await onSubmit({ kind, body: body.trim() })
      if (alive.current) setBody('')
    } catch (err) {
      if (alive.current) setError(errorText(err))
    } finally {
      sending.current = false
      if (alive.current) setBusy(false)
    }
  }

  const length = trimmedLength(body)
  return (
    <form className="fb-form" onSubmit={submit}>
      {!fixedKind && (
        <div role="radiogroup" aria-label="의견 종류" className="row fb-kinds">
          {FEEDBACK_KINDS.map((value) => (
            <label key={value} className="fb-kind">
              <input type="radio" name={`${idPrefix}-kind`} value={value} checked={kind === value} disabled={busy} onChange={() => setKind(value)} />
              {KIND_LABEL[value]}
            </label>
          ))}
        </div>
      )}
      <label htmlFor={`${idPrefix}-body`} className="sr-only">{fixedKind ? '답글 내용' : '의견 내용'}</label>
      <textarea
        id={`${idPrefix}-body`} className="fb-textarea" rows={3} value={body} disabled={busy}
        onChange={(e) => setBody(e.target.value)} aria-describedby={`${idPrefix}-count`}
      />
      <p id={`${idPrefix}-count`} className={`small fb-count${length > FEEDBACK_MAX ? ' over' : ' muted'}`}>{`${length}/${FEEDBACK_MAX}`}</p>
      {error && <p className="notice err" role="alert">{error}</p>}
      <div className="row" style={{ marginTop: 8 }}>
        <button type="submit" className="primary" disabled={busy}>{busy ? '보내는 중…' : submitLabel}</button>
        {onCancel && <button type="button" onClick={onCancel} disabled={busy}>취소</button>}
      </div>
    </form>
  )
}
