import { useCallback, useEffect, useRef, useState } from 'react'
import { ActivityIndicator, FlatList, Pressable, RefreshControl, StyleSheet, TextInput, View } from 'react-native'
import { Text } from '../../src/components/Text'
import { useSafeAreaInsets } from 'react-native-safe-area-context'
import { Stack, useRouter } from 'expo-router'
import HelpButton from '../../src/components/common/HelpButton'
import ScreenshotImage from '../../src/components/gallery/ScreenshotImage'
import StateBadge from '../../src/components/gallery/StateBadge'
import { useAuth } from '../../src/auth/AuthProvider'
import { Button, Notice } from '../../src/components/ui'
import { galleryApi } from '../../src/gallery/api'
import { DEFAULT_SORT, SEARCH_DEBOUNCE_MS, SEARCH_MAX, SORTS, applyLikeResult, authorText, canLike, canLoadMore, canOpen, clipSearch, emptyListText, errorText, feedbackCountText, likeCountText, likeErrorText, listingPath, mergeCards, nextPage, optimisticLike, publishedText, replaceCard, viewCountText } from '../../src/gallery/logic'
import { openListing } from '../../src/gallery/open'
import { GALLERY_LIST_HELP } from '../../src/helpTopics'
import { radius, spacing, useColors, wrapAnywhere } from '../../src/theme'

const OPEN_FAILED_TEXT = '주소를 열 수 없습니다'

