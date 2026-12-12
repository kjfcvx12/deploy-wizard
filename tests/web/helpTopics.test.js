import test from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, readFileSync, readdirSync } from 'node:fs'
import { helpCloseLabel, helpLabel, helpLines, helpRegistryProblems } from '../../shared/ui/helpLogic.js'
import { HELP_TOPICS as ACCOUNTS } from '../../features/accounts/ui/helpTopics.js'
import { HELP_TOPICS as ADVICE } from '../../features/advice/ui/helpTopics.js'
import { HELP_TOPICS as AUTH, loginHelpLines } from '../../features/auth/ui/helpTopics.js'
import { HELP_TOPICS as DEPLOYS, STOPPED_COST_LINE, repoInputHelpLines } from '../../features/deploys/ui/helpTopics.js'
import { HELP_TOPICS as ENVVARS, envHelpLines } from '../../features/envvars/ui/helpTopics.js'
import { HELP_TOPICS as EXPLAINS } from '../../features/explains/ui/helpTopics.js'
import { HELP_TOPICS as GALLERY } from '../../features/gallery/ui/helpTopics.js'
import { HELP_TOPICS as INCIDENTS } from '../../features/incidents/ui/helpTopics.js'
import { HELP_TOPICS as NOTIFICATIONS } from '../../features/notifications/ui/helpTopics.js'
import { NOTIFICATION_KINDS, NOTIFICATION_KIND_LABEL, KIND_HINT, MAIL_HINT, PUSH_HINT_WEB } from '../../features/notifications/ui/constants.js'
import { HELP_TOPICS as PRICING, scalingHelpLines } from '../../features/pricing/ui/helpTopics.js'

const REGISTRIES = {
  accounts: ACCOUNTS, advice: ADVICE, auth: AUTH, deploys: DEPLOYS, envvars: ENVVARS,
  explains: EXPLAINS, gallery: GALLERY, incidents: INCIDENTS, notifications: NOTIFICATIONS, pricing: PRICING,
}

test('기능마다 도움말 항목은 이름·제목·문단이 비어 있지 않고 주제 이름이 겹치지 않는다', () => {
  for (const [name, topics] of Object.entries(REGISTRIES)) {
    assert.ok(Object.keys(topics).length > 0, name)
    assert.deepEqual(helpRegistryProblems(topics), [], name)
  }
})

test('규칙을 어긴 글 묶음은 문제로 잡힌다', () => {
  const bad = {
    a: { topic: '같음', title: '', lines: ['글'] },
    b: { topic: '같음', title: '제목', lines: [] },
    c: { topic: '다름', title: '제목', lines: ['  '] },
  }
  const problems = helpRegistryProblems(bad)
  assert.ok(problems.some((p) => p.startsWith('a: title')))
  assert.ok(problems.some((p) => p.startsWith('b: lines')))
  assert.ok(problems.some((p) => p.startsWith('b: topic 이 겹칩니다')))
  assert.ok(problems.some((p) => p.startsWith('c: 빈 문단')))
})

test('접근성 이름은 도움말: <topic>, 닫기는 도움말 닫기: <topic>이고 번호·비밀이 들어가지 않는다', () => {
  assert.equal(helpLabel(ADVICE, 'analysis'), '도움말: 분석 결과')
  assert.equal(helpCloseLabel(ADVICE, 'analysis'), '도움말 닫기: 분석 결과')
  for (const topics of Object.values(REGISTRIES)) {
    for (const key of Object.keys(topics)) assert.match(helpLabel(topics, key), /^도움말: \S/)
  }
})

test('helpLines 는 extra 가 참일 때만 extraLines 를 붙인다', () => {
  assert.equal(helpLines(AUTH, 'login').length, 1)
  assert.equal(helpLines(AUTH, 'login', true).length, 2)
  assert.deepEqual(helpLines(ADVICE, 'analysis', true), helpLines(ADVICE, 'analysis', false))
})

