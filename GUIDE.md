# B3-1 · 클라우드 웹 배포

[Codyssey](https://github.com/chunRam/codyssey) / AI·SW 기초 / B3-1

**VPC · EC2 · IAM**

## 미션 목표

외부 요청이 웹 서버에 도달하는 경로를 설계하고, 네트워크와 접근 권한을 각각 검증한다.

- VPC, 서브넷, 인터넷 게이트웨이와 EC2의 관계를 구성도에 표시한다.
- 보안 그룹과 IAM 권한을 점검하고 외부 HTTP 요청 결과를 기록한다.
- 접속 장애의 원인과 해결 과정을 정리하고 실습 리소스 삭제를 확인한다.

## 검증 현황

**실습 전 · 외부 접속 방식 B**를 선택했다. 검증 주소 형식은 `http://<EC2 공인 IPv4>/health`이며 성공 조건은 **HTTP 200, 본문 `OK`와 줄바꿈 한 개**다. 브라우저 캐시나 화면 디자인에 의존하지 않고 상태 코드와 본문을 함께 비교할 수 있다.

| 항목 | 현재 근거 |
| --- | --- |
| 설계 및 자동화 | [구성도 PNG](docs/architecture.png) · [실습 스크립트](scripts/lab.py) · [IAM 정책 생성기](scripts/policy.py) |
| 실제 로컬 실행 | [Docker 로그](docs/local-test.log) · [404 재현과 해결](docs/troubleshooting.md) · 오프라인 테스트 15건 통과 |
| AWS 인증 및 배포 | 로컬 SDK에 자격 증명이 없어 STS 호출 전 중단. AWS 자원 생성·삭제 미실행 |
| 실제 URL / 검증 시각 | 미발급 / 미검증 |
| 외부 응답 / EC2의 Docker 화면 | 미촬영 / 미촬영 |
| 정리 및 비용 | [실습 후 확인할 체크리스트](docs/cleanup-checklist.md) · 미확인 |

## 네트워크를 읽는 법

![서울 리전의 VPC, 퍼블릭 서브넷, 인터넷 게이트웨이, 보안 그룹과 Nginx 요청 경로](docs/architecture.png)

1. VPC는 격리된 주소 공간이다. 그 안의 한 가용 영역에 `10.0.1.0/24` 서브넷을 만들고 라우팅 테이블을 명시적으로 연결한다. VPC 내부의 `local` 경로만 있으면 인터넷 목적지로 가는 경로가 없다. `0.0.0.0/0 → IGW`가 외부 요청에 대한 응답과 패키지 다운로드의 기본 경로다.
2. 외부에서 EC2 공인 IPv4로 보낸 요청은 VPC에 연결된 IGW의 주소 변환을 거쳐 서브넷 안의 EC2 네트워크 인터페이스로 전달된다. 라우팅과 함께 공인 IP, 보안 그룹, 실제 수신 프로세스가 모두 필요하다. [AWS 인터넷 연결 안내](https://docs.aws.amazon.com/vpc/latest/userguide/working-with-igw.html)
3. 보안 그룹(SG)은 인터페이스의 통신을 제어한다. 공개 웹용 TCP 80만 모든 IPv4에 허용하고 SSH 22는 접속자의 공인 IPv4 한 개(`/32`)만 허용한다. 무차별 로그인 시도를 줄이기 위해 관리 포트는 좁게 유지한다. DB가 필요해지면 사설 서브넷에서 앱 SG만 허용한다. 호스트의 8080, DB 포트, 인바운드 443, 전체 포트 공개 규칙은 없다.
4. 기본 전체 송신을 제거하고 HTTPS 다운로드와 외부 점검용 TCP 443 송신만 추가한다. [SG는 연결 상태를 추적](https://docs.aws.amazon.com/vpc/latest/userguide/vpc-security-groups.html)하므로 허용된 요청의 응답을 위해 별도 임시 포트를 열 필요가 없다.
5. IAM은 AWS API를 호출할 주체와 작업·리소스를 제한한다. 전용 사용자 또는 Role 하나에 서울의 필요한 EC2 조회·생성·연결·정리 작업만 부여한다. 생성 요청에 실습 태그를 요구하고 기존 자원 변경은 해당 태그로 제한한다. 목록 조회는 서울의 다른 자원 정보도 볼 수 있다. EC2 자체에는 인스턴스 Role을 연결하지 않는다. 관리자 정책, S3, RDS, IAM 변경 및 임의 태그 변경 권한은 사용하지 않는다. [EC2 권한 표](https://docs.aws.amazon.com/service-authorization/latest/reference/list_ec2.html)

## 먼저 로컬에서 재현하기

macOS 또는 Linux에서 Python 3.11 이상, Bash, OpenSSH, curl, 실행 중인 Docker를 준비한다. 이 README가 있는 폴더에서 실행한다.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
bash tests/local.sh
```

첫 테스트는 가짜 EC2 응답과 SDK 요청 형식 검사로 배포·정리 순서, 잘못된 SSH 범위, ID 불일치, 잔여 볼륨과 외부 응답 판정을 확인한다. AWS 연결은 없다. 두 번째 테스트는 실제 Nginx를 두 번 실행하며 첫 실행 시 공개 이미지를 내려받을 수 있다. 임시 포트를 `127.0.0.1`에만 열고 종료 시 테스트 컨테이너를 제거한다. 장애 설정의 404와 복구 후 200이 모두 확인돼야 성공한다.

[실행 파일](web/run.sh)은 공식 `nginx:stable-alpine`에서 확인한 이미지 `nginx@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce`를 사용한다. EC2의 cloud-init이 Docker를 설치하고 `/opt/b31`에서 `docker run -d --restart unless-stopped` 방식으로 실행한다. 매핑은 **EC2 TCP 80 → 컨테이너 TCP 8080**이다. Nginx는 일반 사용자로 실행하며 [설정](web/nginx.conf)을 읽기 전용으로 마운트한다. `/`의 응답은 `Hello Cloud`다. 선택 과제인 HTTPS 도메인과 인증서는 구성하지 않았다. HTTP에는 민감한 내용을 보내지 않는다.

구성도만 다시 만들려면 macOS에서 `python -m pip install Pillow` 후 `python scripts/diagram.py`를 실행한다.

## 승인된 AWS 실습 절차

**이하 단계는 실제 실습 시에만 사용한다.** 배포부터 자원 비용이 발생할 수 있다. 계정 관리자가 [프리 티어 적용 범위](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-free-tier-usage.html)와 남은 기간·크레딧, [공인 IPv4 비용](https://aws.amazon.com/vpc/pricing/), EBS와 네트워크 사용량을 확인하고 타 실습 사용분까지 합산한다. 무료 범위를 확인할 수 없으면 배포하지 않는다. 코드의 대상 표시 확인과 실행 옵션은 잔액 검사를 대신하지 못한다.

### 1. 인증과 정책 준비

계정 담당자가 마련한 별도 실습 사용자 또는 Role의 SDK 프로필로 로그인한다. 아래 `b31`은 예시 프로필명이다. 루트 계정은 사용하지 않는다. 개인 키나 AWS 액세스 키를 코드 또는 채팅에 붙여 넣지 않는다.

```bash
export AWS_PROFILE=b31
python scripts/lab.py auth
python scripts/lab.py prepare --ssh-ip '내_현재_공인_IPv4'
```

`auth`는 서울 STS로 호출 주체를 확인한다. `prepare`는 동일한 인증 후 로컬에만 파일을 쓴다. 공유기 또는 VPN을 거친 실제 외부 출구 IPv4를 접두사 없이 입력한다. 출력된 `b31-…` 값을 보관한다. 담당자는 `.local/policy.json`을 검토해 해당 실습 주체에만 고객 관리형 정책으로 연결한다. 다른 광범위한 허용 정책이 함께 있으면 권한이 합쳐지므로 배포하지 않는다. 정책 연결은 이 스크립트가 수행하지 않는다.

### 2. 배포와 진단

```bash
RUN='prepare에서_출력된_실습_ID'
python scripts/lab.py deploy --confirm "$RUN" --free-tier-confirmed
python scripts/lab.py inspect
```

서울 리전의 무료 대상 표시가 있는 Amazon Linux 2023 x86_64 AMI와 `t3.micro` 1대, CPU 크레딧 standard, 암호화된 gp3 8GiB와 IMDSv2를 사용한다. 키는 로컬에서 한 쌍만 생성하고 공개 키만 등록한다. `.local/`에는 개인 키, 상태, 정책, 실행 로그가 있으므로 공유하거나 Git에 넣지 않는다. 실행 중 상태 파일을 지우거나 태그를 변경하지 않는다.

`running`이어도 초기화가 진행 중일 수 있다. [Docker 설치](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-docker.html)와 이미지 내려받기가 끝난 후 검증한다. **배포 중 오류가 나면 재배포하지 말고 즉시 `inspect`로 부분 생성 내역을 확인하고 4단계로 이동한다.** 실패 시 자동으로 자원이 소멸하지 않는다.

### 3. 외부 PC에서 검증하고 증빙 남기기

```bash
python scripts/lab.py verify
```

라우팅·SG·디스크를 점검한 다음 [EC2 콘솔의 SSH 호스트 지문](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/connection-prereqs-general.html)과 비교한다. 일치하면 SSH로 Docker 실행 상태, `http://localhost/` 200, 내부 `/health` 및 `https://example.com/` 200을 검사한다. 마지막으로 이 PC에서 공인 IP에 직접 GET을 보낸다. 지문이 없으면 초기화와 콘솔 출력을 확인한 후 재시도한다. 지문 불일치 시 접속을 강행하지 않는다.

출력의 실제 IP를 아래에 넣고 두 화면을 각각 캡처한다. 외부 요청은 EC2 밖에서 실행한다.

```bash
IP='inspect에서_확인한_공인_IPv4'
ssh -F /dev/null -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes \
  -o UserKnownHostsFile=.local/known_hosts -i ".local/$RUN" "ec2-user@$IP" \
  'sudo docker ps --filter name=b31-web && curl -i http://localhost/'
printf 'GET http://%s/health\n' "$IP"
curl --noproxy '*' -i --max-time 8 "http://$IP/health"
```

실제 **Up 및 포트 매핑** 화면을 `docs/docker-ps.png`, **URL과 200 및 본문 OK** 화면을 `docs/external-health.png`로 보관한다. 계정 정보와 개인 경로를 가리고 위 현황 표에 실제 URL·검증 시각·이미지 링크를 기록한다. 정리 후에는 IP가 재할당될 수 있으므로 과거 검증 주소임을 표시한다.

### 4. 즉시 정리

```bash
python scripts/lab.py inspect
python scripts/lab.py cleanup --confirm "$RUN"
python scripts/lab.py inspect
```

같은 계정·실습 ID와 자원 목록을 대조한 뒤에만 종료한다. 종료 요청 전에 루트 EBS 한 개와 기본 네트워크 인터페이스 한 개의 ID, 연결 상태와 자동 삭제 설정을 검사한다. 목록이 다르면 종료 요청을 보내지 않는다. 초기화 중이라면 잠시 후 다시 조회하고, 추가 장치가 있다면 소유자와 연결 목적을 확인한다. 이미 종료 중인 인스턴스는 종료가 끝날 때까지 기다린다. [정리 체크리스트](docs/cleanup-checklist.md)에 종료 근거를 남긴다. [장애 분석 및 평가 질문](docs/troubleshooting.md)에서 외부 접속 실패, IAM 거부, 트래픽 증가와 비용 추적 순서를 확인할 수 있다.

---

← [B2-2 Git 협업 실습](https://github.com/chunRam/codyssey-b2-2-git-collaboration)　·　[전체 미션](https://github.com/chunRam/codyssey)　·　[B3-2 AI GitGen](https://github.com/chunRam/codyssey-ai-gitgen) →
