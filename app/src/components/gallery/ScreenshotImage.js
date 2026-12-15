import { useEffect, useState } from 'react'
import { Image, StyleSheet, View } from 'react-native'
import { Text } from '../Text'
import { BASE_URL } from '../../api'
import { screenshotUri } from '../../gallery/logic'
import { radius, useColors } from '../../theme'

// 서비스 화면 이미지 - 16:10 비율 고정 상자에 왜곡 없이 채운다. 없거나 불러오지 못하면 "화면 없음" 글자. height 를 주면 그 높이에 맞춰 같은 비율로 줄어든다
export default function ScreenshotImage({ url, title, height }) {
  const colors = useColors()
  const uri = screenshotUri(url, BASE_URL)
  const [failed, setFailed] = useState(false)
  // 주소가 바뀌면(새 화면) 실패 표시를 지운다
  useEffect(() => { setFailed(false) }, [uri])
  const size = height ? { height, aspectRatio: 16 / 10 } : { width: '100%', aspectRatio: 16 / 10 }
  return (
    <View testID="screenshot-box" style={[styles.box, size, { backgroundColor: colors.surface2, borderColor: colors.border }]}>
      {uri && !failed
        ? <Image testID="screenshot-image" source={{ uri }} accessibilityLabel={`${title ?? '서비스'} 화면`} resizeMode="cover" onError={() => setFailed(true)} style={styles.image} />
        : <Text style={[styles.empty, { color: colors.muted }]}>화면 없음</Text>}
    </View>
  )
}

const styles = StyleSheet.create({
  box: { borderWidth: 1, borderRadius: radius.md, overflow: 'hidden', alignItems: 'center', justifyContent: 'center', alignSelf: 'flex-start' },
  image: { width: '100%', height: '100%' },
  empty: { fontSize: 13 },
})
