import test from 'node:test'
import assert from 'node:assert/strict'
import './useAlias.mjs'

const { filterCatalog } = await import('../../features/explains/ui/logic.js')

const ITEMS = [
  { id: 'a', summary: 'Docker 빌드가 실패했습니다.', cause: '이미지를 만들지 못했습니다.', actions: ['로그를 확인합니다.', 'Dockerfile 을 고칩니다.'] },
  { id: 'b', summary: '포트가 열리지 않습니다.', cause: 'PORT 환경변수를 읽지 않았습니다.', actions: ['앱이 0.0.0.0 에서 듣는지 봅니다.'] },
]

test('filterCatalog: empty or blank query returns everything', () => {
  assert.equal(filterCatalog(ITEMS, '').length, 2)
  assert.equal(filterCatalog(ITEMS, '   ').length, 2)
  assert.equal(filterCatalog(ITEMS, undefined).length, 2)
})

test('filterCatalog: matches summary, cause and actions, case-insensitive', () => {
  assert.deepEqual(filterCatalog(ITEMS, 'docker').map((i) => i.id), ['a'])
  assert.deepEqual(filterCatalog(ITEMS, 'port 환경').map((i) => i.id), ['b'])
  assert.deepEqual(filterCatalog(ITEMS, 'PORT').map((i) => i.id), ['b'])
  assert.deepEqual(filterCatalog(ITEMS, '0.0.0.0').map((i) => i.id), ['b'])
})

test('filterCatalog: Korean partial match and no match', () => {
  assert.deepEqual(filterCatalog(ITEMS, '빌드').map((i) => i.id), ['a'])
  assert.deepEqual(filterCatalog(ITEMS, '없는말').length, 0)
})

test('filterCatalog: tolerates null list and items without actions', () => {
  assert.deepEqual(filterCatalog(null, 'x'), [])
  assert.equal(filterCatalog([{ id: 'c', summary: 's', cause: 'c' }], 'z').length, 0)
})
