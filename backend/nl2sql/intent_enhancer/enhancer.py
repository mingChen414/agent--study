"""IntentEnhancer：确定性意图增强流程的唯一编排入口。"""

from __future__ import annotations

from backend.nl2sql.models import IntentType, QueryIntent

from .contracts import EnhancementContext, EnhancementResult
from .rules import (
    AnalysisDefaultRule,
    PrincipalContextRule,
    SemanticResolutionRule,
    TimeDefaultRule,
    TimeExpressionRule,
)
from .validator import BusinessIntentValidator, ClarificationPlanner


class IntentEnhancer:
    """按固定顺序解析、补全、校验并重建一个 QueryIntent。

    本类不是会无限重试的 Agent Loop。每个请求只执行一次确定性流水线；
    无法安全补全的内容会进入 ClarificationSpec，由 API 返回给用户追问。
    """

    def __init__(
        self,
        *,
        semantic_rule: SemanticResolutionRule,
        principal_rule: PrincipalContextRule,
        time_expression_rule: TimeExpressionRule,
        time_rule: TimeDefaultRule,
        analysis_rule: AnalysisDefaultRule,
        validator: BusinessIntentValidator,
        clarification_planner: ClarificationPlanner,
    ) -> None:
        self._semantic_rule = semantic_rule
        self._principal_rule = principal_rule
        self._time_expression_rule = time_expression_rule
        self._time_rule = time_rule
        self._analysis_rule = analysis_rule
        self._validator = validator
        self._clarification_planner = clarification_planner

    def enhance(
        self,
        intent: QueryIntent,
        context: EnhancementContext,
    ) -> EnhancementResult:
        if not isinstance(intent, QueryIntent):
            raise TypeError("intent must be a QueryIntent")
        if not isinstance(context, EnhancementContext):
            raise TypeError("context must be an EnhancementContext")

        # UNSUPPORTED 已经是终态。增强器不能把拒绝的请求重新包装成数据查询。
        if intent.intent_type is IntentType.UNSUPPORTED:
            return EnhancementResult(
                original_intent=intent,
                enhanced_intent=intent,
            )

        decisions = []

        metrics, metric_decisions = self._semantic_rule.resolve_metrics(
            intent.metrics
        )
        decisions.extend(metric_decisions)

        organizations, organization_decisions = (
            self._semantic_rule.resolve_organizations(intent.organizations)
        )
        decisions.extend(organization_decisions)

        organization_scope, organizations, principal_decisions = (
            self._principal_rule.apply(
                intent.organization_scope,
                organizations,
                context,
            )
        )
        decisions.extend(principal_decisions)

        time, time_expression_decisions = self._time_expression_rule.apply(
            intent.time,
            context,
        )
        decisions.extend(time_expression_decisions)

        time, time_decisions = self._time_rule.apply(time, context)
        decisions.extend(time_decisions)

        analysis, analysis_decisions = self._analysis_rule.apply(
            intent.analysis
        )
        decisions.extend(analysis_decisions)

        issues = self._validator.validate(
            metrics=metrics,
            organization_scope=organization_scope,
            organizations=organizations,
            time=time,
            analysis=analysis,
            filters=intent.filters,
        )
        clarification = self._clarification_planner.plan(issues)

        # 不使用 model_copy(update=...)：Pydantic 的 model_copy 默认不会重新
        # 执行全部校验。这里从完整 payload 重建，确保增强结果仍满足所有不变量。
        payload = intent.model_dump(mode="python")
        payload.update(
            metrics=metrics,
            organization_scope=organization_scope,
            organizations=organizations,
            time=time,
            analysis=analysis,
            clarification=clarification,
        )
        enhanced_intent = QueryIntent.model_validate(payload)

        return EnhancementResult(
            original_intent=intent,
            enhanced_intent=enhanced_intent,
            decisions=tuple(decisions),
            issues=issues,
        )
