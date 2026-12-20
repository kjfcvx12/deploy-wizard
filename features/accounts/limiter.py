import math
import time
from collections import OrderedDict


# 계정 번호 시도 제한 - 사용자마다 서로 다른 번호 10개/시간, 같은 번호 반복은 세지 않음, 이 프로세스 메모리에만 두고 상한이 있다 (docs/api-spec.md)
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


# 스택 콜백이 알려 준 계정 번호 보관과 호출 제한 - 이 프로세스 메모리에만 둔다 (서버를 다시 켜면 사라져도 번호를 직접 넣으면 된다)
# 번호는 힌트일 뿐이라 틀려도 연결은 assume 이 걸러 낸다. 제한은 주소별 분당 30회, 진행 번호별 분당 5회
class Aws_Callback_Registry:
    KEEP_SECONDS=3600
    MAX_ENTRIES=2000
    IP_PER_MINUTE=30
    SETUP_PER_MINUTE=5
    MAX_TRACKED=5000

    def __init__(self, clock=time.monotonic):
        self.clock=clock
        self.reports:OrderedDict=OrderedDict()
        self.ip_hits:OrderedDict=OrderedDict()
        self.setup_hits:OrderedDict=OrderedDict()

    # 호출 하나를 받아도 되는가 - 주소와 진행 번호 둘 다 분당 상한 안일 때만 True (넘으면 기록하지 않는다)
    def registry_hit_allow(self, ip:str, a_id:int) -> bool:
        now=self.clock()
        ip_times=self.registry_recent(self.ip_hits, ip, now)
        setup_times=self.registry_recent(self.setup_hits, a_id, now)

        if len(ip_times) >= self.IP_PER_MINUTE or len(setup_times) >= self.SETUP_PER_MINUTE:
            return False

        ip_times.append(now)
        setup_times.append(now)
        return True

    # 최근 1분 안의 호출 시각들 - 상한이 넘치면 가장 오래된 키부터 버린다
    def registry_recent(self, table:OrderedDict, key, now:float) -> list:
        times=[t for t in table.get(key, []) if now - t < 60]
        table[key]=times
        table.move_to_end(key)

        while len(table) > self.MAX_TRACKED:
            table.popitem(last=False)

        return times

    # 알려 준 번호 기록 - 같은 진행 번호는 덮어쓴다
    def registry_report(self, a_id:int, account_id:str) -> None:
        self.reports[a_id]=(account_id, self.clock())
        self.reports.move_to_end(a_id)

        while len(self.reports) > self.MAX_ENTRIES:
            self.reports.popitem(last=False)

    # 알려 준 번호 읽기 - 없거나 오래됐으면 None
    def registry_get(self, a_id:int) -> str|None:
        item=self.reports.get(a_id)

        if item is None:
            return None

        if self.clock() - item[1] >= self.KEEP_SECONDS:
            del self.reports[a_id]
            return None

        return item[0]

    # 모두 비우기 - 시험 전용
    def registry_reset(self) -> None:
        self.reports.clear()
        self.ip_hits.clear()
        self.setup_hits.clear()


AWS_CALLBACK_REGISTRY=Aws_Callback_Registry()
