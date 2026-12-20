import { loadGoogleIdentity, renderGoogleButton, watchGoogleButtonWidth, googleSignIn, googleSignOut, GIS_SRC, GIS_LOAD_ERROR_TEXT } from '../auth/google.web'

// 스크립트를 붙이는 가짜 문서 - 붙인 스크립트의 onload·onerror 를 테스트가 직접 부른다
const fakeDoc = (win = {}) => {
  const scripts = []
  const doc = {
    defaultView: win,
    createElement: () => ({ remove: jest.fn() }),
    head: { appendChild: (script) => scripts.push(script) },
  }
  return { doc, scripts }
}

describe('loadGoogleIdentity', () => {
  it('loads the script once and resolves google.accounts.id', async () => {
    const win = {}
    const { doc, scripts } = fakeDoc(win)
    const first = loadGoogleIdentity(doc)
    const second = loadGoogleIdentity(doc)
    expect(scripts).toHaveLength(1)
    expect(scripts[0].src).toBe(GIS_SRC)
    const gisId = { initialize: jest.fn() }
    win.google = { accounts: { id: gisId } }
    scripts[0].onload()
    await expect(first).resolves.toBe(gisId)
    await expect(second).resolves.toBe(gisId)
  })

  it('script error -> Korean error and retry allowed', async () => {
    const { doc, scripts } = fakeDoc()
    const attempt = loadGoogleIdentity(doc)
    scripts[0].onerror()
    await expect(attempt).rejects.toThrow(GIS_LOAD_ERROR_TEXT)
    loadGoogleIdentity(doc).catch(() => {})
    expect(scripts).toHaveLength(2)
    scripts[1].onerror()
  })
})

describe('renderGoogleButton', () => {
  it('passes only a string credential to onCredential', () => {
    const gisId = { initialize: jest.fn(), renderButton: jest.fn() }
    const onCredential = jest.fn()
    renderGoogleButton(gisId, {}, { client_id: 'cid', onCredential })
    const { callback, auto_select, client_id } = gisId.initialize.mock.calls[0][0]
    expect(client_id).toBe('cid')
    expect(auto_select).toBe(false)
    callback({})
    callback({ credential: '' })
    expect(onCredential).not.toHaveBeenCalled()
    callback({ credential: 'idt' })
    expect(onCredential).toHaveBeenCalledWith('idt')
    expect(gisId.renderButton).toHaveBeenCalledTimes(1)
  })
})

// S3·m5: 좁은 화면에서 잘리지 않게 상자 너비(최대 400)를 넘기고, 어두운 화면이면 웹과 같은 검은 버튼
describe('renderGoogleButton 옵션', () => {
  const { gisButtonOptions } = require('../auth/google.web')

  it('상자 너비를 최대 400 으로 넘기고, 모르면 넘기지 않는다', () => {
    expect(gisButtonOptions({ clientWidth: 254.6 }, () => ({ matches: false })).width).toBe(254)
    expect(gisButtonOptions({ clientWidth: 900 }, () => ({ matches: false })).width).toBe(400)
    expect('width' in gisButtonOptions({ clientWidth: 0 }, () => ({ matches: false }))).toBe(false)
  })

  it('어두운 화면이면 filled_black, 아니면 outline (matchMedia 가 없거나 던지면 outline)', () => {
    expect(gisButtonOptions({}, () => ({ matches: true })).theme).toBe('filled_black')
    expect(gisButtonOptions({}, () => ({ matches: false })).theme).toBe('outline')
    expect(gisButtonOptions({}, undefined).theme).toBe('outline')
    expect(gisButtonOptions({}, () => { throw new Error('x') }).theme).toBe('outline')
  })

  it('renderGoogleButton 은 상자 너비를 넘긴다', () => {
    const gisId = { initialize: jest.fn(), renderButton: jest.fn() }
    renderGoogleButton(gisId, { clientWidth: 300 }, { client_id: 'cid', onCredential: jest.fn() })
    expect(gisId.renderButton.mock.calls[0][1]).toEqual(expect.objectContaining({ type: 'standard', size: 'large', text: 'signin_with', locale: 'ko', width: 300 }))
  })
})

describe('web adapter functions', () => {
  it('googleSignIn rejects with a Korean error (the button is used instead)', async () => {
    await expect(googleSignIn()).rejects.toThrow('Google 로그인을 하지 못했습니다. 잠시 뒤 다시 시도해 주세요')
  })

  it('googleSignOut never throws, even without a document', async () => {
    await expect(googleSignOut()).resolves.toBeUndefined()
  })
})

describe('크기를 바꾸면 버튼을 다시 그린다', () => {
  beforeEach(() => jest.useFakeTimers())
  afterEach(() => jest.useRealTimers())

  it('같은 클라이언트 ID 로 다시 그려도 initialize 는 한 번이고 가장 새 처리기를 쓴다', () => {
    const gisId = { initialize: jest.fn(), renderButton: jest.fn() }
    const first = jest.fn()
    const second = jest.fn()
    renderGoogleButton(gisId, {}, { client_id: 'same', onCredential: first })
    renderGoogleButton(gisId, {}, { client_id: 'same', onCredential: second })
    expect(gisId.initialize).toHaveBeenCalledTimes(1)
    expect(gisId.renderButton).toHaveBeenCalledTimes(2)
    gisId.initialize.mock.calls[0][0].callback({ credential: 'tok' })
    expect(first).not.toHaveBeenCalled()
    expect(second).toHaveBeenCalledWith('tok')
  })

  it('상자 너비가 달라졌을 때만 한 번 다시 그리고, 숨겨진 동안은 건너뛴다', () => {
    const element = { clientWidth: 350 }
    let notify = null
    const disconnect = jest.fn()
    class FakeObserver {
      constructor(callback) { notify = callback }
      observe() {}
      disconnect() { disconnect() }
    }
    const redraw = jest.fn()
    const stop = watchGoogleButtonWidth(element, redraw, { delay: 100, ResizeObserverClass: FakeObserver })

    notify()
    jest.advanceTimersByTime(100)
    expect(redraw).not.toHaveBeenCalled()

    element.clientWidth = 239
    notify()
    notify()
    jest.advanceTimersByTime(100)
    expect(redraw).toHaveBeenCalledTimes(1)

    element.clientWidth = 0
    notify()
    jest.advanceTimersByTime(100)
    element.clientWidth = 239
    notify()
    jest.advanceTimersByTime(100)
    expect(redraw).toHaveBeenCalledTimes(1)

    stop()
    expect(disconnect).toHaveBeenCalled()
  })

  it('ResizeObserver 가 없으면 창의 resize 를 본다', () => {
    const element = { clientWidth: 300 }
    const listeners = {}
    const win = { addEventListener: (name, fn) => { listeners[name] = fn }, removeEventListener: (name) => { delete listeners[name] } }
    const redraw = jest.fn()
    const stop = watchGoogleButtonWidth(element, redraw, { delay: 50, ResizeObserverClass: null, win })
    element.clientWidth = 200
    listeners.resize()
    jest.advanceTimersByTime(50)
    expect(redraw).toHaveBeenCalledTimes(1)
    stop()
    expect(listeners.resize).toBeUndefined()
  })
})
