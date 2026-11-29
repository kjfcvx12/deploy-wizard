import { useRef } from 'react'

import { helpCloseLabel, helpLabel, helpLines, HELP_TOPICS } from './helpTopics.js'

// 둥근 "?" 도움말 버튼 - 누르면 작은 <dialog> 팝업에 설명을 보인다 (Esc·[닫기]·배경 클릭으로 닫힘, 닫으면 초점이 버튼으로 돌아온다)
// 접근성 이름은 "도움말: <topic>", 폰 폭에서 눌림 영역은 40px 이상 (styles.css 의 .help-btn). 글은 helpTopics.js
export default function HelpButton({ topicKey, empty = false }) {
  const dialog = useRef(null)
  const entry = HELP_TOPICS[topicKey]

  return (
    <>
      <button type="button" className="help-btn" aria-label={helpLabel(topicKey)} onClick={() => dialog.current?.showModal()}>?</button>
      <dialog ref={dialog} className="help-dialog" aria-label={entry.title} onClick={(e) => { if (e.target === dialog.current) dialog.current.close() }}>
        <div className="modal-head">
          <h2>{entry.title}</h2>
          <button type="button" className="modal-close" aria-label={helpCloseLabel(topicKey)} onClick={() => dialog.current?.close()}>닫기</button>
        </div>
        {helpLines(topicKey, empty).map((line) => <p key={line}>{line}</p>)}
      </dialog>
    </>
  )
}
