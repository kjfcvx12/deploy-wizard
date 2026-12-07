import { useEffect, useState } from 'react'

import { pricingApi } from '@features/pricing/ui/api.js'

import { deployApi } from './api.js'
import { DB_POLICIES, dbAnswerPayload, dbPolicyHelp, dbPolicyLabel } from './databaseLogic.js'
import DbCostLines from './DbCostLines.jsx'

// 입력 대기(needs_input) 중 "DB를 만들까요?" 카드 - [DB 만들기] [DB 없이 계속] [취소]
// onAnswered(deploy, message) 로 서버가 돌려준 배포와 안내 글을 넘긴다
export default function DatabaseQuestionCard({ deploy, onAnswered }) {
  const [policy, setPolicy] = useState('snapshot')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [estimate, setEstimate] = useState(null)

  // 만들면 얼마가 드는지 - 못 받아도 고를 수는 있다
  useEffect(() => {
    let alive = true
    pricingApi.estimate({ database: true }).then((data) => alive && setEstimate(data)).catch(() => {})
    return () => { alive = false }
  }, [])

  const answer = async (mode) => {
    setBusy(true)
    setError('')
    try {
      const result = await deployApi.answerDatabase(deploy.d_id, dbAnswerPayload(mode, policy))
      onAnswered?.(result.deploy, result.message)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="card db-question" aria-label="데이터베이스 선택">
      <h3 style={{ margin: '0 0 8px' }}>이 앱은 PostgreSQL을 쓰는 것 같아요</h3>
      <p style={{ margin: '0 0 12px' }}>
        DB를 만들면 RDS PostgreSQL(db.t4g.micro)이 함께 생기고, 접속 정보는 앱에 환경변수로 전달됩니다. DB 요금이 따로 나갑니다.
      </p>

      <div className="cost-field">
        <label htmlFor="db-question-policy">나중에 삭제할 때 DB는 어떻게 할까요?</label>
        <select id="db-question-policy" value={policy} onChange={(e) => setPolicy(e.target.value)} disabled={busy}>
          {DB_POLICIES.map((value) => <option key={value} value={value}>{dbPolicyLabel(value)}</option>)}
        </select>
        <p className="muted small" style={{ margin: 0 }}>{dbPolicyHelp(policy)}</p>
      </div>

      <DbCostLines estimate={estimate} />

      {error && <div className="notice err" role="alert">{error}</div>}
      <div className="row db-actions" style={{ marginTop: 12 }}>
        <button className="primary" onClick={() => answer('create')} disabled={busy}>DB 만들기</button>
        <button onClick={() => answer('none')} disabled={busy}>DB 없이 계속</button>
        <button onClick={() => answer('cancel')} disabled={busy}>취소</button>
      </div>
      <p className="muted small" style={{ margin: '8px 0 0' }}>[DB 없이 계속]은 DB 연결 없이 배포합니다(앱이 DB를 못 찾아 실패할 수 있어요). [취소]는 DB를 만들지 않고 배포를 멈춥니다.</p>
    </section>
  )
}
