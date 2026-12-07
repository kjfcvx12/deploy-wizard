import { useId } from 'react'

import { DB_POLICIES, dbPolicyHelp, dbPolicyLabel } from './databaseLogic.js'

// 분석 화면의 "데이터베이스" 영역 - 분석이 찾은 DB 한 줄, 만들지 고르기(ask 는 배포 뒤 입력 대기에서 묻는다), 삭제할 때 방식(DB 만들기를 골랐을 때만 - ask 는 그때 물어본다)
// value = { mode: 'ask'|'create'|'none', policy }. 금액은 바로 아래 비용 영역의 "데이터베이스 비용"에 나온다
export default function DatabaseOption({ line, creatable, value, onChange, disabled }) {
  const uid = useId()
  if (!line) return null

  return (
    <div className="advice-block db-option">
      <h3>데이터베이스</h3>
      <p style={{ margin: '0 0 8px', overflowWrap: 'anywhere' }}>{line}</p>
      {creatable && (
        <>
          <div className="cost-field">
            <label htmlFor={`${uid}-mode`}>DB를 만들까요?</label>
            <select id={`${uid}-mode`} value={value.mode} disabled={disabled} onChange={(e) => onChange({ ...value, mode: e.target.value })}>
              <option value="ask">배포 중에 물어보기 (기본)</option>
              <option value="create">DB 만들기</option>
              <option value="none">DB 없이 배포</option>
            </select>
          </div>
          {value.mode === 'create' && (
            <div className="cost-field" style={{ marginTop: 8 }}>
              <label htmlFor={`${uid}-policy`}>나중에 삭제할 때 DB는</label>
              <select id={`${uid}-policy`} value={value.policy} disabled={disabled} onChange={(e) => onChange({ ...value, policy: e.target.value })}>
                {DB_POLICIES.map((policy) => <option key={policy} value={policy}>{dbPolicyLabel(policy)}</option>)}
              </select>
              <p className="muted small" style={{ margin: 0 }}>{dbPolicyHelp(value.policy)}</p>
            </div>
          )}
        </>
      )}
    </div>
  )
}
