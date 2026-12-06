import test from 'node:test'
import assert from 'node:assert/strict'
import { kindsAfterToggle, notificationRoute, readSettingValues, unreadLabel } from '../../features/notifications/ui/logic.js'
import {
  NOTIFICATION_KINDS, NOTIFICATION_KIND_LABEL, NOTIFICATION_KIND_ICON, NOTIFICATION_KIND_BADGE, KIND_HINT,
  PUSH_HINT_WEB, UNREAD_CHANGED_EVENT,
} from '../../features/notifications/ui/constants.js'

const DEFAULT_KINDS = ['incident_opened', 'incident_recovered', 'incident_needs_action', 'deploy_succeeded', 'deploy_failed', 'new_commit', 'plan_exceeded']
const SERVER_KINDS = [...DEFAULT_KINDS, 'usage_report']

test('constants cover every server kind in server order', () => {
  assert.deepEqual(NOTIFICATION_KINDS, SERVER_KINDS)
  for (const kind of SERVER_KINDS) {
    assert.ok(NOTIFICATION_KIND_LABEL[kind], kind)
    assert.ok(NOTIFICATION_KIND_ICON[kind], kind)
    assert.ok(NOTIFICATION_KIND_BADGE[kind], kind)
    assert.ok(KIND_HINT[kind], kind)
  }
  assert.deepEqual(NOTIFICATION_KIND_BADGE, {
    incident_opened: 'exp', incident_recovered: 'ok', incident_needs_action: 'err',
    deploy_succeeded: 'ok', deploy_failed: 'err', new_commit: 'run', plan_exceeded: 'err', usage_report: 'run',
  })
  assert.equal(UNREAD_CHANGED_EVENT, 'dw:unread-changed')
  assert.ok(PUSH_HINT_WEB.startsWith('푸시는 앱에서'))
})

test('plan_exceeded: exact list, label, and the deploy_failed icon/badge family', () => {
  assert.deepEqual(NOTIFICATION_KINDS.slice(0, 7), DEFAULT_KINDS)
  assert.equal(NOTIFICATION_KIND_LABEL.plan_exceeded, '예정 사용 시간 초과')
  assert.equal(NOTIFICATION_KIND_ICON.plan_exceeded, NOTIFICATION_KIND_ICON.deploy_failed)
  assert.equal(NOTIFICATION_KIND_BADGE.plan_exceeded, NOTIFICATION_KIND_BADGE.deploy_failed)
  assert.notEqual(NOTIFICATION_KIND_LABEL.plan_exceeded, NOTIFICATION_KIND_LABEL.deploy_failed)
  assert.ok(KIND_HINT.plan_exceeded.includes('자동으로 끄지 않습니다'))
  assert.deepEqual(Object.keys(NOTIFICATION_KIND_LABEL), NOTIFICATION_KINDS)
})

test('usage_report: exact list (appended last), label, hint, own icon/badge', () => {
  assert.deepEqual(NOTIFICATION_KINDS, [
    'incident_opened', 'incident_recovered', 'incident_needs_action', 'deploy_succeeded', 'deploy_failed', 'new_commit', 'plan_exceeded', 'usage_report',
  ])
  assert.equal(NOTIFICATION_KIND_LABEL.usage_report, '월 사용량 요약')
  assert.ok(KIND_HINT.usage_report.includes('추정'))
  assert.equal(KIND_HINT.usage_report, '매월 1일, 지난달에 켜 둔 시간과 추정 요금을 메일과 알림으로 보냅니다 (추정이며 실제 청구액과 다를 수 있습니다)')
  assert.notEqual(NOTIFICATION_KIND_ICON.usage_report, NOTIFICATION_KIND_ICON.deploy_failed)
  assert.notEqual(NOTIFICATION_KIND_BADGE.usage_report, NOTIFICATION_KIND_BADGE.deploy_failed)
})

test('kindsAfterToggle: usage_report is off by default and toggles in and out in server order', () => {
  const on = kindsAfterToggle(DEFAULT_KINDS, 'usage_report')
  assert.deepEqual(on, SERVER_KINDS)
  assert.deepEqual(kindsAfterToggle(on, 'usage_report'), DEFAULT_KINDS)
  assert.deepEqual(kindsAfterToggle(DEFAULT_KINDS, 'new_commit'), DEFAULT_KINDS.filter((k) => k !== 'new_commit'))
  assert.deepEqual(kindsAfterToggle(['usage_report', 'new_commit'], 'incident_opened'), ['incident_opened', 'new_commit', 'usage_report'])
})

