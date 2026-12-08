import { useId } from 'react'

import { fullstackAppsLine, fullstackChoiceLabel, fullstackRewriteText } from './fullstackLogic.js'

// 분석 화면의 "화면 + API" 영역 - 함께 배포할 수 있으면 바꿀 곳을 보여 주고 둘 중 하나를 고른다. 못 하면 이유 한 줄만
// 레포에서 온 글(경로·주소·변수 이름·경고)은 글자 그대로만 그린다
export default function FullstackOption({ summary, value, onChange, disabled }) {
  const uid = useId()
  if (!summary) return null

  const rewrites = summary.rewrites || []
  const buildVars = summary.build_vars || []
  const warnings = summary.warnings || []

  return (
    <div className="advice-block fs-option">
      <h3 id={`${uid}-title`}>화면 + API</h3>

      {!summary.available ? <p>{summary.reason}</p> : (
        <>
          <p>{fullstackAppsLine(summary)}</p>

          {rewrites.length > 0 && (
            <>
              <p>바꿀 곳 {rewrites.length}곳</p>
              <ul className="fs-list">
                {rewrites.map((rule, i) => <li key={i}><code>{fullstackRewriteText(rule)}</code></li>)}
              </ul>
            </>
          )}

          {buildVars.length > 0 && (
            <>
              <p>/api 를 넣는 빌드 변수</p>
              <ul className="fs-list">{buildVars.map((name, i) => <li key={i}><code>{name}</code></li>)}</ul>
            </>
          )}

          {warnings.length > 0 && <ul className="fs-list fs-warnings">{warnings.map((warning, i) => <li key={i}>{warning}</li>)}</ul>}

          <div role="radiogroup" aria-labelledby={`${uid}-title`}>
            {['fullstack', 'single'].map((mode) => (
              <label key={mode} className="db-policy-option">
                <input type="radio" name={`${uid}-mode`} value={mode} checked={value === mode} disabled={disabled} onChange={() => onChange(mode)} />
                <span>{fullstackChoiceLabel(summary, mode)}</span>
              </label>
            ))}
          </div>
        </>
      )}
    </div>
  )
}
