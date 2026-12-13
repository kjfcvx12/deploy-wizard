import { useState } from 'react'
import { StyleSheet, View } from 'react-native'
import { Text } from '../Text'
import { Button } from '../ui'
import FeedbackForm from './FeedbackForm'
import { canHideFeedback, canReplyFeedback, canReportFeedback, kindLabel } from '../../gallery/logic'
import { formatTime } from '../../ops/format'
import { radius, spacing, useColors, wrapAnywhere } from '../../theme'

// 작은 알약 글 - 종류·내 의견·숨겨진 의견 표시
function Pill({ children, tone = 'plain' }) {
  const colors = useColors()
  const bg = tone === 'warn' ? colors.warnBg : colors.surface2
  const fg = tone === 'warn' ? colors.warn : colors.muted
  return (
    <View style={[styles.pill, { backgroundColor: bg }]}>
      <Text style={[styles.pillText, { color: fg }]}>{children}</Text>
    </View>
  )
}

// 의견 한 줄과 그 아래 답글 - 본문은 글자 그대로만 그린다(링크·HTML 없음). 숨겨진 의견은 흐리게 "숨겨진 의견"
// 답글(isTop=false)에는 [답글]이 없고, 버튼은 요청 중(busy)에 모두 막힌다
export default function FeedbackItem({ item, detail, signedIn, isTop, busy, onReport, onHide, onReply }) {
  const colors = useColors()
  const [replying, setReplying] = useState(false)
  const time = formatTime(item.created_at)
  const replies = Array.isArray(item.replies) ? item.replies : []
  const canReply = canReplyFeedback(item, detail, isTop, signedIn)
  const canHide = canHideFeedback(item, detail, signedIn)
  const canReport = canReportFeedback(item, signedIn)

  return (
    <View testID={`feedback-${item.f_id}`} style={styles.item}>
      <View style={[styles.main, item.hidden && styles.dim]}>
        <View style={styles.head}>
          <Text style={[styles.author, wrapAnywhere, { color: colors.text }]}>{item.author_label}</Text>
          <Pill>{kindLabel(item.kind)}</Pill>
          {item.mine && <Text style={[styles.meta, { color: colors.muted }]}>내 의견</Text>}
          {item.hidden && <Pill tone="warn">숨겨진 의견</Pill>}
          {!!time && <Text style={[styles.meta, { color: colors.muted }]}>{time}</Text>}
        </View>
        <Text selectable style={[styles.body, wrapAnywhere, { color: colors.text }]}>{item.body}</Text>
      </View>
      {(canReply || canHide || canReport) && (
        <View style={styles.actions}>
          {canReply && <Button label="답글" accessibilityLabel={`${item.author_label} 의견에 답글`} onPress={() => setReplying((open) => !open)} disabled={busy} style={styles.action} />}
          {canHide && <Button label="숨기기" accessibilityLabel={`${item.author_label} 의견 숨기기`} onPress={() => onHide(item)} disabled={busy} style={styles.action} />}
          {canReport && <Button label="신고" accessibilityLabel={`${item.author_label} 의견 신고`} onPress={() => onReport(item)} disabled={busy} style={styles.action} />}
        </View>
      )}
      {replying && (
        <FeedbackForm
          idPrefix={`reply-${item.f_id}`}
          fixedKind="comment"
          submitLabel="답글 남기기"
          onSubmit={async ({ kind, body }) => {
            await onReply(item, { kind, body })
            setReplying(false)
          }}
          onCancel={() => setReplying(false)}
        />
      )}
      {replies.length > 0 && (
        <View style={[styles.replies, { borderLeftColor: colors.border }]}>
          {replies.map((reply) => (
            <FeedbackItem
              key={reply.f_id}
              item={reply}
              detail={detail}
              signedIn={signedIn}
              isTop={false}
              busy={busy}
              onReport={onReport}
              onHide={onHide}
              onReply={onReply}
            />
          ))}
        </View>
      )}
    </View>
  )
}

const styles = StyleSheet.create({
  item: { gap: spacing.sm },
  main: { gap: spacing.xs },
  dim: { opacity: 0.55 },
  head: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: spacing.sm },
  author: { fontSize: 14, fontWeight: '700' },
  meta: { fontSize: 12 },
  body: { fontSize: 15, lineHeight: 22 },
  pill: { paddingHorizontal: spacing.sm, paddingVertical: 2, borderRadius: radius.pill },
  pillText: { fontSize: 12, fontWeight: '700' },
  actions: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  action: { minWidth: 64 },
  replies: { marginLeft: spacing.md, paddingLeft: spacing.md, borderLeftWidth: 2, gap: spacing.md },
})
