import { render, screen, fireEvent, waitFor } from '@testing-library/react-native'
import { explainApi } from '../api'
import { filterCatalog } from '../errorCatalog/logic'
import ErrorsScreen from '../../app/errors'

jest.mock('expo-router', () => ({ Stack: { Screen: () => null } }))
jest.mock('../api', () => ({ explainApi: { catalog: jest.fn() } }))

const ITEMS = [
  { id: 'a', summary: 'Docker 빌드가 실패했습니다.', cause: '이미지를 만들지 못했습니다.', actions: ['로그를 확인합니다.', 'Dockerfile 을 고칩니다.'] },
  { id: 'b', summary: '포트가 열리지 않습니다.', cause: 'PORT 환경변수를 읽지 않았습니다.', actions: ['앱이 0.0.0.0 에서 듣는지 봅니다.'] },
]

beforeEach(() => { explainApi.catalog.mockReset() })

// 웹 tests/web/errorCatalog.test.js 와 같은 경우를 고정한다
describe('filterCatalog (웹과 같은 동작)', () => {
  test('빈 검색어는 전체, 요약·원인·조치에서 대소문자 무시 부분 일치', () => {
    expect(filterCatalog(ITEMS, '')).toHaveLength(2)
    expect(filterCatalog(ITEMS, '   ')).toHaveLength(2)
    expect(filterCatalog(ITEMS, undefined)).toHaveLength(2)
    expect(filterCatalog(ITEMS, 'docker').map((i) => i.id)).toEqual(['a'])
    expect(filterCatalog(ITEMS, 'port 환경').map((i) => i.id)).toEqual(['b'])
    expect(filterCatalog(ITEMS, '0.0.0.0').map((i) => i.id)).toEqual(['b'])
    expect(filterCatalog(ITEMS, '빌드').map((i) => i.id)).toEqual(['a'])
    expect(filterCatalog(ITEMS, '없는말')).toHaveLength(0)
    expect(filterCatalog(null, 'x')).toEqual([])
    expect(filterCatalog([{ id: 'c', summary: 's', cause: 'c' }], 'z')).toHaveLength(0)
  })
})

describe('배포 오류 모음 화면', () => {
  test('항목 수만큼 그리고, 누르면 원인과 조치가 펼쳐진다', async () => {
    explainApi.catalog.mockResolvedValue(ITEMS)
    await render(<ErrorsScreen />)
    expect(await screen.findByText(/Docker 빌드가 실패했습니다/)).toBeTruthy()
    expect(screen.getAllByRole('button')).toHaveLength(2)
    expect(screen.queryByText('이미지를 만들지 못했습니다.')).toBeNull()

    await fireEvent.press(screen.getByRole('button', { name: 'Docker 빌드가 실패했습니다.' }))
    expect(screen.getByText('이미지를 만들지 못했습니다.')).toBeTruthy()
    expect(screen.getByText('1. 로그를 확인합니다.')).toBeTruthy()
    expect(screen.getByText('2. Dockerfile 을 고칩니다.')).toBeTruthy()
  })

  test('검색 입력으로 걸러지고, 맞는 것이 없으면 안내', async () => {
    explainApi.catalog.mockResolvedValue(ITEMS)
    await render(<ErrorsScreen />)
    await screen.findByText(/포트가 열리지 않습니다/)

    await fireEvent.changeText(screen.getByLabelText('오류 검색'), 'port')
    expect(screen.queryByText(/Docker 빌드가 실패했습니다/)).toBeNull()
    expect(screen.getByText(/포트가 열리지 않습니다/)).toBeTruthy()

    await fireEvent.changeText(screen.getByLabelText('오류 검색'), '없는말')
    expect(screen.getByText('검색어에 맞는 오류가 없습니다.')).toBeTruthy()
  })

  test('빈 목록은 안내', async () => {
    explainApi.catalog.mockResolvedValue([])
    await render(<ErrorsScreen />)
    expect(await screen.findByText('등록된 오류가 아직 없습니다.')).toBeTruthy()
  })

  test('불러오기 실패는 안내와 [다시 시도], 다시 누르면 받는다', async () => {
    explainApi.catalog.mockRejectedValueOnce(new Error('서버 오류입니다')).mockResolvedValueOnce(ITEMS)
    await render(<ErrorsScreen />)
    expect(await screen.findByText('목록을 불러오지 못했습니다. 서버 오류입니다')).toBeTruthy()

    await fireEvent.press(screen.getByRole('button', { name: '다시 시도' }))
    await waitFor(() => expect(screen.getByText(/Docker 빌드가 실패했습니다/)).toBeTruthy())
    expect(explainApi.catalog).toHaveBeenCalledTimes(2)
  })

  test('긴 조치 문장도 접근성 이름·본문에 그대로 있다 (줄바꿈으로 다 보임)', async () => {
    const long = '아주 긴 조치 문장입니다. '.repeat(20).trim()
    explainApi.catalog.mockResolvedValue([{ id: 'z', summary: '긴 요약 '.repeat(15).trim(), cause: '원인', actions: [long] }])
    await render(<ErrorsScreen />)
    const button = await screen.findByRole('button', { name: '긴 요약 '.repeat(15).trim() })
    expect(button.props.accessibilityHint).toBe('누르면 원인과 조치가 펼쳐집니다')
    await fireEvent.press(button)
    expect(screen.getByText(`1. ${long}`)).toBeTruthy()
  })
})
