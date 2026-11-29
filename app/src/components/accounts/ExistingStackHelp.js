import { useState } from 'react'
import { Pressable, StyleSheet, View } from 'react-native'
import { Text } from '../Text'
import { radius, spacing, useColors } from '../../theme'
import { Button } from '../ui'
import { stackListUrl } from '../../accounts/constants'
import { GuideError, Para, ShotField, TEMPLATE_FILE, useGuideActions } from './GuideParts'

export const STACK_NAME = 'deploy-wizard'
export const EXISTING_STACK_TITLE = `이미 ${STACK_NAME} 스택이 있으면 (업데이트)`

// 이미 만든 deploy-wizard 스택을 업데이트하는 안내 (웹 AwsStackGuide 의 ExistingStackHelp) - 접었다 펴는 도움말. 빠른 방법(standalone)과 직접 하기가 같은 글을 쓴다
// standalone(빠른 방법): 새 ExternalId 를 볼 곳이 이 안뿐이라 템플릿 받기 버튼과 TrustedAwsAccountId·ExternalId 복사 칸을 같이 두고 접어 둔다
// 직접 하기: 같은 값이 바로 위 3단계에 있으므로 칸 없이 그 값을 쓰라고만 하고 펼쳐 둔다
// 복사·템플릿 버튼 이름은 "업데이트용"을 붙여 직접 하기 3단계의 같은 버튼과 이름이 겹치지 않게 한다. 접근성 이름에 값은 넣지 않는다
export default function ExistingStackHelp({ setup, standalone }) {
  const colors = useColors()
  const actions = useGuideActions()
  const [open, setOpen] = useState(!standalone)
  const label = setup.label

  return (
    <View testID="existing-stack-help" style={styles.box}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${label} 기존 스택 업데이트 안내`}
        accessibilityHint="이미 만든 스택을 업데이트하는 방법을 펼치거나 접습니다"
        accessibilityState={{ expanded: open }}
        onPress={() => setOpen((v) => !v)}
        style={[styles.toggle, { borderColor: colors.border }]}
      >
        <Text style={[styles.toggleText, { color: colors.text }]}>{open ? '▾' : '▸'} {EXISTING_STACK_TITLE}</Text>
      </Pressable>
      {open && (
        <View style={styles.list}>
          <GuideError>{actions.error}</GuideError>
          <Para muted>"이미 존재합니다(already exists)" 오류가 나면: 이 AWS 계정에 전에 만든 {STACK_NAME} 스택이 남아 있는 것입니다. IAM 역할 이름이 계정 전체에서 하나로 정해져 있어 새 스택을 또 만들 수 없습니다. 새로 만들지 말고 기존 스택을 업데이트하세요.</Para>
          <Button label="스택 목록 열기" accessibilityLabel={`${label} 스택 목록 열기`} onPress={() => actions.open(stackListUrl(setup))} />
          <Para muted>{STACK_NAME} 선택 → [업데이트] → 직접 업데이트 → "기존 템플릿 교체" → "템플릿 파일 업로드"로 {standalone ? '' : '1단계에서 받은 '}{TEMPLATE_FILE} 올리기</Para>
          {standalone && <Button label="템플릿 받기" accessibilityLabel={`${label} 업데이트용 템플릿 받기`} onPress={() => actions.open(setup.template_download_url, { api: true })} />}
          <Para muted>파라미터의 TrustedAwsAccountId가 {standalone ? '아래 값' : '위 3단계의 값'}과 같은지 확인하고, ExternalId를 {standalone ? '아래의 새 값' : '위에서 복사한 새 값'}으로 바꾸세요 (예전 값이 남아 있으면 연결이 거절됩니다).</Para>
          {standalone && (
            <>
              <ShotField owner={label} name="업데이트용 TrustedAwsAccountId" label="TrustedAwsAccountId" value={setup.our_account_id} onCopy={actions.copy} />
              <ShotField owner={label} name="업데이트용 ExternalId" label="ExternalId (새 값)" value={setup.external_id} onCopy={actions.copy} />
              <GuideError>{actions.copyError}</GuideError>
              <Para muted>ExternalId는 지금 한 번만 보여줍니다. 이 창을 닫으면 다시 볼 수 없으니, 예전 값을 새 값으로 꼭 바꾸세요. 바꾼 뒤 위의 [연결 확인]을 누르세요.</Para>
            </>
          )}
          <Para muted>IAM 승인 체크 후 [전송] → UPDATE_COMPLETE 가 되면 {standalone ? '[연결 확인]을 누릅니다' : '[출력] 탭의 RoleArn 복사'}. 목록에 안 보이면 다른 리전에 있는 것이니 리전을 바꿔 가며 찾으세요.</Para>
        </View>
      )}
    </View>
  )
}

const styles = StyleSheet.create({
  box: { gap: spacing.sm },
  toggle: { minHeight: 44, justifyContent: 'center', paddingHorizontal: spacing.md, paddingVertical: spacing.sm, borderWidth: 1, borderRadius: radius.md },
  toggleText: { fontSize: 15, fontWeight: '600', lineHeight: 21 },
  list: { gap: spacing.sm },
})
