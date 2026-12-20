import { useEffect, useRef } from 'react'
import { Pressable, ScrollView, StyleSheet, View } from 'react-native'
import { Text } from '../Text'
import { Button } from '../ui'
import { radius, spacing, useColors, wrapAnywhere } from '../../theme'
import HelpButton from '../common/HelpButton'

// 화면 설명 - 도움말(?)에 들어가는 글. 웹과 같은 문장을 그대로 옮겼다
export const SCREEN_HELP = [
  '블록 하나에 AWS 계정 하나와 GitHub 하나를 묶어 연결합니다. 한 번 연결해 두면 그 블록으로 몇 개든 배포할 수 있어 보통 블록 하나면 충분합니다. 다른 AWS 계정에도 배포할 때만 블록을 추가하세요.',
  '블록이 둘 이상이면 위의 탭으로 블록을 넘겨 봅니다. 탭의 점(●)은 새 배포에서 미리 골라지는 블록입니다.',
]
// 블록이 하나도 없을 때만 덧붙는 설명
export const EMPTY_HELP = '아직 블록이 없습니다 — 아래 [＋ 블록 추가]로 시작하세요. 배포하려면 AWS 계정 연결이 필요하고, GitHub 연결은 private 레포를 쓸 때 필요합니다.'

// 블록 탭 줄 - 블록이 둘 이상이면 가로로 밀어 보는 탭들 + 끝의 ＋ 추가 + 도움말(?), 아니면 [＋ 블록 추가]와 도움말만 있다
// 선택한 탭(selectedId)은 새 배포에 쓰는 블록(pickedId)과 따로다 - 후자는 탭의 점(●)과 접근성 이름으로 알린다
// 작업 중(busy)에는 탭을 넘길 수 없다 - 결과(안내 창·오류)가 일을 시작한 카드에서 보이게
export default function BlockTabs({ blocks, selectedId, pickedId, busy, onSelect, onAdd }) {
  const colors = useColors()
  const scrollRef = useRef(null)
  // 탭마다 가로 위치 - 선택이 바뀌면(새 블록 추가 포함) 그 탭이 보이게 밀어 준다. 아직 배치 전이면 배치되는 순간에 민다
  const tabX = useRef({})
  const wanted = useRef(null)

  // 그 탭이 보이는 곳으로 가로 스크롤
  const reveal = (c_id) => {
    const x = tabX.current[c_id]
    if (x == null) return false
    scrollRef.current?.scrollTo?.({ x: Math.max(0, x - spacing.lg), animated: true })
    return true
  }

  useEffect(() => {
    wanted.current = selectedId
    if (reveal(selectedId)) wanted.current = null
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId])

  // 탭이 배치되면 위치를 적어 두고, 기다리던 탭이면 바로 민다
  const onTabLayout = (c_id, e) => {
    tabX.current[c_id] = e.nativeEvent.layout.x
    if (wanted.current === c_id && reveal(c_id)) wanted.current = null
  }

  if (blocks.length < 2) {
    return (
      <View style={styles.row}>
        <View style={styles.grow}>
          <Button
            label="＋ 블록 추가"
            variant={blocks.length === 0 ? 'primary' : 'default'}
            disabled={busy}
            onPress={onAdd}
          />
        </View>
        <HelpButton topic="계정 연결 화면" title="계정 연결 안내" lines={blocks.length === 0 ? [...SCREEN_HELP, EMPTY_HELP] : SCREEN_HELP} />
      </View>
    )
  }

  return (
    <View style={styles.row}>
      <ScrollView
        ref={scrollRef}
        testID="block-tabs"
        horizontal
        showsHorizontalScrollIndicator={false}
        accessibilityRole="tablist"
        style={styles.grow}
        contentContainerStyle={styles.tabs}
        keyboardShouldPersistTaps="handled"
      >
        {blocks.map((block) => {
          const selected = block.c_id === selectedId
          const picked = block.c_id === pickedId
          return (
            <Pressable
              key={block.c_id}
              testID={`block-tab-${block.c_id}`}
              accessibilityRole="tab"
              accessibilityLabel={picked ? `${block.label}, 새 배포용으로 선택됨` : block.label}
              accessibilityState={{ selected, disabled: !!busy }}
              disabled={busy}
              onPress={() => onSelect(block.c_id)}
              onLayout={(e) => onTabLayout(block.c_id, e)}
              style={[
                styles.tab,
                { borderColor: selected ? colors.accent : colors.border, backgroundColor: selected ? colors.infoBg : colors.surface },
              ]}
            >
              {picked && <View testID={`block-tab-picked-${block.c_id}`} style={[styles.dot, { backgroundColor: colors.accent }]} />}
              <Text style={[styles.tabText, wrapAnywhere, { color: colors.text, fontWeight: selected ? '700' : '500' }]}>{block.label}</Text>
            </Pressable>
          )
        })}
      </ScrollView>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="＋ 블록 추가"
        accessibilityState={{ disabled: !!busy }}
        disabled={busy}
        onPress={onAdd}
        style={[styles.add, { borderColor: colors.border, opacity: busy ? 0.5 : 1 }]}
      >
        <Text style={[styles.addText, { color: colors.text }]}>＋</Text>
      </Pressable>
      <HelpButton topic="계정 연결 화면" title="계정 연결 안내" lines={SCREEN_HELP} />
    </View>
  )
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  grow: { flex: 1 },
  tabs: { gap: spacing.sm, alignItems: 'center', paddingRight: spacing.sm },
  tab: { minHeight: 44, maxWidth: 220, flexDirection: 'row', alignItems: 'center', gap: spacing.xs, paddingHorizontal: spacing.md, borderWidth: 1, borderRadius: radius.pill },
  tabText: { fontSize: 14, lineHeight: 18, flexShrink: 1 },
  dot: { width: 8, height: 8, borderRadius: 4 },
  add: { width: 44, height: 44, borderWidth: 1, borderRadius: radius.pill, alignItems: 'center', justifyContent: 'center' },
  addText: { fontSize: 20, fontWeight: '700', lineHeight: 24 },
})
