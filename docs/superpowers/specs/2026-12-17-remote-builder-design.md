# 원격 빌더 설계 (빌드 격리 2단계)

상태: **설계만. 코드 없음, 실제 AWS 미검증.** 바탕: [`docs/build-isolation.md`](../../build-isolation.md).

## 결정

| 결정 | 누가 |
|---|---|
| 빌드 전용 인스턴스 분리 | 소유자 2026-11-29 |
| 빌드마다 새 인스턴스, 끝나면 없앤다 (재사용·상시 운영 없음) | 소유자 2026-12-17 |
| 작업 전달은 S3 + 서명된 주소. SSM·SQS·인스턴스 역할 없음 | 설계 (아래 이유) |
| AMI 를 만들지 않는다. 최신 Amazon Linux 2023 + 켤 때 docker 설치 | 설계 |

SSM 은 빌드 인스턴스에 역할이 필요하고, 명령 인자가 실행 기록에 남는다. S3 서명 주소는 역할이 없어도 되고, 주소가 여는 것은 그 작업의 객체뿐이다.

## 흐름

1. 제어 서버가 작업 번호(임의 값)를 만들고, 단계 칸 N개의 서명 주소(받기·올리기)를 만든다.
2. `ec2.run_instances(LaunchTemplate, UserData=작업 스크립트, MinCount=1, MaxCount=1, TagSpecifications, ClientToken)`.
3. 인스턴스의 스크립트가 `step-1` 객체를 기다린다 -> 실행 -> 로그를 몇 초마다 올린다 -> `result-1` 을 올린다 -> `step-2` 를 기다린다.
4. 단계 종류: `build`(빌드 폴더 tar + 태그 + 시간 제한), `inspect`(USER·ENTRYPOINT·CMD), `push`(ECR 주소 + 로그인 토큰), `stop`.
5. `push`/`stop` 뒤, 또는 기다림·전체 시간 제한을 넘으면 스스로 꺼진다 (`InstanceInitiatedShutdownBehavior=terminate`). 제어 서버도 `terminate_instances` 를 부른다.

단계를 주고받는 이유: 화면+API 함께 배포는 백엔드 이미지의 시작 명령을 읽고 나서 마지막 Dockerfile 을 만들고, 빌드 실패 때 Dockerfile 을 고쳐 다시 빌드한다. 둘 다 제어 서버가 정하고 같은 인스턴스의 이미지·캐시를 써야 한다.

## 비밀과 막는 것

- 빌드 인스턴스: 인스턴스 역할 없음, 인바운드 규칙 없음, `.env`·DB·GitHub 토큰 없음.
- ECR 로그인 토큰은 UserData 에 넣지 않는다. `push` 단계 객체로만 온다 = **남의 코드 실행(빌드)이 끝난 뒤**. 표준 입력으로 `docker login` 하고 객체는 지운다.
- 서명 주소는 UserData 에 있다. 빌드 컨테이너가 읽지 못하게 `HttpTokens=required`, `HttpPutResponseHopLimit=1`, 호스트 방화벽(`DOCKER-USER`)에서 `169.254.169.254` 차단. 뚫려도 여는 것은 그 작업의 객체뿐이다.
- 그래서 빌더가 올리는 결과·로그는 **믿지 않는 입력**이다: 크기 상한, 정해진 모양만 읽기, 로그는 `mask_text`, 로그 속 지시는 따르지 않는다.
- 푸시한 이미지 주소는 제어 서버가 정한다 (빌더의 답을 쓰지 않는다).

## 코드

- 1단계의 `Local_Builder` 에 작업 시작·끝(`open(d_id)`, `close(d_id)`)을 더한다. 로컬은 아무것도 하지 않는다. 파이프라인은 성공·실패 모두에서 `close` 를 부른다.
- `features/builds/remote.py` 의 `Remote_Builder` (같은 메서드, `session` 은 서버 자신의 세션), 인스턴스 스크립트는 `features/builds/agent/`.
- `image_exists` 는 항상 `False` (인스턴스가 없어진다) -> 푸시 실패 뒤 다시 배포는 빌드부터.
- 설정: `BUILDER=remote`, `BUILDER_BUCKET`, `BUILDER_LAUNCH_TEMPLATE_ID`, `BUILDER_MAX_RUNNING`(기본 2). 빠진 값이 있으면 시작 전에 한국어 오류.

## 인프라 (`deploy/server-stack.yaml`)

- 비공개 S3 버킷 (수명 1일, TLS 만).
- 빌더 보안 그룹 (인바운드 없음), 시작 템플릿 (t3.medium, gp3 30GB 종료 때 삭제, 위 메타데이터 설정, 태그 `managed-by`).
- **서버 역할에 더하는 권한** (소유자 승인 필요):
  - `ec2:RunInstances` - 이 시작 템플릿을 통해서만
  - `ec2:CreateTags` - `RunInstances` 때만
  - `ec2:TerminateInstances` - `managed-by: deploy-wizard` 태그가 붙은 것만
  - `ec2:DescribeInstances`
  - 빌더 버킷의 `s3:GetObject`·`PutObject`·`DeleteObject`

## 남는 요금·리소스

- 인스턴스는 빌드하는 동안만. t3.medium 서울 기준 10분에 약 $0.01 (추정, 미확인), 시작에 1~3분 더 (추정, 미측정).
- 고아 방지: 인스턴스 안의 자체 종료 타이머, 서버 시작 때 남은 빌더 종료, `session_end.py`·`cleanup.py` 에 태그 붙은 빌더 인스턴스 종료를 넣는다.
- 새 버킷 객체는 하루 뒤 지워진다.

## 구현 순서

1. 작업 시작·끝 경계와 인스턴스 스크립트 (가짜 S3·가짜 docker 로 시험).
2. `Remote_Builder` (가짜 EC2·S3), 취소·시간 초과·인스턴스 사망 처리.
3. 스택·`session_end.py`·`cleanup.py`, `docs/aws-notes.md` 에 호출 모양 적기 (설치된 SDK 정의로 2026-12-17 확인: `RunInstances` 의 `LaunchTemplate`·`UserData`·`TagSpecifications`·`ClientToken`, `MetadataOptions`, `TerminateInstances(InstanceIds)`, `DescribeInstances`).
4. 실제 AWS 시험 (요금 발생, 시작 전에 묻는다): 정상 빌드, 악의적 레포(메타데이터·환경변수·소켓 접근), 취소, 남은 인스턴스 0.

## 이 단계에서 안 하는 것

- 갤러리 화면 찍기는 계속 제어 서버의 Docker 에서 남의 주소를 연다 (브라우저 컨테이너). 남에게 열기 전에 따로 검토한다.
- 빌드 인스턴스의 바깥 통신 제한·전송량 상한.
- Docker 컨테이너 탈출: 인스턴스를 버리고 역할이 없는 것으로 피해를 줄인다.
