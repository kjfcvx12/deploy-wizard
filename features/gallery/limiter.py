import math
import time
from collections import OrderedDict, deque


# 공개 GET 상한 - 같은 클라이언트 키가 60초에 60번, 이 프로세스 메모리에만 두고 키 수에 상한이 있다 (docs/api-spec.md)
class Gallery_Public_Limiter:
    MAX_REQUESTS=60
    WINDOW_SECONDS=60
    MAX_KEYS=5000

    # 시계는 바꿀 수 있다 (시험이 시간을 흘려보낸다). 단조 시계라 시스템 시각을 바꿔도 창이 흔들리지 않는다
    def __init__(self, clock=time.monotonic):
        self.clock=clock
        # 클라이언트 키 -> 창 안에서 허락한 시각들. 마지막으로 쓴 키가 뒤에 오게 둔다
        self.keys:OrderedDict=OrderedDict()

    # 요청 하나를 받아도 되는가 - 0 이면 허락(기록함), 아니면 다시 시도할 수 있기까지 남은 초. 거절한 요청은 기록하지 않는다
    def limiter_allow(self, key:str) -> int:
        now=self.clock()
        seen=self.keys.get(key)

        if seen is None:
            seen=deque()
        else:
            while seen and now - seen[0] >= self.WINDOW_SECONDS:
                seen.popleft()

        if len(seen) >= self.MAX_REQUESTS:
            self.keys[key]=seen
            self.keys.move_to_end(key)
            return max(1, math.ceil(seen[0] + self.WINDOW_SECONDS - now))

        seen.append(now)
        self.keys[key]=seen
        self.keys.move_to_end(key)
        self.limiter_keys_trim(now)
        return 0

    # 키 수 상한 - 넘치면 먼저 창이 지난 키를 치우고, 그래도 넘치면 가장 오래 안 쓴 키부터 버린다 (방금 쓴 키는 남긴다)
    def limiter_keys_trim(self, now:float) -> None:
        if len(self.keys) <= self.MAX_KEYS:
            return

        for key in [k for k, seen in self.keys.items() if not seen or now - seen[-1] >= self.WINDOW_SECONDS]:
            del self.keys[key]

        while len(self.keys) > self.MAX_KEYS:
            self.keys.popitem(last=False)

    # 모두 비우기 - 시험 전용
    def limiter_reset(self) -> None:
        self.keys.clear()


GALLERY_PUBLIC_LIMITER=Gallery_Public_Limiter()
