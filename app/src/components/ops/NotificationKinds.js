import { StyleSheet, View } from 'react-native'
import { Text } from '../Text'
import SettingTile from '../SettingTile'
import { NOTIFICATION_KIND_LABEL, NOTIFICATION_KINDS } from '../../ops/constants'
import { KIND_HINT } from '../../ops/notificationSettings'
import { NOTIFY_KINDS_HELP } from '../../helpTopics'
import { spacing, useColors } from '../../theme'
import HelpButton from '../common/HelpButton'

// 받을 알림 종류 - 알림 종류(`NOTIFICATION_KINDS`) 전부를 2열 타일로 놓고, 종류별 설명과 "끈 종류" 안내는 제목 옆 "?" 팝업에 있다 (스크린리더에는 항상 hint 로 읽힌다)
export default function NotificationKinds({ kinds, busy, onToggle }) {
  const colors = useColors()
  return (
    <View style={styles.wrap}>
      <View style={styles.head}>
        <Text accessibilityRole="header" style={[styles.heading, { color: colors.text }]}>받을 알림</Text>
        <HelpButton {...NOTIFY_KINDS_HELP} />
      </View>
      <View style={styles.grid}>
        {NOTIFICATION_KINDS.map((kind) => (
          <View key={kind} style={styles.cell}>
            <SettingTile
              title={NOTIFICATION_KIND_LABEL[kind]}
              value={kinds.includes(kind)}
              busy={busy}
              accessibilityLabel={`${NOTIFICATION_KIND_LABEL[kind]} 알림`}
              accessibilityHint={KIND_HINT[kind]}
              onToggle={() => onToggle(kind)}
            />
          </View>
        ))}
      </View>
    </View>
  )
}

const styles = StyleSheet.create({
  wrap: { gap: spacing.sm },
  head: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.sm },
  heading: { flexShrink: 1, fontSize: 15, fontWeight: '700', lineHeight: 21 },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  cell: { flexBasis: '48%', flexGrow: 1 },
})
