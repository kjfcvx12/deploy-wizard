import { useState } from 'react'

import { deployApi } from './api.js'
import { dbCanRetryStop, dbCardSummary } from './databaseLogic.js'

// 상세 화면의 DB 카드 - 상태·접속 호스트(비밀번호·주소 전체는 서버가 주지 않는다)·삭제할 때의 방식. 삭제 방식은 삭제 창에서 바꾼다
// onChanged() 는 다시 읽기를 부탁한다
export default function DatabaseCard({ deploy, onChanged }) {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const summary = dbCardSummary(deploy.database)
  if (!summary || summary.state === 'detected') return null

  // 멈춘 배포인데 DB 가 아직 켜져 있을 때 - 스냅샷을 남기고 내린다
  const retryStop = async () => {
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const result = await deployApi.stopDatabase(deploy.d_id)
      setMessage(result?.message || 'DB 멈춤을 요청했습니다.')
      onChanged?.()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="card db-card" aria-label="데이터베이스">
      <div className="row spread">
        <h3 style={{ margin: 0 }}>데이터베이스 ({summary.engine})</h3>
        <span className={`badge ${summary.tone}`}>{summary.stateLabel}</span>
      </div>
      <dl className="db-facts">
        {summary.hostPort && (<><dt>접속 주소</dt><dd><code>{summary.hostPort}</code></dd></>)}
        {summary.snapshotId && (<><dt>스냅샷</dt><dd><code>{summary.snapshotId}</code></dd></>)}
        <dt>삭제할 때</dt>
        <dd>{summary.policyLabel}</dd>
      </dl>
      <p className="muted small" style={{ margin: '8px 0 0' }}>삭제 방식은 [삭제]를 누를 때 고릅니다. 비밀번호는 화면에 보이지 않고 앱에 환경변수로만 전달됩니다.</p>

      {dbCanRetryStop(deploy) && (
        <div className="notice warn">
          <p style={{ margin: '0 0 8px' }}>배포는 멈췄지만 DB가 아직 켜져 있어 DB 요금이 계속 나옵니다. 스냅샷을 남기고 DB를 내립니다.</p>
          <button onClick={retryStop} disabled={busy}>DB 멈춤 다시 시도</button>
        </div>
      )}
      {message && <div className="notice ok">{message}</div>}
      {error && <div className="notice err">{error}</div>}
    </section>
  )
}
