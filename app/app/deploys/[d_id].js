import { useCallback, useEffect, useRef, useState } from 'react'
import { ActivityIndicator, KeyboardAvoidingView, Platform, RefreshControl, ScrollView, StyleSheet, View } from 'react-native'
import { Text } from '../../src/components/Text'
import { useSafeAreaInsets } from 'react-native-safe-area-context'
import { Stack, useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router'
import { deployApi } from '../../src/api'
import DatabaseCard from '../../src/components/DatabaseCard'
import DatabaseQuestionCard from '../../src/components/DatabaseQuestionCard'
import DeleteDbPanel from '../../src/components/DeleteDbPanel'
import EndpointCard from '../../src/components/EndpointCard'
import EnvVarsCard from '../../src/components/EnvVarsCard'
import ExplainCard from '../../src/components/ExplainCard'
import IssueHistory from '../../src/components/IssueHistory'
import LogTerminal, { appendLogs } from '../../src/components/LogTerminal'
import HealthDot from '../../src/components/ops/HealthDot'
import IncidentCard from '../../src/components/ops/IncidentCard'
import { problemLabel } from '../../src/components/ops/ProblemBanner'
import PushSetupCard from '../../src/components/ops/PushSetupCard'
import HelpButton from '../../src/components/common/HelpButton'
import StatusBadge from '../../src/components/StatusBadge'
import StepProgress from '../../src/components/StepProgress'
import { Button, Card, Collapsible, Notice } from '../../src/components/ui'
import { isProgress, repoName, showsEnvCard } from '../../src/constants'
import { confirmAction } from '../../src/confirm'
import { dbDeleteQuery, dbDeleteResult, dbHasLive, dbHasResources, dbNeedsQuestion, dbShowsStep } from '../../src/databaseLogic'
import { confirmStopDeploy } from '../../src/deployConfirms'
import { STOP_POLLING, usePolling } from '../../src/hooks/usePolling'
import { useAuthReady } from '../../src/auth/readyContext'
import { STOPPED_COST_LINE, STOPPED_HELP } from '../../src/helpTopics'
import PublishCard from '../../src/gallery/PublishCard'
import { showsPublishCard } from '../../src/gallery/logic'
import { monoFont, radius, spacing, useColors } from '../../src/theme'

// 갱신 간격 (웹 DeployDetailPage 와 같다) - 진행 중이거나 로그가 들어오는 동안 1.5초, 조회가 실패하면 5초, 떠 있는 동안은 30초 (새 문제가 생기면 카드·점이 나타나게)
const FAST_MS = 1500
const RETRY_MS = 5000
const RUNNING_MS = 30000
const NOT_FOUND_TEXT = '배포를 찾을 수 없습니다. 이미 삭제된 배포일 수 있습니다.'

// 다음 조회까지 기다릴 시간 - 없는 배포(404)는 다시 부르지 않고, 진행 중도 아니고 새 로그도 없으면 running 만 느리게 이어 간다 (다시 시작은 round 가 바뀔 때)
function detailDelay(value, error) {
  if (error) return error.status === 404 ? STOP_POLLING : RETRY_MS
  if (isProgress(value.deploy.status) || value.logs.length > 0) return FAST_MS
  return value.deploy.status === 'running' ? RUNNING_MS : STOP_POLLING
}

// 상세 화면 (S-04..S-07, S-16) - 주소의 d_id 가 바뀌면 화면을 새로 만들어 다른 배포의 상태가 남지 않게 한다
export default function DeployDetailScreen() {
  const { d_id } = useLocalSearchParams()
  return <DeployDetail key={d_id} d_id={d_id} />
}

// 배포 한 건의 진행·로그·해설·동작
function DeployDetail({ d_id }) {
  const colors = useColors()
  const router = useRouter()
  const insets = useSafeAreaInsets()
  const afterRef = useRef(0)
  const busyRef = useRef(false)
  const scrollRef = useRef(null)
  // 삭제 방식 패널을 열었을 때 그 자리까지 내려가도록 - 내용 크기가 정해진 다음에 한 번
  const scrollDownRef = useRef(false)

  const [logs, setLogs] = useState([])
  const [issues, setIssues] = useState([])
  const [health, setHealth] = useState(null)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [round, setRound] = useState(0)
  const [pulling, setPulling] = useState(false)
  // DB 선택 뒤 서버가 준 안내 글, 삭제 방식 패널이 열려 있는지, DB 를 처리한 삭제의 결과 - { message, database }
  const [dbNotice, setDbNotice] = useState('')
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [removed, setRemoved] = useState(null)
  // 답을 받은 직후 서버가 준 배포 - 다시 읽은 응답이 들어올 때까지 이걸 보여 질문 카드가 바로 사라진다
  const [answeredDeploy, setAnsweredDeploy] = useState(null)

  // 상태와 로그를 함께 폴링 - 로그는 마지막 d_l_id 이후 것만 받는다
  const { data, error, loading, refresh } = usePolling(async () => {
    const [deploy, newLogs] = await Promise.all([deployApi.getOne(d_id), deployApi.getLogs(d_id, afterRef.current)])
    return { deploy, logs: newLogs }
  }, detailDelay, [d_id])
  const deploy = answeredDeploy ?? data?.deploy
  const status = deploy?.status

  // 다시 읽은 응답이 답을 반영했으면(db_mode 가 정해졌거나 입력 대기가 아니게 됨) 답 직후의 임시 배포는 버린다 - 아직 옛 응답이면 그대로 둔다
  useEffect(() => {
    const fresh = data?.deploy
    if (fresh && (fresh.status !== 'needs_input' || (fresh.db_mode ?? null) !== null)) setAnsweredDeploy(null)
  }, [data])

  // 받아들인 응답의 로그만 쌓고 커서를 옮긴다 (버려진 응답의 로그는 커서에 반영하지 않는다)
  useEffect(() => {
    if (!data || data.logs.length === 0) return
    afterRef.current = Math.max(afterRef.current, data.logs[data.logs.length - 1].d_l_id)
    setLogs((prev) => appendLogs(prev, data.logs))
  }, [data])

  // round 가 바뀌면(다시 배포·다시 켜기·이어서 배포) 로그를 처음부터 다시 받고 폴링을 다시 시작한다
  useEffect(() => {
    if (round === 0) return
    afterRef.current = 0
    setLogs([])
    refresh()
  }, [round, refresh])

  // 떠 있는 서비스만 헬스체크 - running 이 되었을 때 한 번
  useEffect(() => {
    if (status !== 'running') { setHealth(null); return }
    let alive = true
    deployApi.getHealth(d_id).then((result) => alive && setHealth(result)).catch(() => {})
    return () => { alive = false }
  }, [d_id, status === 'running'])

  // 문제 이력 - 다시 배포할 때, 실패가 막 쌓였을 때 새로 받는다
  // 로그인 여부가 정해지기 전에는 받지 않는다 (덮개 뒤에서 토큰 없이 요청하지 않게)
  const authReady = useAuthReady()
  useEffect(() => {
    if (!authReady) return undefined
    let alive = true
    deployApi.getIssues(d_id).then((result) => alive && setIssues(result)).catch(() => {})
    return () => { alive = false }
  }, [d_id, round, status, authReady])

  // 다른 화면(문제·설정)에서 돌아오면 한 번 새로 받는다 (처음 열 때는 usePolling 이 이미 받는다)
  const focusedOnce = useRef(false)
  useFocusEffect(useCallback(() => {
    if (!focusedOnce.current) { focusedOnce.current = true; return }
    refresh()
  }, [refresh]))

  const bumpRound = useCallback(() => setRound((n) => n + 1), [])

  // 동작 하나를 실행한다 - 실행하는 동안 버튼을 잠그고, 실패하면 빨간 알림을 띄운다
  const perform = async (call, onDone) => {
    if (busyRef.current) return false
    busyRef.current = true
    setBusy(true)
    setActionError('')
    try {
      await call()
      onDone()
      return true
    } catch (e) {
      setActionError(e.message)
      return false
    } finally {
      busyRef.current = false
      setBusy(false)
    }
  }

  // 다시 배포 - 성공 여부(true/false)를 돌려주는 쪽은 환경변수 카드용이다 (성공했을 때만 안내를 지운다)
  const redeployNow = () => perform(() => deployApi.redeploy(d_id), bumpRound)
  // 눌렀을 때 동작이 끝나기를 기다리지 않도록 값을 돌려주지 않는다
  const redeploy = () => { redeployNow() }
  const start = () => { perform(() => deployApi.start(d_id), bumpRound) }

  // 멈춤 - 요금이 나가는 서비스만 내린다. 이미지는 남아서 [다시 켜기]가 빌드 없이 끝난다
  const askStop = () => confirmStopDeploy(() => { perform(() => deployApi.stop(d_id), bumpRound) })

  // 목록으로 돌아간다 - 아래에 목록이 있으면 그 목록으로 되돌아가 낡은 목록이 남지 않게 하고, 없으면(주소로 바로 들어온 경우) 목록으로 바꾼다
  const backToList = () => {
    if (router.canGoBack()) router.dismissTo('/')
    else router.replace('/')
  }

  // 없는 배포 화면에서 돌아간다 - 아래 화면이 없으면(주소로 바로 들어온 경우) 목록으로
  const leave = () => { if (router.canGoBack()) router.back(); else router.replace('/') }

  // DB 선택 응답 - 안내를 보이고 바로 다시 읽는다 (서버가 준 새 배포가 폴링으로 들어온다)
  const answeredDatabase = (nextDeploy, message) => {
    if (nextDeploy) setAnsweredDeploy(nextDeploy)
    setDbNotice(message || '')
    bumpRound()
  }

  // 삭제 - AWS 리소스까지 지우므로 확인 뒤에만 부른다. 지울 DB 가 있으면 확인 창 대신 DB 를 어떻게 할지 고르는 패널을 연다
  const askRemove = () => {
    if (dbHasLive(deploy?.database)) {
      // 이미 열려 있으면 다시 내려가지 않는다 (내용 크기가 바뀔 때 낡은 예약으로 맨 아래로 튀지 않게)
      if (!deleteOpen) {
        scrollDownRef.current = true
        setActionError('')
        setDeleteOpen(true)
      }
      return
    }
    confirmAction({
      title: '이 배포를 삭제할까요?',
      message: 'AWS에 만든 ECS 서비스와 ECR 이미지가 함께 지워져 이 배포의 요금이 모두 멈춥니다. 되돌릴 수 없습니다.',
      cancelText: '그대로 두기',
      confirmText: '삭제',
      onConfirm: () => { perform(() => deployApi.remove(d_id), backToList) },
    })
  }

  // 패널에서 고른 방식으로 삭제 - DB 를 처리했으면 결과 문장을 먼저 보여 주고, 아니면 바로 목록으로
  const removeWithDb = (policy) => {
    let result = null
    perform(async () => { result = await deployApi.remove(d_id, dbDeleteQuery(true, policy)) }, () => {
      setDeleteOpen(false)
      if (result?.database) setRemoved({ message: result.message || '', database: dbDeleteResult(result.database), pending: result.database.state === 'deleting' })
      else backToList()
    })
  }

  // 끌어당겨 새로고침
  const onPull = async () => {
    setPulling(true)
    try {
      await refresh()
    } finally {
      setPulling(false)
    }
  }

  let body
  if (removed) {
    body = (
      <Card style={styles.stack}>
        <Text accessibilityRole="header" style={[styles.name, { color: colors.text }]}>{removed.pending ? '삭제를 시작했습니다' : '삭제했습니다'}</Text>
        {!!removed.message && <Text style={[styles.bodyText, { color: colors.text }]}>{removed.message}</Text>}
        {!!removed.database && <Notice tone="warn">{removed.database}</Notice>}
        <Button variant="primary" label="목록으로" onPress={backToList} />
      </Card>
    )
  } else if (error?.status === 404) {
    // 배포가 지워졌다 - 처음 열 때든 보던 중이든 같은 안내
    body = (
      <View style={styles.stack}>
        <Notice>{NOT_FOUND_TEXT}</Notice>
        <Button label="돌아가기" onPress={leave} style={styles.self} />
      </View>
    )
  } else if (!deploy) {
    body = loading
      ? <ActivityIndicator accessibilityLabel="불러오는 중" size="large" color={colors.accent} style={styles.spinner} />
      : (
        <View style={styles.stack}>
          <Notice>{error?.message}</Notice>
          <Button label="다시 시도" onPress={refresh} style={styles.self} />
        </View>
      )
  } else {
    const hasResources = dbHasResources(deploy)
    const idle = !isProgress(status) && status !== 'failed'
    const needsDb = dbNeedsQuestion(deploy)
    body = (
      <View style={styles.stack}>
        {status === 'needs_input' && (
          <Notice tone="info">
            {needsDb
              ? 'DB를 만들지 먼저 골라 주세요. 고른 뒤 이어서 배포합니다.'
              : '환경변수 입력이 필요합니다. 아래에서 값을 입력하거나 건너뛴 뒤 [이어서 배포]를 누르세요.'}
          </Notice>
        )}
        {!!dbNotice && <Notice tone="info">{dbNotice}</Notice>}

        <Card>
          <View style={styles.headTop}>
            <View style={styles.headBody}>
              <Text accessibilityRole="header" style={[styles.name, { color: colors.text }]}>{repoName(deploy.repo_url)}</Text>
              <Text style={[styles.meta, { color: colors.muted }]}>
                {`#${deploy.d_id}`}
                {deploy.branch ? ` · ${deploy.branch}` : ''}
                {deploy.commit_sha ? ` · ${deploy.commit_sha.slice(0, 7)}` : ''}
                {deploy.language ? ` · ${deploy.language}` : ''}
                {deploy.app_dir && deploy.app_dir !== '.' ? ` · ${deploy.app_dir}/` : ''}
              </Text>
            </View>
            <StatusBadge status={status} />
          </View>
          <View style={styles.badges}>
            {deploy.support_level === 'experimental' && <Tag text="실험 지원" />}
            {deploy.fix_count > 0 && <Tag text={`자가수정 ${deploy.fix_count}회`} />}
            {status === 'running' && <HealthDot state={deploy.health_state} withLabel />}
          </View>
          <StepProgress status={status} errorStep={deploy.error_step} showDb={dbShowsStep(deploy)} />
        </Card>

        <PushSetupCard active={status === 'running'} />

        {needsDb && <DatabaseQuestionCard deploy={deploy} onAnswered={answeredDatabase} />}

        {showsEnvCard(status) && !needsDb && <EnvVarsCard deploy={deploy} onContinued={bumpRound} onRedeploy={redeployNow} />}

        <DatabaseCard deploy={deploy} onChanged={bumpRound} />

        {status === 'running' && deploy.endpoint && (
          <EndpointCard endpoint={deploy.endpoint} health={health} onError={setActionError} />
        )}

        {!!deploy.open_incident_id && (
          <IncidentCard d_id={deploy.d_id} i_id={deploy.open_incident_id} refreshKey={data} label={problemLabel(deploy)} onPress={() => router.push(`/incidents/${deploy.open_incident_id}`)} />
        )}

        {status === 'stopped' && (
          <Card style={styles.stack}>
            <View style={styles.stoppedRow}>
              <Text style={[styles.strong, styles.stoppedText, { color: colors.text }]}>멈춘 상태입니다.</Text>
              <HelpButton {...STOPPED_HELP} />
            </View>
            <Text style={[styles.small, { color: colors.muted }]}>{STOPPED_COST_LINE}</Text>
            <Button variant="primary" label="다시 켜기" onPress={start} disabled={busy} />
          </Card>
        )}

        {status === 'failed' && (
          <ExplainCard
            explain={deploy.explain}
            errorStep={deploy.error_step}
            errorMsg={deploy.error_msg}
            hasResources={hasResources}
            busy={busy}
            onRedeploy={redeploy}
            onCleanup={askRemove}
          />
        )}

        {showsPublishCard(status) && <PublishCard key={deploy.d_id} deploy={deploy} />}

        {!!error && <Notice>{error.message}</Notice>}
        {!!actionError && !deleteOpen && <Notice>{actionError}</Notice>}

        <LogTerminal logs={logs} />

        {!!deploy.dockerfile && (
          <Collapsible title="Dockerfile" hint={`(${deploy.dockerfile_source} · 포트 ${deploy.port})`}>
            <ScrollView horizontal testID="dockerfile-box" style={[styles.code, { backgroundColor: colors.surface2 }]} contentContainerStyle={styles.codeContent}>
              <Text style={[styles.codeText, { color: colors.text }]}>{deploy.dockerfile}</Text>
            </ScrollView>
          </Collapsible>
        )}

        <IssueHistory issues={issues} />

        {status !== 'deleting' && status !== 'deleted' && (
          <Button label="설정" accessibilityLabel={`배포 #${d_id} 설정`} onPress={() => router.push(`/deploy-settings/${d_id}`)} />
        )}

        {idle && (
          <View style={styles.stack}>
            {status !== 'stopped' && status !== 'needs_input' && <Button label="다시 배포" onPress={redeploy} disabled={busy} />}
            {status === 'running' && <Button label="멈춤" onPress={askStop} disabled={busy} />}
            <Button variant="danger" label="삭제" onPress={askRemove} disabled={busy} />
          </View>
        )}

        {deleteOpen && (
          <DeleteDbPanel deploy={deploy} name={repoName(deploy.repo_url)} busy={busy} error={actionError} onDelete={removeWithDb} onPolicyChange={() => setActionError('')} onCancel={() => { setActionError(''); setDeleteOpen(false) }} />
        )}
      </View>
    )
  }

  return (
    <>
      <Stack.Screen options={{ title: `배포 #${d_id}` }} />
      <KeyboardAvoidingView testID="keyboard-avoiding" behavior={Platform.OS === 'android' ? 'height' : undefined} style={styles.flex}>
        <ScrollView
          ref={scrollRef}
          testID="detail-scroll"
          onContentSizeChange={() => {
            if (!scrollDownRef.current) return
            scrollDownRef.current = false
            scrollRef.current?.scrollToEnd?.({ animated: true })
          }}
          refreshControl={<RefreshControl refreshing={pulling} onRefresh={onPull} tintColor={colors.accent} colors={[colors.accent]} />}
          keyboardShouldPersistTaps="handled"
          keyboardDismissMode="on-drag"
          contentContainerStyle={[styles.content, { paddingBottom: spacing.xl * 2 + insets.bottom }]}
          style={{ backgroundColor: colors.bg }}
        >
          {body}
        </ScrollView>
      </KeyboardAvoidingView>
    </>
  )
}

// 작은 주황 배지 (실험 지원, 자가수정)
function Tag({ text }) {
  const colors = useColors()
  return (
    <View style={[styles.tag, { backgroundColor: colors.warnBg }]}>
      <Text style={[styles.tagText, { color: colors.warn }]}>{text}</Text>
    </View>
  )
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  content: { padding: spacing.lg, paddingBottom: spacing.xl * 2 },
  stack: { gap: spacing.md },
  self: { alignSelf: 'flex-start' },
  spinner: { marginTop: spacing.xl * 2 },
  headTop: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', gap: spacing.md },
  headBody: { flex: 1, minWidth: 0 },
  name: { fontSize: 18, fontWeight: '700' },
  meta: { fontSize: 13, marginTop: spacing.xs, lineHeight: 18 },
  badges: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm, marginVertical: spacing.sm },
  tag: { paddingHorizontal: 10, paddingVertical: 2, borderRadius: radius.pill },
  tagText: { fontSize: 12, fontWeight: '700' },
  strong: { fontSize: 15, fontWeight: '700' },
  stoppedRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: spacing.sm },
  stoppedText: { flexShrink: 1 },
  small: { fontSize: 13, lineHeight: 19 },
  bodyText: { fontSize: 14, lineHeight: 21 },
  code: { borderRadius: radius.sm, marginTop: spacing.sm },
  codeContent: { padding: spacing.md },
  codeText: { fontFamily: monoFont, fontSize: 12.5, lineHeight: 18 },
})
