import { useCallback, useEffect, useRef, useState } from 'react'
import { ActivityIndicator, StyleSheet, View } from 'react-native'
import { Stack } from 'expo-router'
import ErrorCatalog from '../src/components/errors/ErrorCatalog'
import FitScreen from '../src/components/FitScreen'
import { Button, Notice } from '../src/components/ui'
import { explainApi } from '../src/api'
import { errorText } from '../src/errorCatalog/logic'
import { spacing, useColors } from '../src/theme'

// 배포 오류 모음 화면 (웹 ErrorCatalogPage) - 서버의 해설 규칙표를 그대로 보여 준다. 규칙이 늘면 서버만 고쳐도 목록이 늘어난다
export default function ErrorsScreen() {
  const colors = useColors()
  const [items, setItems] = useState(null)
  const [error, setError] = useState('')
  const alive = useRef(true)

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // 목록을 받는다
  const load = useCallback(async () => {
    setError('')
    try {
      const list = await explainApi.catalog()
      if (alive.current) setItems(Array.isArray(list) ? list : [])
    } catch (e) {
      if (alive.current) setError(errorText(e))
    }
  }, [])

  useEffect(() => { load() }, [load])

  if (items) {
    return (
      <>
        <Stack.Screen options={{ title: '배포 오류 모음' }} />
        <ErrorCatalog items={items} />
      </>
    )
  }
  return (
    <FitScreen testID="errors-screen">
      <Stack.Screen options={{ title: '배포 오류 모음' }} />
      {!error && <ActivityIndicator accessibilityLabel="불러오는 중" size="large" color={colors.accent} style={styles.spinner} />}
      {!!error && (
        <View style={styles.gap}>
          <Notice>{`목록을 불러오지 못했습니다. ${error}`}</Notice>
          <Button label="다시 시도" onPress={() => { load() }} />
        </View>
      )}
    </FitScreen>
  )
}

const styles = StyleSheet.create({
  gap: { gap: spacing.md },
  spinner: { marginTop: spacing.xl * 2 },
})
