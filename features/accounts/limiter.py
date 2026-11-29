import math
import time
from collections import OrderedDict


# 계정 번호 연결 시도 제한 - 사용자마다 서로 다른 AWS 계정 번호를 1시간에 10개까지만 시도할 수 있다 (남의 계정 번호를 넣어 보며 역할이 있는지 더듬는 것을 막는다)
# 같은 번호를 계속 부르는 것(5초 간격 확인)은 새 번호가 아니라 세지 않고, 이미 받아들인 번호는 제한에 걸리지 않는다. 번호의 기록 시각은 마지막으로 부른 때라, 확인이 이어지는 동안은 유지된다
# 이 프로세스의 메모리에만 둔다 - 서버가 여러 프로세스면 프로세스마다 따로 센다(최대 프로세스 수 x 10), 재시작하면 비워진다. 사용자 수(MAX_USERS)와 사용자당 번호 수(MAX_NUMBERS)에 상한이 있어 메모리가 무한히 늘지 않는다
class Aws_Connect_Limiter:
    MAX_NUMBERS=10
    WINDOW_SECONDS=3600
    MAX_USERS=5000

    # 시계는 바꿀 수 있다 (시험이 시간을 흘려보낸다). 단조 시계라 시스템 시각을 바꿔도 창이 흔들리지 않는다
    def __init__(self, clock=time.monotonic):
        self.clock=clock
        # u_id(끔 모드는 None) -> {계정 번호: 마지막으로 부른 시각}. 마지막으로 쓴 사용자가 뒤에 오게 둔다
        self.users:OrderedDict=OrderedDict()

    # 시도 하나를 받아도 되는가 - 0 이면 허락(기록함), 아니면 다시 시도할 수 있기까지 남은 초. 거절한 시도는 기록하지 않는다
    def limiter_attempt_allow(self, u_id:int|None, aws_account_id:str) -> int:
        now=self.clock()
        numbers=self.users.get(u_id)

        if numbers is None:
            numbers={}
        else:
            for number in [n for n, seen in numbers.items() if now - seen >= self.WINDOW_SECONDS]:
                del numbers[number]

        if aws_account_id not in numbers and len(numbers) >= self.MAX_NUMBERS:
            oldest=min(numbers.values())
            self.users[u_id]=numbers
            self.users.move_to_end(u_id)
            return max(1, math.ceil(oldest + self.WINDOW_SECONDS - now))

        numbers[aws_account_id]=now
        self.users[u_id]=numbers
        self.users.move_to_end(u_id)
        self.limiter_users_trim(now)
        return 0

    # 사용자 수 상한 - 넘치면 먼저 창이 지난 사용자를 치우고, 그래도 넘치면 가장 오래 안 쓴 사용자부터 버린다
    def limiter_users_trim(self, now:float) -> None:
        if len(self.users) <= self.MAX_USERS:
            return

        for u_id in [u for u, numbers in self.users.items() if all(now - seen >= self.WINDOW_SECONDS for seen in numbers.values())]:
            del self.users[u_id]

        while len(self.users) > self.MAX_USERS:
            self.users.popitem(last=False)

    # 모두 비우기 - 시험 전용
    def limiter_reset(self) -> None:
        self.users.clear()


AWS_CONNECT_LIMITER=Aws_Connect_Limiter()