test('옮긴 글은 앱과 같은 문장 그대로다', () => {
  assert.deepEqual(ADVICE.analysis.lines, ['분석은 읽기만 합니다. 배포를 누르기 전에는 AWS에 아무것도 만들지 않습니다.'])
  assert.deepEqual(EXPLAINS.noChoice.lines, ['아무것도 누르지 않으면 그대로 둡니다. 자동으로 지우지 않습니다.'])
  assert.deepEqual(INCIDENTS.noChoice.lines, ['아무것도 누르지 않으면 그대로 둡니다. 마법사가 자동으로 지우거나 바꾸지 않습니다.'])
  assert.deepEqual(DEPLOYS.stopped.lines, ['컨테이너와 주소는 내려갔습니다.'])
  assert.deepEqual(DEPLOYS.plannedHours.lines, ['넘기면 알림만 보냅니다. 자동으로 끄지 않습니다. 비워 두면 예정 시간 없이 계속 쓰는 것으로 봅니다.'])
  assert.deepEqual(DEPLOYS.settingsSave.lines, ['스위치는 누르는 즉시 저장되고, 예정 사용 시간은 [저장]을 눌러야 반영됩니다. 이미 진행 중인 배포에는 영향이 없습니다.'])
  assert.match(DEPLOYS.autoRedeploy.lines[0], /^이 레포의 배포 브랜치에 새 커밋이 올라오면 마법사가 다시 배포합니다\./)
  assert.match(DEPLOYS.autoRecover.lines[0], /직접 확인한 뒤에만 합니다\.$/)
  assert.deepEqual(PRICING.plannedHours.lines, ['정한 시간을 넘기면 알림만 보냅니다. 자동으로 끄지 않습니다.'])
  assert.deepEqual(AUTH.tokens.lines, ['Claude Code 같은 MCP 클라이언트가 이 계정으로 마법사를 쓰게 하는 토큰입니다. 원문은 만들 때 한 번만 보입니다.'])
  assert.deepEqual(AUTH.mcpRegister.lines, ['MCP 등록에는 아래 한 줄을 환경변수로 넣으세요.'])
  assert.deepEqual(NOTIFICATIONS.save.lines, ['끈 종류는 알림 목록에도 남지 않습니다. 변경은 누르는 즉시 저장됩니다.'])
})

test('알림 도움말은 constants.js 의 설명 글을 그대로 쓰고 종류마다 한 줄이다', () => {
  assert.deepEqual(NOTIFICATIONS.mail.lines, [MAIL_HINT])
  assert.deepEqual(NOTIFICATIONS.push.lines, [PUSH_HINT_WEB])
  assert.equal(NOTIFICATIONS.kinds.lines.length, NOTIFICATION_KINDS.length)
  NOTIFICATION_KINDS.forEach((kind, i) => {
    assert.equal(NOTIFICATIONS.kinds.lines[i], `${NOTIFICATION_KIND_LABEL[kind]} — ${KIND_HINT[kind]}`)
  })
})

test('새 배포 도움말: 브랜치 안내 + GitHub 연결 여부에 따른 안내', () => {
  const branch = '브랜치를 고르지 않으면 레포의 기본 브랜치를 분석합니다.'
  assert.deepEqual(repoInputHelpLines(false, 0), [branch, '지금은 public 레포만 됩니다 — private 레포는 위에서 GitHub 연결을 고르세요.'])
  assert.deepEqual(repoInputHelpLines(true, 0), [branch, 'GitHub 연결을 골랐으니 private 레포도 됩니다.'])
  assert.deepEqual(repoInputHelpLines(true, 3), [branch, 'GitHub 연결을 골랐으니 private 레포도 됩니다 — 입력창을 누르면 이 계정의 레포 3개가 목록으로 나옵니다.'])
})

test('환경변수 도움말: 변수가 하나도 없는 대기 상태에서는 머리말을 뺀다', () => {
  const [intro, missing] = ENVVARS.intro.lines
  assert.match(intro, /^코드에서 필요한 값을 찾았습니다\./)
  assert.deepEqual(envHelpLines(false), [intro, missing])
  assert.deepEqual(envHelpLines(true), [missing])
})

test('비용 도움말: 증설 안내는 서버 값으로 채우고 요금 경고는 옮기지 않는다', () => {
  assert.deepEqual(scalingHelpLines(10, 'CPU·메모리 사용률(%)은 1~100'), ['작업 개수는 1~10개까지.', '목표값: CPU·메모리 사용률(%)은 1~100.'])
  assert.ok(Object.values(PRICING).every((entry) => entry.lines.every((line) => !line.includes('요금도 늘어납니다'))))
})