test('kindsAfterToggle keeps plan_exceeded when another kind is toggled', () => {
  const all = [...NOTIFICATION_KINDS]
  assert.deepEqual(kindsAfterToggle(all, 'new_commit'), all.filter((k) => k !== 'new_commit'))
  assert.ok(kindsAfterToggle(all, 'new_commit').includes('plan_exceeded'))
  assert.deepEqual(kindsAfterToggle(all.filter((k) => k !== 'new_commit'), 'new_commit'), all)
  assert.deepEqual(kindsAfterToggle(all, 'plan_exceeded'), all.filter((k) => k !== 'plan_exceeded'))
  assert.deepEqual(kindsAfterToggle(['plan_exceeded'], 'incident_opened'), ['incident_opened', 'plan_exceeded'])
  assert.deepEqual(kindsAfterToggle(['bogus', 'new_commit'], 'incident_opened'), ['incident_opened', 'new_commit'])
})

test('notificationRoute: valid ids per kind', () => {
  for (const kind of ['incident_opened', 'incident_recovered', 'incident_needs_action']) {
    assert.equal(notificationRoute({ kind, i_id: 7, d_id: 2 }), '/incidents/7')
  }
  for (const kind of ['deploy_succeeded', 'deploy_failed', 'new_commit', 'plan_exceeded']) {
    assert.equal(notificationRoute({ kind, i_id: 7, d_id: 2 }), '/deploys/2')
  }
  assert.equal(notificationRoute({ kind: 'incident_opened', i_id: 2147483647 }), '/incidents/2147483647')
})

test('notificationRoute: usage_report has no d_id and goes to the deploy list', () => {
  assert.equal(notificationRoute({ kind: 'usage_report', d_id: null, i_id: null }), '/')
  assert.equal(notificationRoute({ kind: 'usage_report' }), '/')
})

test('notificationRoute: bad ids give null', () => {
  for (const bad of [null, undefined, 0, -1, '1abc', 2147483648, 1.5, '007', '', {}, NaN]) {
    assert.equal(notificationRoute({ kind: 'deploy_failed', d_id: bad }), null, String(bad))
    assert.equal(notificationRoute({ kind: 'incident_opened', i_id: bad }), null, String(bad))
  }
  assert.equal(notificationRoute(null), null)
  assert.equal(notificationRoute(undefined), null)
})

test('notificationRoute: unknown kind follows the deploy rule', () => {
  assert.equal(notificationRoute({ kind: 'something_new', d_id: 4, i_id: 9 }), '/deploys/4')
  assert.equal(notificationRoute({ kind: 'something_new', d_id: null, i_id: 9 }), null)
})

test('readSettingValues', () => {
  assert.deepEqual(readSettingValues(undefined), { notify_email: false, notify_push: false, kinds: [] })
  assert.deepEqual(readSettingValues(null), { notify_email: false, notify_push: false, kinds: [] })
  assert.deepEqual(readSettingValues('x'), { notify_email: false, notify_push: false, kinds: [] })
  assert.deepEqual(readSettingValues({ notify_email: true }), { notify_email: true, notify_push: false, kinds: [] })
  assert.deepEqual(readSettingValues({ notify_email: 'true', notify_push: 1, kinds: 'new_commit' }),
    { notify_email: false, notify_push: false, kinds: [] })
  assert.deepEqual(
    readSettingValues({ notify_email: true, notify_push: true, kinds: ['new_commit', 'bogus', 'incident_opened'] }),
    { notify_email: true, notify_push: true, kinds: ['incident_opened', 'new_commit'] })
})

test('unreadLabel', () => {
  assert.equal(unreadLabel(0), '')
  assert.equal(unreadLabel(-3), '')
  assert.equal(unreadLabel(1), '1')
  assert.equal(unreadLabel(99), '99')
  assert.equal(unreadLabel(100), '99+')
  assert.equal(unreadLabel(undefined), '')
  assert.equal(unreadLabel('3'), '')
  assert.equal(unreadLabel(NaN), '')
})
