from decimal import Decimal
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    supabase_url: str
    supabase_anon_key: str
    supabase_service_role_key: str | None = None
    supabase_jwt_secret: str | None = None
    cors_origins: str = "*"
    admin_access_key: str | None = None

    # Feedback AI setelah check-in mood (Google Gemini, REST generateContent).
    # Tanpa API key, endpoint tetap membalas feedback dari template lokal.
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    gemini_timeout_seconds: float = 8.0

    # Pembayaran simulasi: komisi Jiwara (persen dari harga) + biaya layanan flat ke user.
    komisi_persen_psikolog: Decimal = Decimal("15")
    komisi_persen_event: Decimal = Decimal("10")
    biaya_layanan: Decimal = Decimal("2500")
    batas_bayar_menit: int = 30
    # Simulasi pembayaran (tanpa gateway). Set PAYMENTS_SIMULATION_ENABLED=false
    # begitu payment gateway nyata dipasang, supaya user tidak bisa melunasi sendiri.
    payments_simulation_enabled: bool = True

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def has_service_role(self) -> bool:
        return bool(self.supabase_service_role_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
