import test from 'node:test'
import assert from 'node:assert/strict'

const {
  fullstackInitial, fullstackCanDeploy, fullstackOptions, fullstackAppsLine, fullstackRewriteText, fullstackChoiceLabel,
} = await import('../../features/stacks/ui/fullstackLogic.js')

const base = {
  available: true, reason: null, back_dir: 'backend', back_language: 'python', front_dir: 'frontend', framework: 'vite',
  rewrites: [], build_vars: [], proxy: [], warnings: [],
}
const withRewrites = { ...base, rewrites: [{ path: 'frontend/src/api/api.jsx', line: 5, before: 'http://localhost:8081' }] }
const unavailable = { ...base, available: false, reason: '백엔드 앱이 2개라 함께 배포할 수 없어요' }

test('fullstack: addresses to rewrite - nothing preselected, deploy locked until picked', () => {
  assert.equal(fullstackInitial(withRewrites), '')
  assert.equal(fullstackCanDeploy(withRewrites, ''), false)
  assert.equal(fullstackCanDeploy(withRewrites, 'fullstack'), true)
  assert.equal(fullstackCanDeploy(withRewrites, 'single'), true)
  assert.deepEqual(fullstackOptions(withRewrites, ''), {})
  assert.deepEqual(fullstackOptions(withRewrites, 'fullstack'), { app_mode: 'fullstack' })
})

test('fullstack: nothing to rewrite - fullstack is preselected', () => {
  assert.equal(fullstackInitial(base), 'fullstack')
  assert.equal(fullstackCanDeploy(base, 'fullstack'), true)
  assert.deepEqual(fullstackOptions(base, 'fullstack'), { app_mode: 'fullstack' })
})

test('fullstack: not available or no summary - no choice, nothing sent', () => {
  for (const summary of [unavailable, null, undefined]) {
    assert.equal(fullstackInitial(summary), '')
    assert.equal(fullstackCanDeploy(summary, ''), true)
    assert.deepEqual(fullstackOptions(summary, ''), {})
    // 낡은 선택이 남아 있어도 보내지 않는다
    assert.deepEqual(fullstackOptions(summary, 'fullstack'), {})
  }
})

test('fullstack: single is sent as is', () => {
  assert.deepEqual(fullstackOptions(base, 'single'), { app_mode: 'single' })
  assert.deepEqual(fullstackOptions(withRewrites, 'single'), { app_mode: 'single' })
})

test('fullstack: unknown mode does not unlock and is not sent', () => {
  assert.equal(fullstackCanDeploy(withRewrites, 'zzz'), false)
  assert.deepEqual(fullstackOptions(withRewrites, 'zzz'), {})
})

test('fullstack: texts shown in the panel', () => {
  assert.equal(fullstackAppsLine(base), '백엔드 backend/ (python) · 화면 frontend/ (Vite)')
  assert.equal(fullstackAppsLine({ ...base, back_dir: '.', framework: 'cra' }), '백엔드 루트 (python) · 화면 frontend/ (CRA)')
  assert.equal(fullstackRewriteText(withRewrites.rewrites[0]), 'frontend/src/api/api.jsx:5  http://localhost:8081 → /api')
  assert.equal(fullstackChoiceLabel(withRewrites, 'fullstack'), '화면까지 함께 배포 (위 주소를 바꿔서 빌드)')
  assert.equal(fullstackChoiceLabel(base, 'fullstack'), '화면까지 함께 배포')
  assert.equal(fullstackChoiceLabel(withRewrites, 'single'), '백엔드만 배포')
})
