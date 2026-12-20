import { Linking, Platform, StyleSheet } from 'react-native'
import * as Clipboard from 'expo-clipboard'
import { StrictMode } from 'react'
import { SafeAreaProvider } from 'react-native-safe-area-context'
import { render, screen, fireEvent, act, within } from '@testing-library/react-native'
import { accountApi } from '../api'
import AwsGuide from '../components/accounts/AwsGuide'
import AwsUpdateGuide from '../components/accounts/AwsUpdateGuide'
import ExistingPicker from '../components/accounts/ExistingPicker'

// KeyboardAvoidingView 는 behavior 를 화면 요소로 내보내지 않으므로, 받은 속성을 기록하는 대체품을 쓴다
const mockKavProps = []
jest.mock('react-native/Libraries/Components/Keyboard/KeyboardAvoidingView', () => {
  const React = require('react')
  const { View } = require('react-native')
  return {
    __esModule: true,
    default: (props) => {
      mockKavProps.push(props)
      return React.createElement(View, { testID: props.testID, style: props.style }, props.children)
    },
  }
})
jest.mock('expo-clipboard', () => ({ setStringAsync: jest.fn() }))
jest.mock('../api', () => ({ BASE_URL: 'http://localhost:8081', accountApi: { connectAws: jest.fn(), lookupAws: jest.fn() } }))

const SECRET = 'EXT-9f3a7c1d-SECRET-VALUE'
const CONSOLE = 'https://ap-northeast-2.console.aws.amazon.com/cloudformation/home?region=ap-northeast-2#/stacks/create'
const SETUP = {
  a_id: 7, label: '운영 계정', external_id: SECRET, our_account_id: '111122223333',
  template_download_url: '/api/accounts/aws/template', stack_create_url: CONSOLE,
}
const STACKS = 'https://ap-northeast-2.console.aws.amazon.com/cloudformation/home?region=ap-northeast-2#/stacks'
const INFO = {
  a_id: 1, label: '운영 AWS', current_version: 0, latest_version: 2, update_needed: true, template_file_count: 0,
  template_download_url: '/api/accounts/aws/template', stack_list_url: STACKS, checked: false,
}

beforeEach(() => {
  mockKavProps.length = 0
  Clipboard.setStringAsync.mockReset().mockResolvedValue(true)
  accountApi.connectAws.mockReset()
  accountApi.lookupAws.mockReset().mockResolvedValue({ existing: null })
  jest.spyOn(Linking, 'openURL').mockReset().mockResolvedValue(true)
  jest.spyOn(console, 'error')
  jest.spyOn(console, 'warn')
})

afterEach(() => {
  const noisy = [...console.error.mock.calls, ...console.warn.mock.calls]
  jest.restoreAllMocks()
  expect(noisy).toEqual([])
})

const guide = (props = {}) => render(<AwsGuide setup={SETUP} busy={false} error="" onSubmit={jest.fn()} onClose={jest.fn()} {...props} />)

// 화면 트리에서 접근성 속성과 id 속성의 값을 모두 모은다
const a11yValues = () => {
  const out = []
  const walk = (node) => {
    if (!node || typeof node !== 'object') return
    if (Array.isArray(node)) return node.forEach(walk)
    for (const [k, v] of Object.entries(node.props || {})) {
      if (/^(accessibility|aria|testID|nativeID|href)/i.test(k)) out.push(String(JSON.stringify(v)))
    }
    walk(node.children)
  }
  walk(screen.toJSON())
  return out
}

describe('AWS 연결 안내 - 7단계', () => {
  test('일곱 단계의 제목이 웹과 같은 글로 보인다', async () => {
    await guide()
    expect(screen.getByText('역할 만들고 붙여넣기 — 운영 계정')).toBeTruthy()
    for (const t of [
      '템플릿 내려받기', '스택 생성 화면에서 파일 올리기', '스택 이름과 파라미터 넣기', '스택 옵션은 그대로 두고 [다음]',
      'IAM 승인을 체크하고 [전송]', '완료되면 [출력] 탭에서 RoleArn 복사', 'RoleArn 붙여넣고 [확인]',
    ]) expect(screen.getByText(t)).toBeTruthy()
    expect(screen.getAllByTestId('guide-step')).toHaveLength(7)
    expect(screen.getByText('ExternalId는 지금 한 번만 보여줍니다. 이 창을 닫으면 다시 볼 수 없습니다.')).toBeTruthy()
  })

  test('스택 이름, 계정 ID, ExternalId 값이 칸 옆에 보이고 각각 복사된다', async () => {
    await guide()
    expect(screen.getByText('deploy-wizard')).toBeTruthy()
    expect(screen.getByText('111122223333')).toBeTruthy()
    expect(screen.getByText(SECRET)).toBeTruthy()
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 스택 이름 복사' }))
    expect(Clipboard.setStringAsync).toHaveBeenLastCalledWith('deploy-wizard')
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 TrustedAwsAccountId 복사' }))
    expect(Clipboard.setStringAsync).toHaveBeenLastCalledWith('111122223333')
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 ExternalId 복사' }))
    expect(Clipboard.setStringAsync).toHaveBeenLastCalledWith(SECRET)
    expect(Clipboard.setStringAsync).toHaveBeenCalledTimes(3)
  })

  test('복사 칸 순서는 스택 이름, TrustedAwsAccountId, ExternalId (콘솔 파라미터 순서)', async () => {
    await guide()
    const names = screen.getAllByRole('button', { name: /복사$/ }).map((b) => b.props.accessibilityLabel)
    expect(names).toEqual(['운영 계정 스택 이름 복사', '운영 계정 TrustedAwsAccountId 복사', '운영 계정 ExternalId 복사'])
  })

  test('복사하면 그 버튼만 잠깐 복사됨으로 바뀐다', async () => {
    await guide()
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 ExternalId 복사' }))
    expect(await screen.findByRole('button', { name: '운영 계정 ExternalId 복사됨' })).toBeTruthy()
    expect(screen.getByRole('button', { name: '운영 계정 스택 이름 복사' })).toBeTruthy()
  })

  test('복사가 false 이거나 실패하면 복사됨으로 바꾸지 않고 값 없이 알린다', async () => {
    Clipboard.setStringAsync.mockResolvedValueOnce(false).mockRejectedValueOnce(new Error(`clipboard ${SECRET}`))
    await guide()
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 ExternalId 복사' }))
    expect(await screen.findByText('복사하지 못했습니다')).toBeTruthy()
    expect(screen.queryByText('복사됨')).toBeNull()
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 스택 이름 복사' }))
    expect(screen.getAllByText('복사하지 못했습니다')).toHaveLength(1)
    // 복사 버튼이 있는 3단계 안에 오류가 보인다 (맨 위로 되돌아가지 않아도 된다)
    expect(within(screen.getAllByTestId('guide-step')[2]).getByText('복사하지 못했습니다')).toBeTruthy()
    expect(screen.queryByText(new RegExp(`clipboard`))).toBeNull()
  })

  test('ExternalId 는 접근성 이름·힌트·id 어디에도 실리지 않는다', async () => {
    await guide()
    const values = a11yValues()
    expect(values.length).toBeGreaterThan(5)
    for (const v of values) expect(v).not.toContain(SECRET)
  })
})