test('로그인 도움말: 로그인 단추가 있을 때만 소개, 로그인 없이도 되는 서버면 안내가 더해진다', () => {
  const intro = 'Google 계정으로 로그인합니다. 허용된 계정만 들어올 수 있습니다.'
  const off = '로그인하지 않아도 쓸 수 있습니다. 로그인하면 내 정보와 개인 토큰을 관리할 수 있습니다.'
  assert.deepEqual(loginHelpLines(true, false), [intro])
  assert.deepEqual(loginHelpLines(true, true), [intro, off])
  assert.deepEqual(loginHelpLines(false, true), [off])
  assert.deepEqual(loginHelpLines(false, false), [])
})

test('갤러리 도움말: 목록·상세·공개 카드 세 주제', () => {
  assert.deepEqual(Object.keys(GALLERY).sort(), ['detail', 'list', 'publish'])
  assert.equal(helpLabel(GALLERY, 'publish'), '도움말: 갤러리 공개')
  assert.ok(GALLERY.publish.lines.some((line) => line.includes('끄면')))
})

test('문장·질문형 제목은 명사형으로 바뀌었다 (계정 도움말 제목 포함)', () => {
  assert.equal(ACCOUNTS.page.title, '계정 연결')
})

// 화면 소스(.jsx)를 읽어 옛 문장형 제목과 "?" 뒤로 옮긴 글이 다시 화면에 놓이지 않았는지 본다
const readUiSources = () => {
  const files = []
  const root = new URL('../../', import.meta.url)
  for (const dir of ['features', 'shared']) {
    for (const feature of dir === 'shared' ? [''] : readdirSync(new URL(`${dir}/`, root))) {
      const ui = new URL(`${dir}/${feature ? `${feature}/` : ''}ui/`, root)
      if (!existsSync(ui)) continue
      for (const name of readdirSync(ui)) if (name.endsWith('.jsx')) files.push([`${dir}/${feature}/ui/${name}`, readFileSync(new URL(name, ui), 'utf8')])
    }
  }
  return files
}

test('옛 문장·질문형 제목은 화면에 남지 않았다', () => {
  const old = ['왜 이렇게 추천했나', '이 변수는 어떤 종류인가요?', '계정 연결이란', '스택 업데이트가 필요합니다', '이 브라우저에서 로그아웃했습니다', '토큰을 만들었습니다']
  for (const [file, text] of readUiSources()) {
    for (const phrase of old) assert.ok(!text.includes(phrase), `${file}: ${phrase}`)
  }
})

test('"?" 뒤로 옮긴 설명 글은 화면 파일에 다시 놓이지 않았다', () => {
  const moved = [
    '분석은 읽기만 합니다', '코드에서 필요한 값을 찾았습니다', '자동으로 찾지 못한 변수가 있을 수 있습니다', '아무것도 누르지 않으면 그대로 둡니다',
    '정한 시간을 넘기면 알림만 보냅니다', '넘기면 알림만 보냅니다', '스위치는 누르는 즉시 저장되고', '끈 종류는 알림 목록에도',
    'Google 계정으로 로그인합니다', '로그인하지 않아도 쓸 수 있습니다', 'MCP 클라이언트가 이 계정으로', 'MCP 등록에는 아래 한 줄을',
    '이미지만 남겨 두었고', '브랜치를 고르지 않으면', '작업 개수는 1~',
  ]
  for (const [file, text] of readUiSources()) {
    for (const phrase of moved) assert.ok(!text.includes(phrase), `${file}: ${phrase}`)
  }
})

// 요금 문장은 "?" 뒤로 보내지 않는다 - 멈춘 상태 카드에 늘 보이고 앱과 같은 글이다
test('stopped-state cost sentence stays visible and matches the app', () => {
  assert.equal(STOPPED_COST_LINE, '이미지만 남겨 두었고(소액의 저장 요금), [다시 켜기]를 누르면 빌드 없이 같은 버전이 다시 뜹니다.')
  assert.ok(!DEPLOYS.stopped.lines.join(' ').includes('저장 요금'))
  const page = readFileSync(new URL('../../features/deploys/ui/DeployDetailPage.jsx', import.meta.url), 'utf8')
  assert.ok(page.includes('{STOPPED_COST_LINE}'))
})
