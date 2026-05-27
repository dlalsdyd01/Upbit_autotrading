# Upbit_autotrading

> 뉴스 감성 + 기술 지표 기반 **Upbit 자동매매 봇** · 로컬 LLM(Ollama) 무료 운용 · 웹 대시보드

![Python](https://img.shields.io/badge/Python-3.11-blue) ![FastAPI](https://img.shields.io/badge/FastAPI-async-009688) ![Ollama](https://img.shields.io/badge/LLM-Ollama_qwen2.5-orange) ![License](https://img.shields.io/badge/License-MIT-green)

코인 뉴스 14개 소스를 크롤링 → 로컬 LLM이 감성 분석 → 5가지 기술 지표와 종합 점수화 → Upbit KRW 마켓에서 자동 매수/매도. 모든 결정과 매매 내역은 웹 대시보드에서 실시간 모니터링.

---

## ✨ 핵심 기능

- **뉴스 감성 분석** — 한국/영어 14개 소스(토큰포스트, 블록미디어, 코인데스크, Reddit 등) 자동 크롤링 + Ollama LLM이 감성/임팩트/관련 코인 추출
- **5가지 기술 지표** — RSI(14), MACD histogram, 호가창 매수/매도 압력, 김치 프리미엄, CoinGecko 트렌딩
- **AI 코인 풀 선정** — 261개 KRW 마켓 → 알고리즘 점수화 → 매매 후보 30개 풀, 1시간마다 갱신
- **점수 기반 비례 배분 매수** — LLM 신뢰도 + 지표 점수 합산, 예산을 자동 분배 (코인당 최대 한도 캡)
- **이중 안전망 매도** — (1) 자동 룰: -5% 손절 / +8% 익절 2분 주기, (2) AI 판단: 15분 주기
- **실시간 대시보드** — 평가금/오늘수익률/현금/포지션 카드, 12h 평가금 차트, 보유 코인 카드(미니 sparkline), 코인 상세 모달
- **리스크 게이트** — 코인당 한도, 전체 매수 한도, 일일 손실 한도, Kill switch 토글
- **자동 스케줄러** — 뉴스 크롤(10m) / 풀 갱신(60m) / 매매 결정(15m) / 자동 손절익절(2m) / 평가금 스냅샷(5m)

---

## 📸 스크린샷

대시보드 (보유 5코인 카드, 트렌딩, 평가금 추이)
<img width="1710" height="980" alt="스크린샷 2026-05-28 오전 12 59 37" src="https://github.com/user-attachments/assets/7c575ada-801c-457b-a576-392d202925bf" />


---

## 🏗️ 아키텍처

```
┌─────────────────────────────────────────────────────────────┐
│                    [APScheduler 5 jobs]                     │
├─────────────────────────────────────────────────────────────┤
│  뉴스 크롤(10m)  →  Ollama 감성분석  →  SQLite             │
│        ↓                                                    │
│  풀 선정(60m)   →  거래량+변동성+감성 점수  →  Top 30      │
│        ↓                                                    │
│  매매 결정(15m) →  LLM + RSI/MACD/호가/김프  →  Upbit 주문│
│        ↓                                                    │
│  스냅샷(5m)     →  평가금 기록  →  PnL 차트                │
│        ↓                                                    │
│  자동 손절익절(2m) →  -5%/+8% 검사  →  즉시 매도          │
└─────────────────────────────────────────────────────────────┘
                            ↓
              FastAPI + Jinja2 + Tailwind + Chart.js
                            ↓
                    http://localhost:8000
```

---

## 🚀 빠른 시작

### 1) 필수 사전 준비

- Python 3.11+
- [conda](https://anaconda.org/) 또는 venv
- [Ollama](https://ollama.com) 설치 + 모델 다운로드
  ```bash
  brew install ollama         # macOS
  ollama serve &              # 백그라운드 데몬
  ollama pull qwen2.5:7b      # ~4.5GB
  ```
- Upbit API 키 ([발급 가이드](https://docs.upbit.com/docs/create-authorization-request))
  - 권한: 자산조회 / 주문조회 / 주문하기 만 체크. **출금하기는 절대 체크 ❌**

### 2) 설치

```bash
git clone https://github.com/dlalsdyd01/Upbit_autotrading.git
cd Upbit_autotrading

# 가상환경
conda create -n upbit2 python=3.11 -y
conda activate upbit2

# 의존성
pip install -r requirements.txt

# 환경변수
cp .env.example .env
# .env 열어서 UPBIT_ACCESS_KEY / UPBIT_SECRET_KEY 입력
```

### 3) 실행

```bash
uvicorn app.main:app --port 8000
```

브라우저에서 **http://localhost:8000** 접속.

---

## ⚠️ 안전 가이드 (필독)

이 봇은 **실주문**을 보냅니다. 처음 가동 전 반드시:

1. **소액 시작** — `.env`에서 `MAX_POSITION_KRW=10000`, `MAX_TOTAL_KRW=100000` 이하 권장
2. **출금 권한 절대 X** — API 키 발급 시 "출금하기" 체크하지 마세요. 봇이 출금 사고 내면 복구 불가
3. **KILL_SWITCH 위치 확인** — 비상시 [/settings](http://localhost:8000/settings) → 긴급 정지
4. **컴퓨터 절전 비활성화** — 봇 도중 Mac 잠자면 손절 자동 작동 안 함. `caffeinate -d uvicorn ...` 또는 시스템 설정 변경

이 봇은 학습/실험 목적입니다. **수익 보장 안 함**. 손실은 본인 책임.

---

## 🧠 매수/매도 로직

### 매수 결정 (15분마다)
풀 상위 10개 코인 각각에 대해 LLM이 BUY/SELL/HOLD 판단. BUY 후보들 점수화:

```
score = 0.6 × LLM 신뢰도 + 0.4 × 지표 점수

지표 점수 = 평균(
  sentiment (-1~+1 → 0~1),
  RSI (30 이하 1점, 70 이상 0점),
  MACD histogram (양수 1점, 음수 0.2점),
  호가창 imbalance (-1~+1 → 0~1),
  김치 프리미엄 (음수 1점, 4%+ 0점)
)
+ CoinGecko 트렌딩이면 +0.1 가산
```

점수 높은 순으로 예산 비례 배분, 코인당 `MAX_POSITION_KRW` 캡 적용.

### 매도 결정 (2가지 경로)
1. **자동 룰** (2분마다, LLM 안 거침):
   - PnL ≤ -5% → 즉시 손절
   - PnL ≥ +8% → 즉시 익절
2. **LLM 판단** (15분마다): 감성 급락, RSI 80+ + 매도세 강함, MACD 음전환 등

매도는 항상 **전량**.

---

## 📁 디렉터리 구조

```
app/
  api/         FastAPI 라우터 (dashboard / trades / news / pool / settings / coin)
  core/        Upbit 클라이언트, 스케줄러, DB, 런타임 상태, 시간 유틸
  crawlers/    뉴스 사이트별 크롤러 11개 (한국 3 + 영어 6 + Reddit + CryptoPanic)
  sentiment/   Ollama 감성 분석 + 파이프라인
  ai/          코인 풀 선정, 매매 결정
  trader/      주문 실행, 리스크 게이트, 자동 손절익절, 점수 배분, 포트폴리오 평가
  models/      SQLAlchemy 모델 (news / score / trade / portfolio)
  indicators.py  RSI / MACD / 호가창 / 김프 / 트렌딩
  web/         Jinja2 템플릿 + static
config/        pydantic-settings
tests/
```

---

## 🛠️ 기술 스택

- **백엔드**: FastAPI · Uvicorn · APScheduler · SQLAlchemy 2.0 async · aiosqlite
- **LLM**: Ollama (qwen2.5:7b 권장, 로컬 실행 무료)
- **거래소**: pyupbit (Upbit REST)
- **데이터**: httpx · feedparser · selectolax · pandas
- **프론트**: Jinja2 · Tailwind CDN · Chart.js · HTMX
- **로깅**: loguru

---

## 📊 데이터 소스

| 분류 | 소스 |
|---|---|
| 🇰🇷 한국 | TokenPost, BlockMedia, BeInCrypto KR |
| 🌐 영어 메이저 | CoinDesk, Cointelegraph, Decrypt, The Block, CryptoSlate, Bitcoinist |
| 💬 커뮤니티 | Reddit (CryptoCurrency, Bitcoin, ethereum, altcoin, CryptoMarkets) |
| 🗳️ 애그리게이터 | CryptoPanic (군중 투표 기반, API 키 필요) |

---

## 🤝 기여

이슈/PR 환영. 새 크롤러 추가는 `app/crawlers/`에 `RSSCrawler` 상속 클래스 하나 만들고 `app/sentiment/scorer.py`의 `CRAWLERS` 리스트에 등록만 하면 됩니다.

---