// 카드 한 장 - 위쪽(제목·소개·상태·언어·의견 수)을 누르면 상세, [열기]는 운영 중이고 https 주소가 있을 때만 (따로 눌린다)
function GalleryCard({ card, signedIn, onPress, onOpen, onLike }) {
  const colors = useColors()
  return (
    <View testID={`gallery-card-${card.g_l_id}`} style={[styles.card, { backgroundColor: colors.surface, borderColor: colors.border }]}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${card.title} 상세 보기`}
        onPress={onPress}
        style={({ pressed }) => [styles.cardMain, { opacity: pressed ? 0.7 : 1 }]}
      >
        <ScreenshotImage url={card.screenshot_url} title={card.title} />
        <Text style={[styles.title, wrapAnywhere, { color: colors.text }]}>{card.title}</Text>
        <Text style={[styles.desc, wrapAnywhere, { color: colors.text }]}>{card.description}</Text>
        <View style={styles.meta}>
          <StateBadge state={card.state} />
          {!!card.language && <Text style={[styles.metaText, { color: colors.muted }]}>{card.language}</Text>}
          <Text style={[styles.metaText, { color: colors.muted }]}>{feedbackCountText(card.feedback_count)}</Text>
        </View>
        <View style={styles.meta}>
          <Text style={[styles.metaText, wrapAnywhere, { color: colors.text }]}>{authorText(card.author_nick)}</Text>
          {!!publishedText(card.published_at) && <Text style={[styles.metaText, { color: colors.muted }]}>{publishedText(card.published_at)}</Text>}
          <Text style={[styles.metaText, { color: colors.muted }]}>{viewCountText(card.view_count)}</Text>
          {!signedIn && <Text style={[styles.metaText, { color: colors.muted }]}>{likeCountText(card.like_count)}</Text>}
        </View>
      </Pressable>
      {signedIn && (
        <Button
          label={`${card.liked_by_me ? '♥' : '♡'} ${card.like_count ?? 0}`}
          accessibilityLabel={`${card.title} 좋아요 ${card.like_count ?? 0}${card.liked_by_me ? ', 누름' : ''}`}
          onPress={() => onLike(card)} disabled={!canLike(card, signedIn)} style={styles.open}
        />
      )}
      {canOpen(card) && <Button label="열기" accessibilityLabel={`${card.title} 열기`} onPress={() => onOpen(card)} style={styles.open} />}
    </View>
  )
}

// 갤러리 목록 (로그인 없이 열린다) - 카드마다 제목·소개·언어·상태·의견 수, 운영 중이면 [열기], 누르면 상세. [더 보기]는 마지막 카드 번호를 커서로 쓴다
export default function GalleryListScreen() {
  const colors = useColors()
  const router = useRouter()
  const insets = useSafeAreaInsets()
  const { status } = useAuth()
  const signedIn = status === 'signed_in'
  const [cards, setCards] = useState(null)
  const [sort, setSort] = useState(DEFAULT_SORT)
  const [text, setText] = useState('')
  const [q, setQ] = useState('')
  const [likeError, setLikeError] = useState('')
  const likeBusy = useRef(new Set())
  const [more, setMore] = useState(false)
  const [error, setError] = useState('')
  const [moreError, setMoreError] = useState('')
  const [moreBusy, setMoreBusy] = useState(false)
  const [openError, setOpenError] = useState('')
  const [pulling, setPulling] = useState(false)
  const alive = useRef(true)
  const loadSeq = useRef(0)
  const moreRef = useRef(false)
  const cardsRef = useRef(null)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 처음 쪽을 받는다 - 늦게 온 응답은 버린다
  const load = useCallback(async () => {
    const id = ++loadSeq.current
    setError('')
    try {
      const page = await galleryApi.list(undefined, { sort, q })
      if (!alive.current || id !== loadSeq.current) return
      cardsRef.current = page
      setCards(page)
      setMore(canLoadMore(page))
      setMoreError('')
    } catch (e) {
      if (!alive.current || id !== loadSeq.current) return
      setError(errorText(e))
    }
  }, [sort, q])

  // 정렬·검색어·로그인 상태가 바뀌면 처음 쪽부터 다시 받는다
  useEffect(() => { load() }, [load, signedIn])

  // 검색칸 입력을 멈추고 잠시 뒤에만 목록에 반영한다
  useEffect(() => {
    const next = text.trim()
    if (next === q) return undefined
    const timer = setTimeout(() => setQ(next), SEARCH_DEBOUNCE_MS)
    return () => clearTimeout(timer)
  }, [text, q])

  // 끌어당겨 새로고침
  const onPull = async () => {
    setPulling(true)
    try {
      await load()
    } finally {
      if (alive.current) setPulling(false)
    }
  }

  // 다음 쪽을 이어 붙인다 - 두 번 누르거나 새로 받는 중이면 건너뛴다
  const loadMore = async () => {
    const next = nextPage(cardsRef.current, sort)
    if (moreRef.current || next === null) return
    moreRef.current = true
    setMoreBusy(true)
    setMoreError('')
    const id = loadSeq.current
    try {
      const page = await galleryApi.list(next.after, { sort, q, offset: next.offset })
      if (!alive.current || id !== loadSeq.current) return
      const merged = mergeCards(cardsRef.current, page)
      cardsRef.current = merged
      setCards(merged)
      setMore(canLoadMore(page))
    } catch (e) {
      if (alive.current && id === loadSeq.current) setMoreError(errorText(e))
    } finally {
      moreRef.current = false
      if (alive.current) setMoreBusy(false)
    }
  }

  // [열기] - 브라우저로 연다, 못 열면 안내
  const open = async (card) => {
    setOpenError('')
    const ok = await openListing(card)
    if (!ok && alive.current) setOpenError(OPEN_FAILED_TEXT)
  }

  // 좋아요 - 먼저 화면에 반영하고, 서버가 거절하면 되돌린다. 같은 카드는 한 번에 하나만
  const like = async (card) => {
    if (likeBusy.current.has(card.g_l_id)) return
    likeBusy.current.add(card.g_l_id)
    setLikeError('')
    const swap = (next) => {
      const merged = replaceCard(cardsRef.current, next)
      cardsRef.current = merged
      setCards(merged)
    }
    swap(optimisticLike(card))
    const seq = loadSeq.current
    try {
      const result = await galleryApi.like(card.g_l_id)
      if (alive.current && seq === loadSeq.current) swap(applyLikeResult(optimisticLike(card), result))
    } catch (e) {
      if (alive.current && seq === loadSeq.current) {
        swap(card)
        setLikeError(likeErrorText(e))
      }
    } finally {
      likeBusy.current.delete(card.g_l_id)
    }
  }

  // 목록이 비었거나 아직 없을 때 보여 줄 것
  let empty = null
  if (!cards && !error) {
    empty = <ActivityIndicator accessibilityLabel="불러오는 중" size="large" color={colors.accent} style={styles.spinner} />
  } else if (!cards) {
    empty = (
      <View style={styles.gap}>
        <Notice>{error}</Notice>
        <Button label="다시 시도" onPress={() => { load() }} />
      </View>
    )
  } else if (cards.length === 0) {
    empty = <Text style={[styles.emptyText, { color: colors.muted }]}>{emptyListText(q)}</Text>
  }

  const hasCards = !!cards && cards.length > 0
  return (
    <>
      <Stack.Screen options={{ title: '갤러리', headerRight: () => <HelpButton {...GALLERY_LIST_HELP} /> }} />
      <FlatList
        testID="gallery-list"
        data={cards || []}
        keyExtractor={(card) => String(card.g_l_id)}
        extraData={signedIn}
        renderItem={({ item }) => <GalleryCard card={item} signedIn={signedIn} onPress={() => router.push(listingPath(item))} onOpen={open} onLike={like} />}
        ListHeaderComponent={(
          <View style={styles.gap}>
            <TextInput
              testID="gallery-search"
              style={[styles.search, { color: colors.text, backgroundColor: colors.surface, borderColor: colors.border }]}
              value={text}
              onChangeText={(value) => setText(clipSearch(value))}
              maxLength={SEARCH_MAX}
              placeholder="제목·소개 검색"
              placeholderTextColor={colors.muted}
              autoCorrect={false}
              autoCapitalize="none"
              returnKeyType="search"
              accessibilityLabel="갤러리 검색"
            />
            <View style={styles.sorts}>
              {SORTS.map((item) => (
                <Pressable
                  key={item.value}
                  accessibilityRole="button"
                  accessibilityLabel={`정렬 ${item.label}`}
                  accessibilityState={{ selected: sort === item.value }}
                  onPress={() => setSort(item.value)}
                  style={[styles.sortChip, { borderColor: sort === item.value ? colors.accent : colors.border, backgroundColor: sort === item.value ? colors.surface2 : colors.surface }]}
                >
                  <Text style={[styles.sortText, { color: sort === item.value ? colors.accent : colors.text }]}>{item.label}</Text>
                </Pressable>
              ))}
            </View>
            {likeError ? <Notice>{likeError}</Notice> : null}
            {cards && error ? <Notice>{`새로 받지 못했습니다: ${error}`}</Notice> : null}
            {openError ? <Notice>{openError}</Notice> : null}
          </View>
        )}
        ListFooterComponent={hasCards && more ? (
          <View style={styles.gap}>
            {moreError ? <Notice>{moreError}</Notice> : null}
            <Button label={moreBusy ? '불러오는 중…' : '더 보기'} onPress={() => { loadMore() }} disabled={moreBusy} />
          </View>
        ) : null}
        ListEmptyComponent={empty}
        refreshControl={<RefreshControl refreshing={pulling} onRefresh={onPull} tintColor={colors.accent} colors={[colors.accent]} />}
        contentContainerStyle={[styles.content, { paddingBottom: spacing.xl * 2 + insets.bottom }]}
        style={{ backgroundColor: colors.bg }}
      />
    </>
  )
}

const styles = StyleSheet.create({
  content: { padding: spacing.lg, gap: spacing.md },
  gap: { gap: spacing.md },
  card: { borderWidth: 1, borderRadius: radius.md, padding: spacing.lg, gap: spacing.md },
  cardMain: { gap: spacing.sm, minHeight: 44 },
  title: { fontSize: 16, fontWeight: '700', lineHeight: 22 },
  desc: { fontSize: 14, lineHeight: 20 },
  meta: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: spacing.sm },
  metaText: { fontSize: 13 },
  search: { borderWidth: 1, borderRadius: radius.md, paddingHorizontal: spacing.md, paddingVertical: spacing.sm, minHeight: 44, fontSize: 15 },
  sorts: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  sortChip: { borderWidth: 1, borderRadius: radius.pill, paddingHorizontal: spacing.md, minHeight: 44, justifyContent: 'center' },
  sortText: { fontSize: 14, fontWeight: '600' },
  open: { alignSelf: 'flex-start', minWidth: 88 },
  emptyText: { fontSize: 15, textAlign: 'center', paddingVertical: spacing.xl * 2 },
  spinner: { marginTop: spacing.xl * 2 },
})
