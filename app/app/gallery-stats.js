import { useCallback, useEffect, useRef, useState } from 'react'
import { ActivityIndicator, Pressable, RefreshControl, StyleSheet, View } from 'react-native'
import { Stack, useRouter } from 'expo-router'
import { Text } from '../src/components/Text'
import FitScreen from '../src/components/FitScreen'
import { Button, Card, Notice } from '../src/components/ui'
import { galleryApi } from '../src/gallery/api'
import { errorText, listingPath, readStats, statsRowText, statsTotalText } from '../src/gallery/logic'
import { radius, spacing, useColors, wrapAnywhere } from '../src/theme'

// 내 정보 > 갤러리 통계 - 합계 한 줄과 내 글별 좋아요·접속·의견 수 (숨김 글도 `숨김됨`). 웹 `/me/gallery-stats` 와 같다
export default function GalleryStatsScreen() {
  const colors = useColors()
  const router = useRouter()
  const [stats, setStats] = useState(null)
  const [error, setError] = useState('')
  const [pulling, setPulling] = useState(false)
  const alive = useRef(true)
  const seq = useRef(0)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 통계를 받는다 - 늦게 온 응답은 버린다
  const load = useCallback(async () => {
    const id = ++seq.current
    setError('')
    try {
      const data = await galleryApi.stats()
      if (alive.current && id === seq.current) setStats(readStats(data))
    } catch (e) {
      if (alive.current && id === seq.current) setError(errorText(e))
    }
  }, [])

  useEffect(() => { load() }, [load])

  // 끌어당겨 새로고침
  const onPull = async () => {
    setPulling(true)
    try {
      await load()
    } finally {
      if (alive.current) setPulling(false)
    }
  }

  return (
    <FitScreen testID="gallery-stats-screen" refreshControl={<RefreshControl refreshing={pulling} onRefresh={onPull} tintColor={colors.accent} colors={[colors.accent]} />}>
      <Stack.Screen options={{ title: '갤러리 통계' }} />
      {!stats && !error && <ActivityIndicator accessibilityLabel="불러오는 중" size="large" color={colors.accent} />}
      {!stats && !!error && (
        <View style={styles.gap}>
          <Notice>{error}</Notice>
          <Button label="다시 시도" onPress={() => { load() }} />
        </View>
      )}
      {!!stats && (
        <>
          <Card><Text style={[styles.total, wrapAnywhere, { color: colors.text }]}>{statsTotalText(stats.total)}</Text></Card>
          {stats.items.length === 0 && <Text style={[styles.empty, { color: colors.muted }]}>아직 공개한 서비스가 없습니다. 배포 상세에서 공개할 수 있습니다.</Text>}
          {stats.items.map((item) => (
            <Pressable
              key={item.g_l_id}
              accessibilityRole="button"
              accessibilityLabel={`${item.title} 상세 보기`}
              onPress={() => router.push(listingPath(item))}
              style={({ pressed }) => [styles.row, { backgroundColor: colors.surface, borderColor: colors.border, opacity: pressed ? 0.7 : 1 }]}
            >
              <Text style={[styles.title, wrapAnywhere, { color: colors.text }]}>{item.title}</Text>
              <View style={styles.meta}>
                <Text style={[styles.metaText, wrapAnywhere, { color: colors.muted }]}>{statsRowText(item)}</Text>
                {item.hidden === true && <Text style={[styles.badge, { color: colors.warn, borderColor: colors.warn }]}>숨김됨</Text>}
              </View>
            </Pressable>
          ))}
        </>
      )}
    </FitScreen>
  )
}

const styles = StyleSheet.create({
  gap: { gap: spacing.md },
  total: { fontSize: 16, lineHeight: 22, fontWeight: '700' },
  empty: { fontSize: 15, textAlign: 'center', paddingVertical: spacing.xl },
  row: { borderWidth: 1, borderRadius: radius.md, padding: spacing.lg, gap: spacing.sm, minHeight: 44 },
  title: { fontSize: 16, fontWeight: '700', lineHeight: 22 },
  meta: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: spacing.sm },
  metaText: { fontSize: 13, lineHeight: 19 },
  badge: { fontSize: 12, fontWeight: '700', borderWidth: 1, borderRadius: radius.pill, paddingHorizontal: spacing.sm, paddingVertical: 2 },
})
