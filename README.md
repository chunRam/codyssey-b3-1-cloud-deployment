# B3-1 · 클라우드 웹 배포

서울 리전의 EC2 한 대에서 Nginx를 실행하고 외부 요청이 인터넷 게이트웨이와 보안 그룹을 거쳐 웹 서버에 도달하는지 확인하는 실습입니다.

## 실행 방법

**현재 확인한 범위는 로컬 실습까지입니다.** AWS 계정 인증 후 실제 URL, 외부 접속 화면과 자원 정리 결과를 추가해야 합니다. 외부 접속 검증은 방식 B를 선택했습니다. `GET http://<EC2 공인 IPv4>/health`의 기대 응답은 HTTP 200과 `OK`입니다.

Python 3.11 이상과 Docker, Bash, OpenSSH, curl이 필요합니다. Docker를 실행한 다음 `requirements.txt`가 있는 폴더에서 터미널을 여세요.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
bash tests/local.sh
```

첫 명령 묶음은 모의 AWS 응답으로 배포와 정리 절차를 검사합니다. 마지막 명령은 로컬 Nginx에서 `/health` 요청이 404에서 200으로 바뀌는 과정을 재현합니다. [로컬 실행 로그](docs/local-test.log)와 비교하세요.

실제 AWS 실습은 [인증·배포·검증·정리 순서](GUIDE.md#승인된-aws-실습-절차)를 따르세요. 시작 전에 무료 사용 범위와 실습용 IAM 권한을 확인하세요.

## 평가 문항별 바로가기

| 평가 문항 | 하이퍼링크 |
|---|---|
| 1. 네트워크와 웹 서버 실습 | [구성도](docs/architecture.png) · [배포와 검증](scripts/lab.py) · [정리 체크리스트](docs/cleanup-checklist.md) |
| 2. 외부 요청 경로와 접근 제한 | [요청 흐름과 포트](GUIDE.md#네트워크를-읽는-법) · [Nginx 설정](web/nginx.conf) |
| 3. 기본 경로, 보안 그룹, IAM | [최소 권한 정책](scripts/policy.py) · [404 원인과 조치](docs/troubleshooting.md) |
| 4. 장애 진단, 확장과 비용 추적 | [장애 진단과 확장](docs/troubleshooting.md#aws-실습-중-문제가-생길-때의-점검-순서) · [예상 밖 비용 추적](docs/cleanup-checklist.md#4-예상-밖-비용-추적) |
| 5. 선택 과제 | [HTTPS와 도메인 구성 여부](GUIDE.md#먼저-로컬에서-재현하기) |