describe('AWS 연결 안내 - 닫기 버튼과 StrictMode', () => {
  test('오른쪽 위 닫기는 나중에와 같이 닫고, 접근성 이름에 계정 이름이 있다', async () => {
    const onClose = jest.fn()
    await guide({ onClose })
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 안내 닫기' }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  test('닫기 버튼의 눌림 크기는 44 이상이다', async () => {
    await guide()
    const style = StyleSheet.flatten(screen.getByRole('button', { name: '운영 계정 안내 닫기' }).props.style)
    expect(style.minHeight).toBeGreaterThanOrEqual(44)
    expect(style.minWidth).toBeGreaterThanOrEqual(44)
  })

  test('열기 실패는 복사 단계 안이 아니라 맨 위에 보인다', async () => {
    Linking.openURL.mockRejectedValueOnce(new Error('x'))
    await guide()
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 콘솔 열기' }))
    expect(await screen.findByText('주소를 열 수 없습니다')).toBeTruthy()
    expect(within(screen.getAllByTestId('guide-step')[2]).queryByText('주소를 열 수 없습니다')).toBeNull()
  })

  test('StrictMode 에서도 복사와 주소 열기가 동작한다', async () => {
    await render(<StrictMode><AwsGuide setup={SETUP} busy={false} error="" onSubmit={jest.fn()} onClose={jest.fn()} /></StrictMode>)
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 ExternalId 복사' }))
    expect(await screen.findByRole('button', { name: '운영 계정 ExternalId 복사됨' })).toBeTruthy()
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 콘솔 열기' }))
    expect(Linking.openURL).toHaveBeenCalledWith(CONSOLE)
  })
})

describe('AWS 연결 안내 - 바깥 주소 열기', () => {
  test('콘솔 열기는 https 스택 생성 주소를 연다', async () => {
    await guide()
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 콘솔 열기' }))
    expect(Linking.openURL).toHaveBeenCalledWith(CONSOLE)
  })

  test('이미 스택이 있을 때: 안내 글이 보이고 스택 목록 열기는 같은 리전의 목록 주소를 연다', async () => {
    await guide()
    expect(screen.getByText(/"이미 존재합니다\(already exists\)" 오류가 나면/)).toBeTruthy()
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 스택 목록 열기' }))
    expect(Linking.openURL).toHaveBeenCalledWith(STACKS)
  })

  test('템플릿 받기는 상대 주소를 API 주소에 붙여 연다 (로컬 API 는 http 여도 된다)', async () => {
    await guide()
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 템플릿 받기' }))
    expect(Linking.openURL).toHaveBeenCalledWith('http://localhost:8081/api/accounts/aws/template')
  })

  test.each([
    ['http 주소', 'http://evil.example/cloudformation'],
    ['javascript 주소', 'javascript:alert(1)'],
    ['공백 앞붙은 주소', ' https://evil.example'],
    ['호스트 없는 https', 'https://'],
    ['없는 주소', undefined],
  ])('콘솔 열기: %s 는 열지 않고 알린다', async (_name, url) => {
    await guide({ setup: { ...SETUP, stack_create_url: url } })
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 콘솔 열기' }))
    expect(Linking.openURL).not.toHaveBeenCalled()
    expect(await screen.findByText('주소를 열 수 없습니다')).toBeTruthy()
  })

  test.each([
    ['다른 호스트의 http 주소', 'http://evil.example/api/accounts/aws/template'],
    ['API 주소로 시작하는 다른 호스트', 'http://localhost:8081.evil.example/x'],
    ['프로토콜 상대 주소', '//evil.example/x'],
    ['javascript 주소', 'javascript:alert(1)'],
  ])('템플릿 받기: %s 는 열지 않는다', async (_name, url) => {
    await guide({ setup: { ...SETUP, template_download_url: url } })
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 템플릿 받기' }))
    expect(Linking.openURL).not.toHaveBeenCalled()
    expect(await screen.findByText('주소를 열 수 없습니다')).toBeTruthy()
  })

  test('템플릿 받기: 절대 https 주소는 그대로 연다', async () => {
    await guide({ setup: { ...SETUP, template_download_url: 'https://wizard.example/api/accounts/aws/template' } })
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 템플릿 받기' }))
    expect(Linking.openURL).toHaveBeenCalledWith('https://wizard.example/api/accounts/aws/template')
  })

  test('열기가 거부되면 알린다', async () => {
    Linking.openURL.mockRejectedValue(new Error('no browser'))
    await guide()
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 콘솔 열기' }))
    expect(await screen.findByText('주소를 열 수 없습니다')).toBeTruthy()
  })
})

