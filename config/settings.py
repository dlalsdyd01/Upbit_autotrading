from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    UPBIT_ACCESS_KEY: str = ""
    UPBIT_SECRET_KEY: str = ""

    # 로컬 LLM (Ollama). 외부 API 호출 없음.
    OLLAMA_BASE_URL: str = "http://127.0.0.1:11434"
    OLLAMA_MODEL: str = "qwen2.5:7b"
    OLLAMA_TIMEOUT_SEC: int = 120

    # CryptoPanic (뉴스 애그리게이터 + 사용자 투표). 무료 발급: cryptopanic.com/developers/api
    CRYPTOPANIC_API_KEY: str = ""

    # Trading is always live. 안전장치는 아래 금액 상한으로 건다.
    KILL_SWITCH: bool = False  # True면 모든 신규 주문 차단 (Settings에서 토글)

    MAX_POSITION_KRW: float = 10_000
    MAX_TOTAL_KRW: float = 100_000
    MAX_POSITIONS: int = 5  # 동시 보유 가능한 코인 종류 수 상한
    STOP_LOSS_PCT: float = -5.0
    TAKE_PROFIT_PCT: float = 8.0
    DAILY_LOSS_LIMIT_KRW: float = 20_000
    MIN_ORDER_KRW: float = 5_000  # Upbit 최소 주문금액

    COIN_POOL_SIZE: int = 30
    DECIDE_CONFIDENCE_MIN: float = 0.7

    NEWS_CRAWL_INTERVAL_MIN: int = 10
    POOL_REFRESH_INTERVAL_MIN: int = 60
    DECIDE_INTERVAL_MIN: int = 15

    WEB_HOST: str = "127.0.0.1"
    WEB_PORT: int = 8000

    DATABASE_URL: str = "sqlite+aiosqlite:///./data/upbit2.db"

    @property
    def project_root(self) -> Path:
        return PROJECT_ROOT


settings = Settings()
