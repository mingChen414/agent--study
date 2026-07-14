"""意图增强器的版本化业务默认策略。"""

from dataclasses import dataclass

from backend.nl2sql.models import MAX_TOP_N


@dataclass(frozen=True, slots=True)
class EnhancementPolicy:
    """控制哪些缺失信息可以安全地使用默认值。

    默认值集中在这里，避免散落在多个 ``if`` 中。部署方也可以关闭自动
    补全，让缺失字段进入追问流程。
    """

    policy_version: str = "intent-enhancer/v1"
    default_to_latest_time: bool = True
    default_to_point_analysis: bool = True
    default_ranking_limit: int = 10

    def __post_init__(self) -> None:
        if not isinstance(self.policy_version, str) or not self.policy_version.strip():
            raise ValueError("policy_version must not be empty")
        if not isinstance(self.default_to_latest_time, bool):
            raise TypeError("default_to_latest_time must be bool")
        if not isinstance(self.default_to_point_analysis, bool):
            raise TypeError("default_to_point_analysis must be bool")
        if (
            not isinstance(self.default_ranking_limit, int)
            or isinstance(self.default_ranking_limit, bool)
            or not 1 <= self.default_ranking_limit <= MAX_TOP_N
        ):
            raise ValueError(
                f"default_ranking_limit must be between 1 and {MAX_TOP_N}"
            )
