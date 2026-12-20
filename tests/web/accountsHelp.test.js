import test from 'node:test'
import assert from 'node:assert/strict'
import { HELP_TOPICS, helpCloseLabel, helpLabel, helpLines } from '../../features/accounts/ui/helpTopics.js'

test('도움말 항목마다 이름·제목·문단이 있고 이름이 겹치지 않는다', () => {
  const keys = Object.keys(HELP_TOPICS)
  assert.deepEqual(keys.sort(), ['awsNone', 'awsNoRole', 'blockPick', 'githubNone', 'page'].sort())
  for (const key of keys) {
    const entry = HELP_TOPICS[key]
    assert.ok(entry.topic.trim() && entry.title.trim(), key)
    assert.ok(entry.lines.length > 0 && entry.lines.every((line) => line.trim()), key)
  }
  const topics = keys.map((key) => HELP_TOPICS[key].topic)
  assert.equal(new Set(topics).size, topics.length)
})

test('버튼 이름은 도움말: <topic>, 닫기 이름은 도움말 닫기: <topic>', () => {
  assert.equal(helpLabel('blockPick'), '도움말: 블록 선택')
  assert.equal(helpCloseLabel('blockPick'), '도움말 닫기: 블록 선택')
  assert.equal(helpLabel('page'), '도움말: 계정 연결')
})

test('옮긴 글은 앱과 같은 문장 그대로다', () => {
  assert.deepEqual(helpLines('blockPick'), ['선택한 블록이 새 배포에서 미리 골라집니다.'])
  assert.deepEqual(helpLines('awsNone'), ['이 블록은 아직 AWS 연결 전입니다. 이 서버에서는 AWS 계정을 연결해야 이 블록으로 배포할 수 있습니다 (서버 운영자가 허락한 사용자만 연결 없이 배포할 수 있습니다).'])
  assert.deepEqual(helpLines('githubNone'), ['이 블록은 아직 GitHub 연결 전입니다. 연결하지 않으면 public 레포만 배포할 수 있습니다.'])
  assert.deepEqual(helpLines('awsNoRole'), ['역할 미등록 — 스택을 만들고 RoleArn을 넣으면 연결됩니다'])
  assert.match(helpLines('page')[0], /^블록 하나에 AWS 계정 하나와 GitHub 하나를 묶어 연결합니다\./)
  assert.match(helpLines('page')[0], /다른 AWS 계정에도 배포할 때만 블록을 추가하세요\.$/)
})

test('블록이 없을 때만 소개 도움말에 시작 안내가 붙는다', () => {
  assert.equal(helpLines('page', false).length, 1)
  const empty = helpLines('page', true)
  assert.equal(empty.length, 2)
  assert.match(empty[1], /^아직 블록이 없습니다 — 위 \[＋ 블록 추가\]로 시작하세요\./)
  assert.match(empty[1], /GitHub 연결은 private 레포를 쓸 때 필요합니다\.$/)
  // 다른 항목은 empty 여도 그대로
  assert.deepEqual(helpLines('blockPick', true), helpLines('blockPick', false))
})
