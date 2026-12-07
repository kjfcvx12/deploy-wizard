import { useState } from 'react'

import { DB_POLICIES, dbDeleteChoice, dbDropConfirmOk, dbHasLive, dbPolicyHelp, dbPolicyLabel } from './databaseLogic.js'

// 삭제 확인 창 - DB 가 있으면 DB 를 어떻게 할지 세 가지 중에서 고른다. drop 은 레포 이름을 똑같이 쳐야 열린다
// onDelete(policy) - 지울 DB 가 없으면 policy 는 null
export default function DeleteDialog({ dialogRef, deploy, name, busy, onDelete }) {
  const hasLive = dbHasLive(deploy.database)
  const [picked, setPicked] = useState(null)
  const [typed, setTyped] = useState('')
  const policy = picked ?? dbDeleteChoice(deploy.database)
  const dropBlocked = hasLive && policy === 'drop' && !dbDropConfirmOk(typed, name)

  const close = () => {
    setTyped('')
    dialogRef.current?.close()
  }

  return (
    <dialog ref={dialogRef} onClose={() => setTyped('')}>
      <h2 style={{ marginTop: 0 }}>이 배포를 삭제할까요?</h2>
      <p>AWS에 만든 ECS 서비스와 ECR 이미지가 함께 지워져 이 배포의 요금이 모두 멈춥니다. 되돌릴 수 없습니다.</p>

      {hasLive && (
        <fieldset className="db-delete">
          <legend>데이터베이스는 어떻게 할까요?</legend>
          {DB_POLICIES.map((value) => (
            <label key={value} className="db-policy-option">
              <input type="radio" name="db-policy" value={value} checked={policy === value} onChange={() => setPicked(value)} />
              <span>
                <strong>{dbPolicyLabel(value)}</strong>
                <span className="muted small db-policy-help">{dbPolicyHelp(value)}</span>
              </span>
            </label>
          ))}
          {policy === 'drop' && (
            <div className="notice err">
              <label htmlFor="db-drop-confirm">DB와 데이터가 영구 삭제됩니다. 계속하려면 <code>{name}</code> 을(를) 그대로 입력하세요.</label>
              <input id="db-drop-confirm" type="text" autoComplete="off" spellCheck={false} value={typed} onChange={(e) => setTyped(e.target.value)} />
            </div>
          )}
        </fieldset>
      )}

      <div className="row" style={{ justifyContent: 'flex-end' }}>
        <button autoFocus onClick={close}>그대로 두기</button>
        <button className="danger" disabled={busy || dropBlocked} onClick={() => { setTyped(''); onDelete(hasLive ? policy : null) }}>삭제</button>
      </div>
    </dialog>
  )
}
