import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { useAuth } from './AuthProvider.jsx'
import DeleteAccountCard from './DeleteAccountCard.jsx'
import MeGuard from './MeGuard.jsx'
import { dbLeftoverItems, dbLeftoverText } from '@features/deploys/ui/databaseLogic.js'
import { deleteResultView } from './authLogic.js'

const ECR_GUIDE_TEXT = 'AWS 콘솔의 ECR 에서 직접 지워 주세요. 요금이 나갈 수 있습니다.'

// 내 정보 > 계정 삭제 (/me/delete) - 삭제가 끝나면 이 화면이 결과를 보이고, 결과가 그려진 뒤에야 이 브라우저의 세션·저장값을 지운다
export default function MeDeletePage() {
  const { forgetAfterDelete } = useAuth()
  const navigate = useNavigate()
  // 삭제 결과 - { message, leftovers, dbLeftovers } (세션이 지워져도 남는다)
  const [deleted, setDeleted] = useState(null)

  // 결과 화면이 그려진 뒤에 지운다
  useEffect(() => {
    if (deleted) forgetAfterDelete()
  }, [deleted, forgetAfterDelete])

  return (
    <MeGuard path="/me/delete" ended={deleted !== null}>
      {deleted ? (
        <section className="card me-result">
          <h1 className="page-title">계정 삭제 완료</h1>
          <p>{deleted.message}</p>
          {deleted.leftovers.length > 0 && (
            <>
              <ul className="me-leftovers">
                {deleted.leftovers.map((name) => <li key={name}><code>{name}</code></li>)}
              </ul>
              <div className="notice warn" role="alert">{ECR_GUIDE_TEXT}</div>
            </>
          )}
          {deleted.dbLeftovers.length > 0 && (
            <>
              <p><strong>남아 있는 DB 자원</strong></p>
              <ul className="me-leftovers">
                {deleted.dbLeftovers.map((line) => <li key={line}><code>{line}</code></li>)}
              </ul>
              <div className="notice warn" role="alert">{dbLeftoverText(deleted.dbLeftovers)}</div>
            </>
          )}
          <div className="row" style={{ marginTop: 16 }}>
            <button className="primary" onClick={() => navigate('/', { replace: true })}>처음으로</button>
          </div>
        </section>
      ) : (
        <DeleteAccountCard onDeleted={(response) => setDeleted({ ...deleteResultView(response), dbLeftovers: dbLeftoverItems(response?.leftover_database_resources) })} />
      )}
    </MeGuard>
  )
}
