import fs from 'fs'
import path from 'path'
import { render, screen, fireEvent } from '@testing-library/react-native'
import * as appLogic from '../fullstackLogic'
import FullstackOption from '../components/FullstackOption'
import { deployApi } from '../api'

const {
  FULLSTACK_PICK_TEXT, fullstackInitial, fullstackCanDeploy, fullstackOptions, fullstackAppsLine, fullstackRewriteText, fullstackChoiceLabel,
} = appLogic

const base = {
  available: true, reason: null, back_dir: 'backend', back_language: 'python', front_dir: 'frontend', framework: 'vite',
  rewrites: [], build_vars: [], proxy: [], warnings: [],
}
const withRewrites = { ...base, rewrites: [{ path: 'frontend/src/api/api.jsx', line: 5, before: 'http://localhost:8081' }] }
const unavailable = { ...base, available: false, reason: '백엔드 앱이 2개라 함께 배포할 수 없어요' }

describe('화면 + API 선택 로직', () => {
  test('바꿀 곳이 있으면 미리 고르지 않고, 고르기 전에는 잠긴다', () => {
    expect(fullstackInitial(withRewrites)).toBe('')
    expect(fullstackCanDeploy(withRewrites, '')).toBe(false)
    expect(fullstackCanDeploy(withRewrites, 'fullstack')).toBe(true)
    expect(fullstackCanDeploy(withRewrites, 'single')).toBe(true)
    expect(fullstackOptions(withRewrites, '')).toEqual({})
    expect(fullstackOptions(withRewrites, 'fullstack')).toEqual({ app_mode: 'fullstack' })
    expect(fullstackOptions(withRewrites, 'single')).toEqual({ app_mode: 'single' })
  })

  test('바꿀 곳이 없으면 함께 배포가 미리 골라진다', () => {
    expect(fullstackInitial(base)).toBe('fullstack')
    expect(fullstackCanDeploy(base, 'fullstack')).toBe(true)
    expect(fullstackOptions(base, 'fullstack')).toEqual({ app_mode: 'fullstack' })
    expect(fullstackOptions(base, 'single')).toEqual({ app_mode: 'single' })
  })

  test('고를 것이 없으면 잠그지 않고 낡은 선택도 보내지 않는다', () => {
    for (const summary of [unavailable, null, undefined]) {
      expect(fullstackInitial(summary)).toBe('')
      expect(fullstackCanDeploy(summary, '')).toBe(true)
      expect(fullstackOptions(summary, '')).toEqual({})
      expect(fullstackOptions(summary, 'fullstack')).toEqual({})
    }
  })

  test('모르는 값은 잠금을 풀지 않고 보내지 않는다', () => {
    expect(fullstackCanDeploy(withRewrites, 'zzz')).toBe(false)
    expect(fullstackOptions(withRewrites, 'zzz')).toEqual({})
  })

  test('영역에 쓰는 문구', () => {
    expect(FULLSTACK_PICK_TEXT).toBe('화면 + API 에서 둘 중 하나를 골라야 배포할 수 있습니다.')
    expect(fullstackAppsLine(base)).toBe('백엔드 backend/ (python) · 화면 frontend/ (Vite)')
    expect(fullstackAppsLine({ ...base, back_dir: '.', framework: 'cra' })).toBe('백엔드 루트 (python) · 화면 frontend/ (CRA)')
    expect(fullstackRewriteText(withRewrites.rewrites[0])).toBe('frontend/src/api/api.jsx:5  http://localhost:8081 → /api')
    expect(fullstackChoiceLabel(withRewrites, 'fullstack')).toBe('화면까지 함께 배포 (위 주소를 바꿔서 빌드)')
    expect(fullstackChoiceLabel(base, 'fullstack')).toBe('화면까지 함께 배포')
    expect(fullstackChoiceLabel(withRewrites, 'single')).toBe('백엔드만 배포')
  })
})

// 앱 fullstackLogic.js 는 웹 features/stacks/ui/fullstackLogic.js 를 옮겨 적은 것이다 - 웹 파일을 글로 읽어 겨룬다
// 웹 파일이 없으면(app 폴더만 따로 쓸 때) 건너뛴다
const WEB_DIR = path.resolve(__dirname, '..', '..', '..', 'features', 'stacks', 'ui')
const WEB_FILE = path.join(WEB_DIR, 'fullstackLogic.js')
const hasWeb = fs.existsSync(WEB_FILE)

// 웹 모듈을 불러온다 - export 를 떼고 이름들을 돌려받는다
function loadWeb() {
  const source = fs.readFileSync(WEB_FILE, 'utf8')
  const names = [...source.matchAll(/^export (?:const|function) (\w+)/gm)].map((m) => m[1])
  const body = source.replace(/^export (const|function) /gm, '$1 ')
  return new Function(`${body}\nreturn { ${names.join(', ')} }`)()
}

const describeIf = hasWeb ? describe : describe.skip

