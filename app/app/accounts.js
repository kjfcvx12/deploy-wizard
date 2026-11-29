import { useEffect, useRef, useState } from 'react'
import { ActivityIndicator, KeyboardAvoidingView, Platform, RefreshControl, ScrollView, StyleSheet, View } from 'react-native'
import { Text } from '../src/components/Text'
import { useSafeAreaInsets } from 'react-native-safe-area-context'
import { Stack } from 'expo-router'
import { accountApi } from '../src/api'
import { DELETE_TEXT } from '../src/accounts/constants'
import { clearPickedBlock, readPickedBlock, writePickedBlock } from '../src/accounts/pickedBlock'
import AddBlockForm from '../src/components/accounts/AddBlockForm'
import AwsBox from '../src/components/accounts/AwsBox'
import BlockCard from '../src/components/accounts/BlockCard'
import GithubBox from '../src/components/accounts/GithubBox'
import { Button, Notice } from '../src/components/ui'
import { confirmAction } from '../src/confirm'
import { useOnForeground } from '../src/hooks/useOnForeground'
import { spacing, useColors } from '../src/theme'

// 계정 연결 화면 (웹 AccountsPage) - 블록 하나 = AWS 계정 하나 + GitHub 하나. 블록은 세로 카드 목록으로 보인다
export default function AccountsScreen() {
  const colors = useColors()
  const insets = useSafeAreaInsets()
  const scrollRef = useRef(null)
  const [data, setData] = useState(null)
  const [loadError, setLoadError] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [adding, setAdding] = useState(false)
  const [addError, setAddError] = useState('')
  const [pickedId, setPickedId] = useState(null)
  const [pulling, setPulling] = useState(false)
  const pullingRef = useRef(false)
  // 연결된 AWS 계정마다 템플릿 상태 (a_id -> Aws_Account_Template_Status) - update_needed 면 AWS 상자가 업데이트를 권한다
  const [templateStatus, setTemplateStatus] = useState({})
  // 화면이 살아 있는지, 가장 최근 불러오기 번호, 같은 순간의 두 번째 누름 막기, 저장된 선택을 읽었는지
  const alive = useRef(true)
  const loadSeq = useRef(0)
  const statusSeq = useRef(0)
  const busyRef = useRef(false)
  const pickedRead = useRef(false)
  // 앱이 돌아와 목록을 받아 마칠 때마다 올라가는 번호 - GitHub 상자가 "돌아왔는데 설치가 없다"를 알아보는 데 쓴다
  const [returnTick, setReturnTick] = useState(0)
  // 방금 만든 블록 - 카드가 처음 배치될 때 그 위치로 스크롤한다
  const scrollTarget = useRef(null)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 확인된 AWS 계정마다 스택이 최신 템플릿인지 읽는다 - 못 읽은 계정은 건너뛰고(연결 자체는 [다시 확인]이 다룬다), 늦게 온 응답은 버린다
  const loadTemplateStatus = async (blocks) => {
    const id = ++statusSeq.current
    const targets = blocks.filter((item) => item.aws?.status === 'verified')
    if (targets.length === 0) {
      setTemplateStatus((prev) => (Object.keys(prev).length ? {} : prev))
      return
    }
    const next = {}
    await Promise.all(targets.map(async (item) => {
      try {
        next[item.aws.a_id] = await accountApi.getTemplateStatus(item.aws.a_id)
      } catch (e) {
        // 버전을 못 읽으면 표시하지 않는다
      }
    }))
    if (alive.current && id === statusSeq.current) setTemplateStatus(next)
  }

  // 블록·AWS·GitHub 목록을 함께 다시 받는다 - 늦게 온 응답은 버리고, 실패하면 알린다. 성공 여부를 돌려준다
  const reload = async () => {
    const id = ++loadSeq.current
    try {
      const [connections, aws, github, stored] = await Promise.all([
        accountApi.getConnections(),
        accountApi.listAws(),
        accountApi.listGithub(),
        pickedRead.current ? null : readPickedBlock(),
      ])
      if (!alive.current || id !== loadSeq.current) return false
      setData({ connections, aws, github })
      setLoadError('')
      loadTemplateStatus(connections)
      // 처음에는 저장해 둔 블록(아직 있을 때만), 이후에는 지금 고른 블록(사라졌으면 비운다)
      if (!pickedRead.current) {
        pickedRead.current = true
        setPickedId(connections.some((item) => item.c_id === stored) ? stored : null)
      } else {
        setPickedId((prev) => (connections.some((item) => item.c_id === prev) ? prev : null))
      }
      return true
    } catch (e) {
      if (!alive.current || id !== loadSeq.current) return false
      setLoadError(e.message)
      return false
    }
  }

  useEffect(() => { reload() }, [])

  // 끌어당겨 새로고침 - 끌어당긴 동안만 표시가 켜지고, 이미 받는 중이면 두 번째 요청은 보내지 않는다 (실패는 reload 가 빨간 알림으로 남긴다)
  const onPull = async () => {
    if (pullingRef.current) return
    pullingRef.current = true
    setPulling(true)
    try {
      await reload()
    } finally {
      pullingRef.current = false
      if (alive.current) setPulling(false)
    }
  }

  // GitHub 설치 화면(브라우저)에서 앱으로 돌아오면 목록을 한 번 다시 받는다 (딥링크가 없어 돌아온 것을 이렇게 안다). 받아 마치면 GitHub 상자에 알린다
  useOnForeground(() => {
    reload().then((ok) => { if (ok && alive.current) setReturnTick((tick) => tick + 1) })
  })

  // 한 가지 일을 하는 동안 버튼을 잠그고, 실패하면 빨간 알림에 서버 메시지를 보인다 (끝나면 반드시 푼다)
  const run = async (work) => {
    if (busyRef.current) return
    busyRef.current = true
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await work()
    } catch (e) {
      if (alive.current) setError(e.message)
    } finally {
      busyRef.current = false
      if (alive.current) setBusy(false)
    }
  }

  // 추가 팝업 열기·닫기 - 열 때와 닫을 때 지난 실패 메시지를 비운다
  const openAdd = () => {
    setAddError('')
    setAdding(true)
  }
  const closeAdd = () => {
    setAddError('')
    setAdding(false)
  }

  // 블록 추가 - 만든 뒤 팝업을 닫고 목록을 다시 받아, 새 카드가 보이는 곳으로 스크롤한다. 실패하면 팝업 안에 메시지를 보이고 팝업과 입력을 그대로 둔다
  const addBlock = (label) => run(async () => {
    let created
    try {
      created = await accountApi.createConnection(label)
    } catch (e) {
      if (alive.current) setAddError(e.message)
      return
    }
    if (!alive.current) return
    setAddError('')
    setAdding(false)
    scrollTarget.current = created.c_id
    await reload()
  })

  // 블록 삭제 - 확인 뒤에만 지운다. 안전한 선택(그대로 두기)이 먼저다
  const askDelete = (block) => confirmAction({
    title: DELETE_TEXT.block.title,
    message: DELETE_TEXT.block.body,
    cancelText: '그대로 두기',
    confirmText: '블록 삭제',
    onConfirm: () => {
      run(async () => {
        await accountApi.deleteConnection(block.c_id)
        // 저장해 둔 선택이 지운 블록이면 비운다 - 번호가 새 블록에 다시 쓰여도 낡은 선택으로 붙지 않게 (블록이 하나뿐이면 화면에만 선택됨일 수 있어 저장값을 읽어 본다)
        if ((await readPickedBlock()) === block.c_id) await clearPickedBlock()
        await reload()
      })
    },
  })

  // 블록 선택 - 새 배포 화면이 이 블록을 미리 골라 둔다
  const pick = (block) => {
    writePickedBlock(block.c_id)
    setPickedId(block.c_id)
  }

  // 새로 만든 카드가 처음 배치되면 그 위치로 스크롤한다 (한 번만)
  const onCardLayout = (c_id, e) => {
    if (scrollTarget.current !== c_id) return
    scrollTarget.current = null
    scrollRef.current?.scrollTo?.({ y: e.nativeEvent.layout.y, animated: true })
  }

  // 오류·알림이 새로 뜨면 맨 위로 올려 보인다 - 아래쪽 블록의 동작 결과가 화면 밖에 남지 않게 (안내·추가 Modal 안의 오류는 화면 상태가 아니라 해당 없음)
  useEffect(() => {
    if (error || notice) scrollRef.current?.scrollTo?.({ y: 0, animated: true })
  }, [error, notice])

  const connections = data?.connections
  let body = null
  if (!connections && loadError) {
    body = (
      <View style={styles.gap}>
        <Notice>{`계정 연결을 불러오지 못했습니다. ${loadError}`}</Notice>
        <Button label="다시 시도" onPress={() => { reload() }} style={styles.self} />
      </View>
    )
  } else if (!connections) {
    body = <ActivityIndicator accessibilityLabel="불러오는 중" size="large" color={colors.accent} style={styles.spinner} />
  } else {
    body = (
      <>
        <Text style={[styles.intro, { color: colors.muted }]}>
          블록 하나에 AWS 계정 하나와 GitHub 하나를 묶어 연결합니다. 한 번 연결해 두면 그 블록으로 몇 개든 배포할 수 있어 보통 블록 하나면 충분합니다. 다른 AWS 계정에도 배포할 때만 블록을 추가하세요.
          {connections.length === 0 ? ' 아직 블록이 없습니다 — 아래 [＋ 블록 추가]로 시작하세요. 연결 없이도 public 레포는 개발용 계정으로 배포됩니다.' : ''}
        </Text>
        {!!loadError && <Notice>{`목록을 새로 받지 못했습니다. ${loadError}`}</Notice>}
        <Button label="＋ 블록 추가" variant={connections.length === 0 ? 'primary' : 'default'} disabled={busy} onPress={openAdd} />
        {adding && <AddBlockForm busy={busy} error={addError} onSubmit={addBlock} onCancel={closeAdd} />}
        {connections.map((block) => (
          <View key={block.c_id} testID={`block-row-${block.c_id}`} onLayout={(e) => onCardLayout(block.c_id, e)}>
            <BlockCard
              block={block}
              picked={connections.length === 1 || block.c_id === pickedId}
              busy={busy}
              onPick={pick}
              onDelete={askDelete}
            >
              <AwsBox
                block={block}
                connections={connections}
                awsAccounts={data.aws}
                templateStatus={templateStatus}
                busy={busy}
                run={run}
                reload={reload}
                setNotice={setNotice}
              />
              <GithubBox
                block={block}
                installations={data.github}
                busy={busy}
                run={run}
                reload={reload}
                setNotice={setNotice}
                returnTick={returnTick}
              />
            </BlockCard>
          </View>
        ))}
      </>
    )
  }

  return (
    <>
      <Stack.Screen options={{ title: '계정' }} />
      <KeyboardAvoidingView testID="keyboard-avoiding" behavior={Platform.OS === 'android' ? 'height' : undefined} style={styles.flex}>
        <ScrollView
          testID="accounts-scroll"
          ref={scrollRef}
          refreshControl={<RefreshControl refreshing={pulling} onRefresh={onPull} tintColor={colors.accent} colors={[colors.accent]} />}
          style={{ backgroundColor: colors.bg }}
          contentContainerStyle={[styles.content, { paddingBottom: spacing.xl * 2 + insets.bottom }]}
          keyboardShouldPersistTaps="handled"
          keyboardDismissMode="on-drag"
        >
          {!!error && <Notice>{error}</Notice>}
          {!!notice && <Notice tone="info">{notice}</Notice>}
          {body}
        </ScrollView>
      </KeyboardAvoidingView>
    </>
  )
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  content: { padding: spacing.lg, gap: spacing.md },
  gap: { gap: spacing.md },
  self: { alignSelf: 'flex-start' },
  intro: { fontSize: 14, lineHeight: 20 },
  spinner: { marginTop: spacing.xl * 2 },
})
