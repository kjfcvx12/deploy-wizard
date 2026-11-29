import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { CONSOLE_ERRORS, CONSOLE_ERRORS_NOTE, CONSOLE_ERRORS_TITLE } from '../../features/accounts/ui/consoleErrors.js'

const text = (value) => typeof value === 'string' && value.trim().length > 0

test('console errors: six entries with unique ids and the agreed English examples', () => {
  assert.equal(CONSOLE_ERRORS.length, 6)
  assert.equal(new Set(CONSOLE_ERRORS.map((e) => e.id)).size, 6)
  const examples = CONSOLE_ERRORS.flatMap((e) => e.examples).join('\n')
  for (const needle of [
    'Stack [deploy-wizard] already exists', 'AlreadyExistsException', 'DeployWizardCrossAccountRole already exists in stack',
    'Requires capabilities : [CAPABILITY_NAMED_IAM]', 'InsufficientCapabilitiesException', 'is not authorized to perform: iam:CreateRole',
    'AccessDenied', 'TemplateURL must reference a valid S3 object', 'Unable to fetch template', 'CREATE_FAILED', 'ROLLBACK_COMPLETE', 'ROLLBACK_IN_PROGRESS',
  ]) assert.ok(examples.includes(needle), needle)
})

test('console errors: every entry has non-empty id, examples, meaning and action (Korean explanation)', () => {
  assert.ok(text(CONSOLE_ERRORS_TITLE) && text(CONSOLE_ERRORS_NOTE))
  assert.match(CONSOLE_ERRORS_NOTE, /예시/)
  for (const item of CONSOLE_ERRORS) {
    assert.deepEqual(Object.keys(item).sort(), ['action', 'examples', 'id', 'meaning'])
    assert.ok(text(item.id))
    assert.ok(Array.isArray(item.examples) && item.examples.length > 0 && item.examples.every(text), item.id)
    assert.ok(text(item.meaning) && /[가-힣]/.test(item.meaning), item.id)
    assert.ok(text(item.action) && /[가-힣]/.test(item.action), item.id)
  }
})

test('console errors: the app list is identical to the web list (same file body)', () => {
  const body = (path) => readFileSync(new URL(path, import.meta.url), 'utf8').replace(/\r\n/g, '\n').split('\n').filter((l) => !l.startsWith('//')).join('\n')
  assert.equal(body('../../app/src/accounts/consoleErrors.js'), body('../../features/accounts/ui/consoleErrors.js'))
})