describeIf('웹 fullstackLogic.js 와 같은 동작', () => {
  const web = hasWeb ? loadWeb() : {}

  test('내보내는 이름과 문구가 같다', () => {
    expect(Object.keys(appLogic).sort()).toEqual(Object.keys(web).sort())
    expect(appLogic.FULLSTACK_PICK_TEXT).toBe(web.FULLSTACK_PICK_TEXT)
  })

  test('같은 입력에 같은 출력을 낸다', () => {
    const summaries = [base, withRewrites, unavailable, null, undefined, { available: true }, { ...base, rewrites: null }]
    for (const summary of summaries) {
      expect(appLogic.fullstackInitial(summary)).toBe(web.fullstackInitial(summary))
      for (const mode of ['', 'fullstack', 'single', 'zzz', null, undefined]) {
        expect(appLogic.fullstackCanDeploy(summary, mode)).toBe(web.fullstackCanDeploy(summary, mode))
        expect(appLogic.fullstackOptions(summary, mode)).toEqual(web.fullstackOptions(summary, mode))
        expect(appLogic.fullstackChoiceLabel(summary, mode)).toBe(web.fullstackChoiceLabel(summary, mode))
      }
    }
    for (const framework of ['vite', 'cra', 'next', 'astro']) {
      for (const dir of ['.', 'web', 'apps/web']) {
        const summary = { ...base, framework, back_dir: dir, front_dir: dir }
        expect(appLogic.fullstackAppsLine(summary)).toBe(web.fullstackAppsLine(summary))
      }
    }
    expect(appLogic.fullstackRewriteText(withRewrites.rewrites[0])).toBe(web.fullstackRewriteText(withRewrites.rewrites[0]))
  })

  test('영역 제목 문구가 웹 FullstackOption.jsx 에도 있다', () => {
    const source = fs.readFileSync(path.join(WEB_DIR, 'FullstackOption.jsx'), 'utf8')
    for (const phrase of ['화면 + API', '바꿀 곳 {rewrites.length}곳', '/api 를 넣는 빌드 변수']) expect(source).toContain(phrase)
  })
})

describe('화면 + API 영역', () => {
  test('summary 가 없으면 아무것도 그리지 않는다', async () => {
    await render(<FullstackOption summary={null} value="" onChange={() => {}} />)
    expect(screen.queryByText('화면 + API')).toBeNull()
  })

  test('함께 배포할 수 없으면 제목과 이유만 보인다', async () => {
    await render(<FullstackOption summary={unavailable} value="" onChange={() => {}} />)
    expect(screen.getByText('화면 + API')).toBeTruthy()
    expect(screen.getByText(unavailable.reason)).toBeTruthy()
    expect(screen.queryAllByRole('radio')).toHaveLength(0)
  })

  test('바꿀 곳·빌드 변수·경고를 자르지 않고 보이고, 고르면 알려 준다', async () => {
    const onChange = jest.fn()
    const longPath = `frontend/src/${'very-long-folder-name/'.repeat(8)}api.jsx`
    const summary = {
      ...base, build_vars: ['VITE_API_URL'], warnings: ['ws://localhost 주소는 바꾸지 않습니다'],
      rewrites: [{ path: longPath, line: 5, before: 'http://localhost:8081' }],
    }
    await render(<FullstackOption summary={summary} value="" onChange={onChange} />)
    expect(screen.getByText('백엔드 backend/ (python) · 화면 frontend/ (Vite)')).toBeTruthy()
    expect(screen.getByText('바꿀 곳 1곳')).toBeTruthy()
    const line = screen.getByText(`${longPath}:5  http://localhost:8081 → /api`)
    expect(line.props.numberOfLines).toBeUndefined()
    expect(screen.getByText('/api 를 넣는 빌드 변수')).toBeTruthy()
    expect(screen.getByText('VITE_API_URL')).toBeTruthy()
    expect(screen.getByText('ws://localhost 주소는 바꾸지 않습니다')).toBeTruthy()
    expect(screen.getAllByRole('radio', { checked: false })).toHaveLength(2)
    await fireEvent.press(screen.getByRole('radio', { name: '백엔드만 배포' }))
    expect(onChange).toHaveBeenCalledWith('single')
  })

  test('빈 목록은 제목째로 생략하고, disabled 면 고를 수 없다', async () => {
    const onChange = jest.fn()
    await render(<FullstackOption summary={base} value="fullstack" onChange={onChange} disabled />)
    expect(screen.queryByText(/바꿀 곳/)).toBeNull()
    expect(screen.queryByText('/api 를 넣는 빌드 변수')).toBeNull()
    expect(screen.getByRole('radio', { name: '화면까지 함께 배포', checked: true })).toBeTruthy()
    await fireEvent.press(screen.getByRole('radio', { name: '백엔드만 배포' }))
    expect(onChange).not.toHaveBeenCalled()
  })
})

describe('배포 만들기 본문', () => {
  const sent = () => JSON.parse(global.fetch.mock.calls[0][1].body)
  const plain = { repo_url: 'https://github.com/a/b', branch: null, aws_account_id: null, github_installation_id: null }
  const originalFetch = global.fetch

  beforeEach(() => { global.fetch = jest.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ d_id: 1 }) }) })
  afterAll(() => { global.fetch = originalFetch })

  test('options 의 app_mode 를 본문에 더한다', async () => {
    await deployApi.create('https://github.com/a/b', null, null, null, { app_mode: 'fullstack' })
    expect(sent()).toEqual({ ...plain, app_mode: 'fullstack' })
  })

  test('options 가 비었거나 없으면 본문이 지금과 같다', async () => {
    await deployApi.create('https://github.com/a/b', null, null, null, {})
    expect(sent()).toEqual(plain)
    global.fetch.mockClear()
    await deployApi.create('https://github.com/a/b', null, null, null)
    expect(sent()).toEqual(plain)
  })
})