describe('AWS 연결 안내 - RoleArn 등록', () => {
  const ARN = 'arn:aws:iam::222222222222:role/DeployWizardCrossAccountRole'
  const input = () => screen.getByPlaceholderText('arn:aws:iam::...:role/DeployWizardCrossAccountRole')

  test('빈 값이나 공백뿐이면 확인이 잠겨 있다', async () => {
    const onSubmit = jest.fn()
    await guide({ onSubmit })
    const ok = () => screen.getByRole('button', { name: '운영 계정 역할 ARN 확인' })
    expect(ok()).toBeDisabled()
    await fireEvent.changeText(input(), '   ')
    expect(ok()).toBeDisabled()
    await fireEvent.press(ok())
    expect(onSubmit).not.toHaveBeenCalled()
  })

  test('앞뒤 공백을 지우고 한 번 보낸다', async () => {
    const onSubmit = jest.fn()
    await guide({ onSubmit })
    await fireEvent.changeText(input(), `  ${ARN}\n`)
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 역할 ARN 확인' }))
    expect(onSubmit).toHaveBeenCalledTimes(1)
    expect(onSubmit).toHaveBeenCalledWith(ARN)
  })

  test('작업 중이면 확인을 눌러도 보내지 않는다', async () => {
    const onSubmit = jest.fn()
    await guide({ onSubmit, busy: true })
    await fireEvent.changeText(input(), ARN)
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 역할 ARN 확인' }))
    expect(onSubmit).not.toHaveBeenCalled()
  })

  test('키보드의 완료 키도 같은 규칙으로 한 번만 보낸다', async () => {
    const onSubmit = jest.fn()
    await guide({ onSubmit })
    await fireEvent(input(), 'submitEditing')
    expect(onSubmit).not.toHaveBeenCalled()
    await fireEvent.changeText(input(), ` ${ARN} `)
    await fireEvent(input(), 'submitEditing')
    expect(onSubmit).toHaveBeenCalledWith(ARN)
  })

  test('서버가 거절한 메시지를 안내 안에서 보여 준다', async () => {
    await guide({ error: '역할을 빌릴 수 없습니다' })
    expect(screen.getByText('역할을 빌릴 수 없습니다')).toBeTruthy()
  })

  test('나중에와 뒤로 가기(onRequestClose)는 닫는다', async () => {
    const onClose = jest.fn()
    await guide({ onClose })
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 안내 나중에' }))
    expect(onClose).toHaveBeenCalledTimes(1)
    await fireEvent(screen.getByTestId('guide-modal'), 'requestClose')
    expect(onClose).toHaveBeenCalledTimes(2)
    expect(screen.getByText('[나중에]를 눌러도 연결은 대기 상태로 남습니다. 다만 ExternalId는 다시 볼 수 없으니, 스택을 만든 뒤에 닫으세요.')).toBeTruthy()
  })

  test('긴 입력도 줄바꿈되고 스크롤은 탭을 놓치지 않는다', async () => {
    await guide()
    const scroll = screen.getByTestId('guide-scroll')
    expect(scroll.props.keyboardShouldPersistTaps).toBe('handled')
  })

  test('안드로이드에서는 안내 전체를 KeyboardAvoidingView(height) 가 감싼다 (기기에서는 확인하지 못했다)', async () => {
    jest.replaceProperty(Platform, 'OS', 'android')
    await guide()
    expect(mockKavProps[mockKavProps.length - 1].behavior).toBe('height')
  })
})

describe('안내 창 - 상태 표시줄 여백 (최종 검토 1)', () => {
  const METRICS = { frame: { x: 0, y: 0, width: 390, height: 844 }, insets: { top: 24, left: 0, right: 0, bottom: 0 } }
  const topPadding = () => StyleSheet.flatten(mockKavProps[mockKavProps.length - 1].style).paddingTop

  test('안드로이드에서 제목 줄 위 여백은 안전 영역 위쪽 값이다', async () => {
    jest.replaceProperty(Platform, 'OS', 'android')
    await render(
      <SafeAreaProvider initialMetrics={METRICS}>
        <AwsGuide setup={SETUP} busy={false} error="" onSubmit={jest.fn()} onClose={jest.fn()} />
      </SafeAreaProvider>,
    )
    expect(topPadding()).toBe(24)
  })

  test('스택 업데이트 안내도 같은 틀이라 같은 여백이다', async () => {
    jest.replaceProperty(Platform, 'OS', 'android')
    await render(
      <SafeAreaProvider initialMetrics={METRICS}>
        <AwsUpdateGuide info={INFO} busy={false} error="" onCheck={jest.fn()} onClose={jest.fn()} />
      </SafeAreaProvider>,
    )
    expect(topPadding()).toBe(24)
  })

  test('웹에서는 여백을 더하지 않는다', async () => {
    jest.replaceProperty(Platform, 'OS', 'web')
    await render(
      <SafeAreaProvider initialMetrics={METRICS}>
        <AwsGuide setup={SETUP} busy={false} error="" onSubmit={jest.fn()} onClose={jest.fn()} />
      </SafeAreaProvider>,
    )
    expect(topPadding()).toBe(0)
  })
})

describe('AWS 연결 안내 - 이어서 하기', () => {
  test('ExternalId 없이 RoleArn 만 받는다', async () => {
    await guide({ setup: { a_id: 7, label: '운영 계정' }, resume: true })
    expect(screen.getByText(/ExternalId는 처음 한 번만 보여주기 때문에 다시 볼 수 없습니다/)).toBeTruthy()
    expect(screen.getAllByTestId('guide-step')).toHaveLength(1)
    expect(screen.queryByText('ExternalId')).toBeNull()
    expect(screen.queryByRole('button', { name: /복사/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /콘솔 열기/ })).toBeNull()
    expect(screen.getByText('RoleArn 붙여넣고 [확인]')).toBeTruthy()
  })
})

