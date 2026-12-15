import { useState } from 'react'
import { FlatList, Pressable, StyleSheet, TextInput, View } from 'react-native'
import { useSafeAreaInsets } from 'react-native-safe-area-context'
import { Text } from '../Text'
import { filterCatalog } from '../../errorCatalog/logic'
import { radius, spacing, useColors, wrapAnywhere } from '../../theme'

// 오류 한 건 - 요약을 누르면 원인과 조치가 펼쳐진다 (펼침 안내는 accessibilityHint 에도 있다)
function CatalogItem({ item }) {
  const colors = useColors()
  const [open, setOpen] = useState(false)
  return (
    <View testID={`error-item-${item.id}`} style={[styles.card, { backgroundColor: colors.surface, borderColor: colors.border }]}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={item.summary}
        accessibilityHint={open ? '누르면 원인과 조치를 접습니다' : '누르면 원인과 조치가 펼쳐집니다'}
        accessibilityState={{ expanded: open }}
        onPress={() => setOpen((v) => !v)}
        style={styles.summary}
      >
        <Text style={[styles.summaryText, wrapAnywhere, { color: colors.text }]}>{open ? '▾ ' : '▸ '}{item.summary}</Text>
      </Pressable>
      {open && (
        <View style={styles.body}>
          <Text style={[styles.cause, wrapAnywhere, { color: colors.text }]}>{item.cause}</Text>
          {(item.actions || []).map((action, index) => (
            <Text key={index} style={[styles.action, wrapAnywhere, { color: colors.text }]}>{`${index + 1}. ${action}`}</Text>
          ))}
        </View>
      )}
    </View>
  )
}

// 배포 오류 모음 - 검색 입력 하나와 목록 (목록은 자기 안에서 스크롤한다)
export default function ErrorCatalog({ items }) {
  const colors = useColors()
  const insets = useSafeAreaInsets()
  const [query, setQuery] = useState('')
  const shown = filterCatalog(items, query)
  const emptyText = items.length === 0 ? '등록된 오류가 아직 없습니다.' : '검색어에 맞는 오류가 없습니다.'
  return (
    <FlatList
      testID="error-catalog-list"
      data={shown}
      keyExtractor={(item) => item.id}
      renderItem={({ item }) => <CatalogItem item={item} />}
      keyboardShouldPersistTaps="handled"
      ListHeaderComponent={(
        <View style={styles.header}>
          <Text style={[styles.intro, { color: colors.muted }]}>배포 중에 만날 수 있는 오류와 원인·조치입니다. 항목을 누르면 펼쳐집니다.</Text>
          <TextInput
            value={query}
            onChangeText={setQuery}
            placeholder="오류 문구·원인·조치 검색"
            placeholderTextColor={colors.muted}
            accessibilityLabel="오류 검색"
            autoCorrect={false}
            style={[styles.input, { color: colors.text, borderColor: colors.border, backgroundColor: colors.surface }]}
          />
        </View>
      )}
      ListEmptyComponent={<Text style={[styles.empty, { color: colors.muted }]}>{emptyText}</Text>}
      contentContainerStyle={[styles.content, { paddingBottom: spacing.xl * 2 + insets.bottom }]}
      style={{ backgroundColor: colors.bg }}
    />
  )
}

const styles = StyleSheet.create({
  content: { padding: spacing.lg, gap: spacing.md },
  header: { gap: spacing.md },
  intro: { fontSize: 14, lineHeight: 20 },
  input: { minHeight: 44, borderWidth: 1, borderRadius: radius.md, paddingHorizontal: spacing.md, fontSize: 15 },
  card: { borderWidth: 1, borderRadius: radius.md, paddingHorizontal: spacing.lg },
  summary: { minHeight: 44, justifyContent: 'center', paddingVertical: spacing.sm },
  summaryText: { fontSize: 15, fontWeight: '600', lineHeight: 21 },
  body: { gap: spacing.sm, paddingBottom: spacing.md },
  cause: { fontSize: 14, lineHeight: 20 },
  action: { fontSize: 14, lineHeight: 20 },
  empty: { fontSize: 15, textAlign: 'center', paddingVertical: spacing.xl },
})
