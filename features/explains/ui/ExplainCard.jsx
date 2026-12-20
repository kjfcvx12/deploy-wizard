import { failedStepTitle } from '@features/deploys/ui/constants.js'
import HelpButton from '@shared/ui/HelpButton.jsx'

import { HELP_TOPICS } from './helpTopics.js'

// 실패 해설 + 선택지 (M5)
// 묻는 방식은 열린 질문이 아니라 버튼 두세 개 (기획서 03장)
const SOURCE_LABEL = { rule: '알려진 에러', llm: 'AI 해설', none: '' }

export default function ExplainCard({ explain, errorStep, errorMsg, hasResources, busy, onRedeploy, onCleanup }) {
  return (
    <section className="card explain">
      <div className="row spread">
        <h2>{explain?.summary || failedStepTitle(errorStep)}</h2>
        {explain && SOURCE_LABEL[explain.source] && (
          <span className="badge">{SOURCE_LABEL[explain.source]}{explain.cached ? ' (캐시)' : ''}</span>
        )}
      </div>

      {explain?.cause && <p style={{ margin: '0 0 4px' }}>{explain.cause}</p>}

      {explain?.actions?.length > 0 && (
        <ol>
          {explain.actions.map((action) => <li key={action}>{action}</li>)}
        </ol>
      )}

      {errorMsg && <div className="explain-raw">{errorMsg}</div>}

      <div className="row" style={{ marginTop: 16 }}>
        <button className="primary" onClick={onRedeploy} disabled={busy}>다시 배포</button>
        {/* 아직 AWS 에 아무것도 안 만든 실패(클론·판별·빌드 단계)도 기록을 지울 수 있어야 한다 */}
        <button className="danger" onClick={onCleanup} disabled={busy}>{hasResources ? '만들어진 리소스 정리' : '이 기록 삭제'}</button>
        <HelpButton topics={HELP_TOPICS} topicKey="noChoice" />
      </div>
    </section>
  )
}