describe('스택 업데이트 안내', () => {
  const update = (props = {}) => render(<AwsUpdateGuide info={INFO} busy={false} error="" onCheck={jest.fn()} onClose={jest.fn()} {...props} />)

  test('버전과 다섯 단계가 웹과 같은 글로 보인다', async () => {
    await update()
    expect(screen.getByText('스택 업데이트 — 운영 AWS')).toBeTruthy()
    expect(screen.getByText(/지금 연결된 역할은 예전 권한\(버전 0\)이라/)).toBeTruthy()
    expect(screen.getByText(/최신 템플릿\(버전 2\)으로 스택을 한 번 업데이트하면 됩니다/)).toBeTruthy()
    for (const t of [
      '최신 템플릿 내려받기', '콘솔에서 스택을 고르고 [업데이트]', '기존 템플릿을 새 파일로 교체',
      '파라미터와 옵션은 그대로 [다음]', 'IAM 승인을 체크하고 [전송]',
    ]) expect(screen.getByText(t)).toBeTruthy()
    expect(screen.getAllByTestId('guide-step')).toHaveLength(5)
  })

  test('템플릿 받기와 스택 목록 열기', async () => {
    await update()
    await fireEvent.press(screen.getByRole('button', { name: '운영 AWS 템플릿 받기' }))
    expect(Linking.openURL).toHaveBeenLastCalledWith('http://localhost:8081/api/accounts/aws/template')
    await fireEvent.press(screen.getByRole('button', { name: '운영 AWS 스택 목록 열기' }))
    expect(Linking.openURL).toHaveBeenLastCalledWith(STACKS)
  })

  test('스택 목록이 https 가 아니면 열지 않고 알린다', async () => {
    await update({ info: { ...INFO, stack_list_url: 'http://evil.example/stacks' } })
    await fireEvent.press(screen.getByRole('button', { name: '운영 AWS 스택 목록 열기' }))
    expect(Linking.openURL).not.toHaveBeenCalledWith('http://evil.example/stacks')
    expect(await screen.findByText('주소를 열 수 없습니다')).toBeTruthy()
  })

  test('업데이트 확인은 작업 중이면 잠기고, 아직이면 웹과 같은 글을 보인다', async () => {
    const onCheck = jest.fn()
    const view = await update({ onCheck, busy: true })
    expect(screen.getByRole('button', { name: '운영 AWS 업데이트 확인' })).toBeDisabled()
    await view.rerender(<AwsUpdateGuide info={{ ...INFO, checked: true }} busy={false} error="" onCheck={onCheck} onClose={jest.fn()} />)
    expect(screen.getByText('아직 예전 버전(0)입니다. 스택 상태가 UPDATE_COMPLETE 인지 확인한 뒤 다시 눌러 주세요.')).toBeTruthy()
    await fireEvent.press(screen.getByRole('button', { name: '운영 AWS 업데이트 확인' }))
    expect(onCheck).toHaveBeenCalledTimes(1)
  })

  test('오른쪽 위 닫기도 닫는다', async () => {
    const onClose = jest.fn()
    await update({ onClose })
    await fireEvent.press(screen.getByRole('button', { name: '운영 AWS 업데이트 안내 닫기' }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  test('나중에는 닫고 서버 오류는 안내 안에 보인다', async () => {
    const onClose = jest.fn()
    await update({ onClose, error: '확인하지 못했습니다' })
    expect(screen.getByText('확인하지 못했습니다')).toBeTruthy()
    await fireEvent.press(screen.getByRole('button', { name: '운영 AWS 업데이트 안내 나중에' }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })
})

describe('ExistingPicker', () => {
  const items = [
    { key: 5, title: '개발 계정', subtitle: '연결됨 · 계정 111111111111' },
    { key: 6, title: '아주 긴 이름의 계정 '.repeat(5).trim(), subtitle: '역할 등록 대기' },
  ]

  test('목록을 보이고 누른 항목을 알린다', async () => {
    const onPick = jest.fn()
    await render(<ExistingPicker title="운영 계정에 이을 AWS 계정" items={items} onPick={onPick} onClose={jest.fn()} />)
    expect(screen.getByText('운영 계정에 이을 AWS 계정')).toBeTruthy()
    expect(screen.getByText('연결됨 · 계정 111111111111')).toBeTruthy()
    await fireEvent.press(screen.getByText('개발 계정'))
    expect(onPick).toHaveBeenCalledWith(items[0])
  })

  test('버튼 이름에 제목이 들어가고, 닫기와 뒤로 가기는 닫는다', async () => {
    const onClose = jest.fn()
    await render(<ExistingPicker title="운영 계정에 이을 AWS 계정" items={items} onPick={jest.fn()} onClose={onClose} />)
    expect(screen.getByRole('button', { name: '운영 계정에 이을 AWS 계정: 개발 계정, 연결됨 · 계정 111111111111' })).toBeTruthy()
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정에 이을 AWS 계정 닫기' }))
    await fireEvent(screen.getByTestId('picker-modal'), 'requestClose')
    expect(onClose).toHaveBeenCalledTimes(2)
  })

  test('작업 중(busy)이면 항목을 눌러도 알리지 않는다 (최종 검토 4)', async () => {
    const onPick = jest.fn()
    await render(<ExistingPicker title="고르기" items={items} busy onPick={onPick} onClose={jest.fn()} />)
    const item = screen.getByRole('button', { name: '고르기: 개발 계정, 연결됨 · 계정 111111111111' })
    expect(item).toBeDisabled()
    await fireEvent.press(screen.getByText('개발 계정'))
    expect(onPick).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: '고르기 닫기' })).toBeEnabled()
  })

  test('작업 중이 아니면 항목을 누를 수 있다', async () => {
    await render(<ExistingPicker title="고르기" items={items} busy={false} onPick={jest.fn()} onClose={jest.fn()} />)
    expect(screen.getByRole('button', { name: '고르기: 개발 계정, 연결됨 · 계정 111111111111' })).toBeEnabled()
  })

  test('항목이 많으면 안에서 스크롤한다', async () => {
    await render(<ExistingPicker title="고르기" items={items} onPick={jest.fn()} onClose={jest.fn()} />)
    expect(screen.getByTestId('picker-list').props.keyboardShouldPersistTaps).toBe('handled')
  })
})

describe('AWS 연결 안내 - 빠른 방법 (퀵 생성)', () => {
  const QUICK = `https://ap-northeast-2.console.aws.amazon.com/cloudformation/home?region=ap-northeast-2#/stacks/create/review?templateURL=x&param_ExternalId=${SECRET}`
  const QSETUP = { ...SETUP, quick_create_url: QUICK }
  const ARN_INPUT = 'arn:aws:iam::...:role/DeployWizardCrossAccountRole'
  const number = () => screen.getByPlaceholderText('1234-5678-9012')
  const check = () => screen.getByRole('button', { name: '운영 계정 연결 확인' })
  const pending = () => ({ a_id: 7, label: '운영 계정', status: 'pending', aws_account_id: null })
  const verified = () => ({ a_id: 7, label: '운영 계정', status: 'verified', aws_account_id: '123456789012' })
  const err = (message, status) => Object.assign(new Error(message), { status })
  const tick = (ms) => act(async () => { await jest.advanceTimersByTimeAsync(ms) })
  const press = async (button) => { await fireEvent.press(button); await tick(0) }

  beforeEach(() => jest.useFakeTimers())
  afterEach(() => jest.useRealTimers())

  test('quick_create_url 이 없으면 빠른 방법 없이 예전 7단계 그대로다', async () => {
    await guide({ setup: { ...SETUP, quick_create_url: null } })
    expect(screen.queryByText('빠른 방법')).toBeNull()
    expect(screen.queryByRole('button', { name: '운영 계정 직접 하기' })).toBeNull()
    expect(screen.getAllByTestId('guide-step')).toHaveLength(7)
    expect(screen.getByRole('button', { name: '운영 계정 역할 ARN 확인' })).toBeTruthy()
  })

  test('https 가 아닌 quick_create_url 은 쓰지 않는다', async () => {
    await guide({ setup: { ...SETUP, quick_create_url: 'http://evil.example/x' } })
    expect(screen.queryByText('빠른 방법')).toBeNull()
    expect(screen.getAllByTestId('guide-step')).toHaveLength(7)
  })

  test('있으면 빠른 방법이 맨 위에 오고, 직접 하기는 접혀 있다 (확인 버튼도 같이 숨는다)', async () => {
    await guide({ setup: QSETUP })
    expect(screen.getByText('빠른 방법')).toBeTruthy()
    expect(screen.getAllByTestId('guide-step')).toHaveLength(3)
    expect(screen.getByText('AWS 계정 번호 넣기')).toBeTruthy()
    expect(screen.queryByPlaceholderText(ARN_INPUT)).toBeNull()
    expect(screen.queryByText('템플릿 내려받기')).toBeNull()
    expect(screen.queryByRole('button', { name: '운영 계정 역할 ARN 확인' })).toBeNull()
    expect(screen.getByRole('button', { name: '운영 계정 안내 나중에' })).toBeTruthy()
    expect(screen.getByRole('button', { name: '운영 계정 직접 하기' }).props.accessibilityState).toMatchObject({ expanded: false })
  })

  test('직접 하기를 펼치면 예전 7단계와 RoleArn 확인이 보이고, 접으면 다시 숨는다', async () => {
    await guide({ setup: QSETUP })
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 직접 하기' }))
    expect(screen.getAllByTestId('guide-step')).toHaveLength(3 + 7)
    expect(screen.getByText('템플릿 내려받기')).toBeTruthy()
    expect(screen.getByPlaceholderText(ARN_INPUT)).toBeTruthy()
    expect(screen.getByRole('button', { name: '운영 계정 역할 ARN 확인' })).toBeTruthy()
    expect(screen.getByRole('button', { name: '운영 계정 직접 하기' }).props.accessibilityState).toMatchObject({ expanded: true })
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 직접 하기' }))
    expect(screen.queryByText('템플릿 내려받기')).toBeNull()
  })

  test('직접 하기 안의 RoleArn 등록은 예전과 같이 동작한다', async () => {
    const onSubmit = jest.fn()
    await guide({ setup: QSETUP, onSubmit })
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 직접 하기' }))
    await fireEvent.changeText(screen.getByPlaceholderText(ARN_INPUT), ' arn:aws:iam::222222222222:role/DeployWizardCrossAccountRole ')
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 역할 ARN 확인' }))
    expect(onSubmit).toHaveBeenCalledWith('arn:aws:iam::222222222222:role/DeployWizardCrossAccountRole')
  })

  test('이어서 하기(resume)에는 빠른 방법이 없다', async () => {
    await guide({ setup: { a_id: 7, label: '운영 계정', quick_create_url: QUICK }, resume: true })
    expect(screen.queryByText('빠른 방법')).toBeNull()
    expect(screen.getAllByTestId('guide-step')).toHaveLength(1)
  })

  test('AWS에서 만들기는 퀵 생성 주소를 연다 (https 만)', async () => {
    await guide({ setup: QSETUP })
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 AWS에서 만들기' }))
    expect(Linking.openURL).toHaveBeenCalledWith(QUICK)
    expect(screen.getByText(/IAM 리소스 생성 승인을 체크하고 \[스택 생성\]을 누릅니다/)).toBeTruthy()
  })

  test('AWS에서 만들기: 번호가 올바르면 열자마자 연결 확인도 저절로 시작하고, 번호가 없으면 열기만 한다', async () => {
    accountApi.connectAws.mockResolvedValue(pending())
    await guide({ setup: QSETUP })
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 AWS에서 만들기' }))
    expect(accountApi.connectAws).not.toHaveBeenCalled()
    await fireEvent.changeText(number(), '1234-5678-9012')
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 AWS에서 만들기' }))
    expect(Linking.openURL).toHaveBeenCalledWith(QUICK)
    expect(accountApi.connectAws).toHaveBeenCalledWith(7, '123456789012')
    expect(check()).toBeDisabled()
  })

  test('auto_connect 설정: 번호를 비워 두고도 연결 확인이 열리고, 번호 없이(null) 서버에 묻는다', async () => {
    accountApi.connectAws.mockResolvedValue(pending())
    await guide({ setup: { ...QSETUP, auto_connect: true } })
    expect(screen.getByText('AWS 계정 번호 (비워 둬도 됩니다)')).toBeTruthy()
    expect(check()).not.toBeDisabled()
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 AWS에서 만들기' }))
    expect(Linking.openURL).toHaveBeenCalledWith(QUICK)
    expect(accountApi.connectAws).toHaveBeenCalledWith(7, null)
  })

  test('auto_connect 설정이어도 번호를 반쯤 넣었으면 확인이 잠긴다', async () => {
    await guide({ setup: { ...QSETUP, auto_connect: true } })
    await fireEvent.changeText(number(), '1234')
    expect(check()).toBeDisabled()
  })

  test('열기가 거부되면 그 단계 안에 알린다', async () => {
    Linking.openURL.mockRejectedValueOnce(new Error('x'))
    await guide({ setup: QSETUP })
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 AWS에서 만들기' }))
    expect(await screen.findByText('주소를 열 수 없습니다')).toBeTruthy()
    expect(within(screen.getAllByTestId('guide-step')[1]).getByText('주소를 열 수 없습니다')).toBeTruthy()
  })

  test('계정 번호가 12자리 숫자가 아니면 연결 확인이 잠기고 안내가 보인다', async () => {
    await guide({ setup: QSETUP })
    expect(check()).toBeDisabled()
    await fireEvent.changeText(number(), '1234-5678')
    expect(check()).toBeDisabled()
    expect(screen.getByText('숫자 12자리여야 합니다 (지금 8자리)')).toBeTruthy()
    await fireEvent.changeText(number(), '1234abcd5678')
    expect(screen.getByText('계정 번호는 숫자 12자리입니다 (공백·하이픈은 알아서 뺍니다)')).toBeTruthy()
    await fireEvent.press(check())
    expect(accountApi.connectAws).not.toHaveBeenCalled()
    await fireEvent.changeText(number(), '1234-5678-9012')
    expect(check()).toBeEnabled()
    expect(screen.queryByText(/숫자 12자리/)).toBeNull()
  })

  test('연결 확인: 하이픈을 뺀 번호로 바로 한 번 부르고, pending 이면 기다리는 글과 5초마다 다시 부른다', async () => {
    accountApi.connectAws.mockResolvedValue(pending())
    await guide({ setup: QSETUP })
    await fireEvent.changeText(number(), '1234-5678-9012')
    await press(check())
    expect(accountApi.connectAws).toHaveBeenCalledTimes(1)
    expect(accountApi.connectAws).toHaveBeenCalledWith(7, '123456789012')
    expect(screen.getByText('스택이 만들어지길 기다리는 중…')).toBeTruthy()
    expect(check()).toBeDisabled()
    await tick(5000)
    expect(accountApi.connectAws).toHaveBeenCalledTimes(2)
    await tick(5000)
    expect(accountApi.connectAws).toHaveBeenCalledTimes(3)
    // 기다리는 동안 번호 칸은 잠긴다
    expect(number().props.editable).toBe(false)
  })

  test('verified 가 오면 연결된 행으로 onConnected 를 한 번 부르고 반복을 멈춘다', async () => {
    const onConnected = jest.fn()
    accountApi.connectAws.mockResolvedValueOnce(pending()).mockResolvedValue(verified())
    await guide({ setup: QSETUP, onConnected })
    await fireEvent.changeText(number(), '123456789012')
    await press(check())
    expect(onConnected).not.toHaveBeenCalled()
    await tick(5000)
    expect(onConnected).toHaveBeenCalledTimes(1)
    expect(onConnected).toHaveBeenCalledWith(verified())
    expect(screen.getByText('연결을 확인했습니다')).toBeTruthy()
    await tick(60000)
    expect(accountApi.connectAws).toHaveBeenCalledTimes(2)
  })

  test('4xx 는 서버 메시지를 보이고 멈춘다 - 다시 누를 수 있다', async () => {
    accountApi.connectAws.mockRejectedValueOnce(err('역할을 찾았지만 ExternalId 가 맞지 않습니다', 400)).mockResolvedValue(pending())
    await guide({ setup: QSETUP })
    await fireEvent.changeText(number(), '123456789012')
    await press(check())
    expect(screen.getByText('역할을 찾았지만 ExternalId 가 맞지 않습니다')).toBeTruthy()
    await tick(60000)
    expect(accountApi.connectAws).toHaveBeenCalledTimes(1)
    expect(check()).toBeEnabled()
    await press(check())
    expect(accountApi.connectAws).toHaveBeenCalledTimes(2)
    expect(screen.queryByText('역할을 찾았지만 ExternalId 가 맞지 않습니다')).toBeNull()
  })

  test('503 은 메시지를 보이고 5초 뒤 다시 해서 이어서 연결된다', async () => {
    const onConnected = jest.fn()
    accountApi.connectAws.mockRejectedValueOnce(err('AWS 가 잠시 응답하지 않습니다', 503)).mockResolvedValue(verified())
    await guide({ setup: QSETUP, onConnected })
    await fireEvent.changeText(number(), '123456789012')
    await press(check())
    expect(screen.getByText('AWS 가 잠시 응답하지 않습니다 — 5초 뒤 다시 확인합니다')).toBeTruthy()
    await tick(5000)
    expect(accountApi.connectAws).toHaveBeenCalledTimes(2)
    expect(onConnected).toHaveBeenCalledWith(verified())
  })

  test('5분 동안 pending 이면 안내를 보이고 멈춘다', async () => {
    accountApi.connectAws.mockResolvedValue(pending())
    await guide({ setup: QSETUP })
    await fireEvent.changeText(number(), '123456789012')
    await press(check())
    await tick(5 * 60 * 1000)
    expect(screen.getByText(/5분이 지나도 연결을 확인하지 못했습니다/)).toBeTruthy()
    const calls = accountApi.connectAws.mock.calls.length
    await tick(60000)
    expect(accountApi.connectAws).toHaveBeenCalledTimes(calls)
  })

  test('그만 기다리기는 반복을 멈추고 다시 시작할 수 있게 한다', async () => {
    accountApi.connectAws.mockResolvedValue(pending())
    await guide({ setup: QSETUP })
    await fireEvent.changeText(number(), '123456789012')
    await press(check())
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 그만 기다리기' }))
    await tick(60000)
    expect(accountApi.connectAws).toHaveBeenCalledTimes(1)
    expect(screen.queryByText('스택이 만들어지길 기다리는 중…')).toBeNull()
    expect(check()).toBeEnabled()
  })

  test('안내가 사라지면(닫힘) 반복이 멈추고 늦게 온 응답은 버려진다', async () => {
    let resolve
    accountApi.connectAws.mockReturnValueOnce(new Promise((r) => { resolve = r })).mockResolvedValue(pending())
    const onConnected = jest.fn()
    const view = await guide({ setup: QSETUP, onConnected })
    await fireEvent.changeText(number(), '123456789012')
    await press(check())
    expect(accountApi.connectAws).toHaveBeenCalledTimes(1)
    await view.unmount()
    await act(async () => { resolve(verified()) })
    await tick(60000)
    expect(onConnected).not.toHaveBeenCalled()
    expect(accountApi.connectAws).toHaveBeenCalledTimes(1)
  })

  test('기다리는 중에 닫아도 예약된 확인이 남지 않는다', async () => {
    accountApi.connectAws.mockResolvedValue(pending())
    const view = await guide({ setup: QSETUP })
    await fireEvent.changeText(number(), '123456789012')
    await press(check())
    await view.unmount()
    await tick(60000)
    expect(accountApi.connectAws).toHaveBeenCalledTimes(1)
  })

  const HELP = '운영 계정 기존 스택 업데이트 안내'
  const openHelp = () => fireEvent.press(screen.getByRole('button', { name: HELP }))

  test('기존 스택 (업데이트) 안내가 직접 하기 밖에 접힌 채로 있고 단계 수에 들어가지 않는다', async () => {
    await guide({ setup: QSETUP })
    expect(screen.getByRole('button', { name: HELP }).props.accessibilityState).toMatchObject({ expanded: false })
    expect(screen.getByText('▸ 기존 deploy-wizard 스택 (업데이트)')).toBeTruthy()
    expect(screen.queryByText(SECRET)).toBeNull()
    expect(screen.getAllByTestId('guide-step')).toHaveLength(3)
    await openHelp()
    expect(screen.getByRole('button', { name: HELP }).props.accessibilityState).toMatchObject({ expanded: true })
    expect(screen.getAllByTestId('guide-step')).toHaveLength(3)
  })

  test('펼치면 새 ExternalId 와 TrustedAwsAccountId 가 보이고 복사된다 (계정 ID 가 먼저)', async () => {
    await guide({ setup: QSETUP })
    await openHelp()
    expect(screen.getByText(SECRET)).toBeTruthy()
    expect(screen.getByText('111122223333')).toBeTruthy()
    const names = screen.getAllByRole('button', { name: /복사$/ }).map((b) => b.props.accessibilityLabel)
    expect(names).toEqual(['운영 계정 업데이트용 TrustedAwsAccountId 복사', '운영 계정 업데이트용 ExternalId 복사'])
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 업데이트용 TrustedAwsAccountId 복사' }))
    expect(Clipboard.setStringAsync).toHaveBeenLastCalledWith('111122223333')
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 업데이트용 ExternalId 복사' }))
    expect(Clipboard.setStringAsync).toHaveBeenLastCalledWith(SECRET)
    expect(await screen.findByRole('button', { name: '운영 계정 업데이트용 ExternalId 복사됨' })).toBeTruthy()
    expect(screen.getByText(/ExternalId는 지금 한 번만 보여줍니다/)).toBeTruthy()
    expect(screen.getByText(/위의 \[연결 확인\]을 누르세요/)).toBeTruthy()
  })

  test('펼친 안내의 스택 목록 열기와 템플릿 받기는 각각 주소를 연다', async () => {
    await guide({ setup: QSETUP })
    await openHelp()
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 스택 목록 열기' }))
    expect(Linking.openURL).toHaveBeenLastCalledWith(STACKS)
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 업데이트용 템플릿 받기' }))
    expect(Linking.openURL).toHaveBeenLastCalledWith('http://localhost:8081/api/accounts/aws/template')
  })

  test('복사 실패는 값 없이 안내 안에 알린다', async () => {
    Clipboard.setStringAsync.mockResolvedValueOnce(false)
    await guide({ setup: QSETUP })
    await openHelp()
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 업데이트용 ExternalId 복사' }))
    expect(await screen.findByText('복사하지 못했습니다')).toBeTruthy()
    expect(screen.queryByRole('button', { name: '운영 계정 업데이트용 ExternalId 복사됨' })).toBeNull()
  })

  test('직접 하기를 같이 펼쳐도 같은 이름의 버튼이 겹치지 않고 업데이트 안내는 한 번만 나온다', async () => {
    await guide({ setup: QSETUP })
    await openHelp()
    await fireEvent.press(screen.getByRole('button', { name: '운영 계정 직접 하기' }))
    expect(screen.getAllByRole('button', { name: '운영 계정 ExternalId 복사' })).toHaveLength(1)
    expect(screen.getAllByRole('button', { name: '운영 계정 TrustedAwsAccountId 복사' })).toHaveLength(1)
    expect(screen.getAllByRole('button', { name: '운영 계정 업데이트용 ExternalId 복사' })).toHaveLength(1)
    expect(screen.getAllByRole('button', { name: '운영 계정 스택 목록 열기' })).toHaveLength(1)
    expect(screen.getAllByRole('button', { name: '운영 계정 템플릿 받기' })).toHaveLength(1)
    expect(screen.getAllByText(/기존 deploy-wizard 스택 \(업데이트\)/).length).toBeGreaterThan(0)
    expect(screen.getByText(/이미 만든 deploy-wizard 스택이 있으면 위 "기존 deploy-wizard 스택 \(업데이트\)" 안내를 따르세요/)).toBeTruthy()
  })

  test('펼친 업데이트 안내에서도 ExternalId 와 계정 번호는 접근성 이름·힌트·id 어디에도 실리지 않는다', async () => {
    await guide({ setup: QSETUP })
    await openHelp()
    expect(screen.getByText(SECRET)).toBeTruthy()
    const values = a11yValues()
    expect(values.length).toBeGreaterThan(5)
    for (const v of values) {
      expect(v).not.toContain(SECRET)
      expect(v).not.toContain('111122223333')
    }
  })

  describe('같은 계정 번호로 이미 연결한 내 계정 안내', () => {
    const notice = () => screen.queryByTestId('existing-account-notice')
    const EXISTING = { a_id: 3, label: '내 운영 계정', status: 'verified' }

    test('12자리가 되고 400ms 뒤 번호를 한 번 묻고, 있으면 막지 않는 안내를 보인다', async () => {
      accountApi.lookupAws.mockResolvedValue({ existing: EXISTING })
      await guide({ setup: QSETUP })
      await fireEvent.changeText(number(), '1234-5678-9012')
      await tick(399)
      expect(accountApi.lookupAws).not.toHaveBeenCalled()
      expect(notice()).toBeNull()
      await tick(1)
      expect(accountApi.lookupAws).toHaveBeenCalledTimes(1)
      expect(accountApi.lookupAws).toHaveBeenCalledWith('123456789012')
      expect(notice()).toBeTruthy()
      expect(screen.getByText(/이 AWS 계정은 이미 '내 운영 계정' 으로 연결되어 있습니다 \(연결됨\)\./)).toBeTruthy()
      expect(screen.getByText(/새 ExternalId 로 바뀌어 기존 연결이 끊어집니다/)).toBeTruthy()
      expect(screen.getByText(/이 창을 닫고 계정 화면에서 \[선택\]하세요/)).toBeTruthy()
      // 막지 않는다 - 그래도 연결할 수 있다
      expect(check()).toBeEnabled()
      expect(number().props.editable).not.toBe(false)
    })

    test('찾은 계정이 지금 연결 중인 계정(setup.a_id)이면 안내하지 않는다', async () => {
      accountApi.lookupAws.mockResolvedValue({ existing: { ...EXISTING, a_id: 7 } })
      await guide({ setup: QSETUP })
      await fireEvent.changeText(number(), '123456789012')
      await tick(400)
      expect(accountApi.lookupAws).toHaveBeenCalledTimes(1)
      expect(notice()).toBeNull()
    })

    test('연결이 없으면 안내가 없다', async () => {
      await guide({ setup: QSETUP })
      await fireEvent.changeText(number(), '123456789012')
      await tick(400)
      expect(accountApi.lookupAws).toHaveBeenCalledTimes(1)
      expect(notice()).toBeNull()
    })

    test('12자리가 아니면 묻지 않는다', async () => {
      await guide({ setup: QSETUP })
      await fireEvent.changeText(number(), '1234-5678')
      await tick(2000)
      expect(accountApi.lookupAws).not.toHaveBeenCalled()
    })

    test('번호를 고치면 안내가 바로 사라지고, 늦게 온 이전 응답은 버려진다', async () => {
      let resolveOld
      accountApi.lookupAws.mockReturnValueOnce(new Promise((r) => { resolveOld = r })).mockResolvedValue({ existing: null })
      await guide({ setup: QSETUP })
      await fireEvent.changeText(number(), '111111111111')
      await tick(400)
      await fireEvent.changeText(number(), '222222222222')
      await tick(400)
      await act(async () => { resolveOld({ existing: EXISTING }) })
      expect(notice()).toBeNull()
    })

    test('안내가 떠 있다가 번호가 모자라지면 사라진다', async () => {
      accountApi.lookupAws.mockResolvedValue({ existing: EXISTING })
      await guide({ setup: QSETUP })
      await fireEvent.changeText(number(), '123456789012')
      await tick(400)
      expect(notice()).toBeTruthy()
      await fireEvent.changeText(number(), '12345678901')
      expect(notice()).toBeNull()
    })

    test('조회가 실패해도 안내도 오류도 보이지 않는다', async () => {
      accountApi.lookupAws.mockRejectedValue(Object.assign(new Error('서버 오류'), { status: 500 }))
      await guide({ setup: QSETUP })
      await fireEvent.changeText(number(), '123456789012')
      await tick(400)
      expect(accountApi.lookupAws).toHaveBeenCalledTimes(1)
      expect(notice()).toBeNull()
      expect(screen.queryByText('서버 오류')).toBeNull()
    })

    test('안내가 닫히면(언마운트) 예약도 늦게 온 응답도 버린다', async () => {
      let resolveLate
      accountApi.lookupAws.mockReturnValueOnce(new Promise((r) => { resolveLate = r }))
      const view = await guide({ setup: QSETUP })
      await fireEvent.changeText(number(), '123456789012')
      await tick(400)
      await view.unmount()
      await act(async () => { resolveLate({ existing: EXISTING }) })
      await tick(60000)
      expect(accountApi.lookupAws).toHaveBeenCalledTimes(1)

      accountApi.lookupAws.mockClear()
      const again = await guide({ setup: QSETUP })
      await fireEvent.changeText(number(), '123456789012')
      await again.unmount()
      await tick(60000)
      expect(accountApi.lookupAws).not.toHaveBeenCalled()
    })

    test('안내가 떠 있어도 연결 확인은 그대로 동작한다', async () => {
      accountApi.lookupAws.mockResolvedValue({ existing: EXISTING })
      accountApi.connectAws.mockResolvedValue(pending())
      await guide({ setup: QSETUP })
      await fireEvent.changeText(number(), '123456789012')
      await tick(400)
      expect(notice()).toBeTruthy()
      await press(check())
      expect(accountApi.connectAws).toHaveBeenCalledWith(7, '123456789012')
      // 확인하는 동안 번호는 그대로라 다시 묻지 않는다
      await tick(5000)
      expect(accountApi.lookupAws).toHaveBeenCalledTimes(1)
    })

    test('안내가 떠도 계정 번호는 안내 글·접근성 이름·힌트·id 어디에도 실리지 않는다', async () => {
      accountApi.lookupAws.mockResolvedValue({ existing: EXISTING })
      await guide({ setup: QSETUP })
      await fireEvent.changeText(number(), '123456789012')
      await tick(400)
      expect(notice()).toBeTruthy()
      expect(within(notice()).queryByText(/123456789012/)).toBeNull()
      const values = a11yValues()
      expect(values.length).toBeGreaterThan(5)
      for (const v of values) {
        expect(v).not.toContain(SECRET)
        expect(v).not.toContain('123456789012')
      }
    })
  })

  test('빠른 방법에서도 ExternalId 와 계정 번호는 접근성 이름·힌트·id 어디에도 실리지 않는다', async () => {
    await guide({ setup: QSETUP })
    await fireEvent.changeText(number(), '123456789012')
    const values = a11yValues()
    expect(values.length).toBeGreaterThan(5)
    for (const v of values) {
      expect(v).not.toContain(SECRET)
      expect(v).not.toContain('123456789012')
    }
  })
})
