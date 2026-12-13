import { useState } from 'react'

import { formatTime } from '@shared/ui/time.js'

import FeedbackForm from './FeedbackForm.jsx'
import { canHideFeedback, canReplyFeedback, canReportFeedback, kindLabel } from './logic.js'

// 의견 한 줄과 그 아래 답글 - 본문은 글자 그대로만 그린다(링크·HTML 없음). 숨겨진 의견은 흐리게 "숨겨진 의견"
// 답글(isTop=false)에는 [답글]이 없고, 버튼은 요청 중(busy)에 모두 막힌다
export default function FeedbackItem({ item, detail, signedIn, isTop, busy, onReport, onHide, onReply }) {
  const [replying, setReplying] = useState(false)
  const time = formatTime(item.created_at)
  const replies = Array.isArray(item.replies) ? item.replies : []

  return (
    <li className={`fb-item${item.hidden ? ' hidden' : ''}`}>
      <div className="fb-head">
        <span className="fb-author">{item.author_label}</span>
        <span className="badge">{kindLabel(item.kind)}</span>
        {item.mine && <span className="muted small">내 의견</span>}
        {item.hidden && <span className="badge exp">숨겨진 의견</span>}
        {time && <time className="muted small" dateTime={item.created_at}>{time}</time>}
      </div>
      <p className="fb-body">{item.body}</p>
      <div className="row fb-actions">
        {canReplyFeedback(item, detail, isTop, signedIn) && <button type="button" onClick={() => setReplying((open) => !open)} disabled={busy} aria-expanded={replying}>답글</button>}
        {canHideFeedback(item, detail, signedIn) && <button type="button" onClick={() => onHide(item)} disabled={busy}>숨기기</button>}
        {canReportFeedback(item, signedIn) && <button type="button" onClick={() => onReport(item)} disabled={busy}>신고</button>}
      </div>
      {replying && (
        <FeedbackForm
          idPrefix={`reply-${item.f_id}`} fixedKind="comment" submitLabel="답글 남기기"
          onSubmit={async ({ kind, body }) => {
            await onReply(item, { kind, body })
            setReplying(false)
          }}
          onCancel={() => setReplying(false)}
        />
      )}
      {replies.length > 0 && (
        <ul className="fb-replies">
          {replies.map((reply) => (
            <FeedbackItem
              key={reply.f_id} item={reply} detail={detail} signedIn={signedIn} isTop={false} busy={busy}
              onReport={onReport} onHide={onHide} onReply={onReply}
            />
          ))}
        </ul>
      )}
    </li>
  )
}
