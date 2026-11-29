from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """全局配置：环境变量 > .env > 默认值。"""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # 火山引擎 Ark（默认）。也可换成 https://api.deepseek.com
    llm_api_key: str = ""
    llm_base_url: str = "https://ark.cn-beijing.volces.com/api/v3"
    llm_model: str = "deepseek-v3-250324"
    llm_timeout: float = 120.0

    # 执行开关：False 时后端拒绝任何写操作，只允许 dry-run
    allow_execute: bool = True
    # 前端默认勾选「试运行」
    dry_run_default: bool = True

    inventory_path: str = "devices.yaml"


settings = Settings()
