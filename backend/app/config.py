"""应用配置：全部通过环境变量覆盖。"""
from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./data/pybuild.db"
    pybuild_secret_key: str = "pybuild-dev-secret-change-me"
    # 演示 / 测试模式：不依赖 Docker 与真实 Git，模拟构建流程与日志
    pybuild_dry_run: bool = True
    pybuild_seed_demo: bool = True
    pybuild_work_dir: str = "./data/work"
    pybuild_max_concurrency: int = 2
    # 演示模式下每行模拟日志之间的间隔（秒）
    pybuild_dry_run_step_delay: float = 0.35
    # git / 仓库连通性测试超时（秒）
    pybuild_git_timeout: int = 30
    cors_origins: str = "*"

    @field_validator("pybuild_max_concurrency")
    @classmethod
    def _positive(cls, v: int) -> int:
        return max(1, v)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
