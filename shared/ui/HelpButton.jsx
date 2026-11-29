import { useRef } from 'react'

import { helpCloseLabel, helpLabel, helpLines } from './helpLogic.js'

// 둥근 "?" 도움말 버튼 - 누르면 작은 <dialog> 팝업에 설명을 보인다 (Esc·[닫기]·배경 클릭으로 닫힘, 닫으면 초점이 버튼으로 돌아온다)
// 접근성 이름은 "도움말: <topic>", 폰 폭에서 눌림 영역은 40px 이상 (styles.css 의 .help-btn). 글은 각 기능의 helpTopics.js (topics)
// extra: 항목의 extraLines 도 보임 · lines: 화면 값에 따라 달라지는 문단을 직접 줄 때 · label: 버튼 앞에 보이는 짧은 이름
export default function HelpButton({ topics, topicKey, extra = false, lines = null, label = '' }) {
  const dialog = useRef(null)
  const entry = topics[topicKey]
  const shown = lines || helpLines(topics, topicKey, extra)

  const button = <button type="button" className="help-btn" aria-label={helpLabel(topics, topicKey)} onClick={() => dialog.current?.showModal()}>?</button>
  const popup = (
    <dialog ref={dialog} className="help-dialog" aria-label={entry.title} onClick={(e) => { if (e.target === dialog.current) dialog.current.close() }}>
      <div className="modal-head">
        <h2>{entry.title}</h2>
        <button type="button" className="modal-close" aria-label={helpCloseLabel(topics, topicKey)} onClick={() => dialog.current?.close()}>닫기</button>
      </div>
      {shown.map((line) => <p key={line}>{line}</p>)}
    </dialog>
  )

  if (!label) return <>{button}{popup}</>
  return <span className="help-with-label"><span className="muted small">{label}</span>{button}{popup}</span>
}
