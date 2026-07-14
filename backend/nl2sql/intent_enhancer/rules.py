"""第一版意图增强器使用的确定性规则。

规则只做单一类型的补全，不负责决定最终是否追问。所有修改都会返回新的
不可变对象，并产生 ``EnhancementDecision``，不会原地修改 QueryIntent。
"""

from __future__ import annotations

from backend.nl2sql.models import (
    AnalysisSpec,
    AnalysisType,
    IntentField,
    MetricRef,
    OrganizationRef,
    OrganizationScope,
    ResolutionType,
    TimeGranularity,
    TimeMode,
    TimeSpec,
)
from backend.nl2sql.semantic_catalog import (
    SemanticCatalog,
    SemanticResolver,
    normalize_semantic_text,
)

from .contracts import (
    EnhancementContext,
    EnhancementDecision,
    EnhancementSource,
)
from .policy import EnhancementPolicy
from .time_resolver import TimeExpressionResolver


class SemanticResolutionRule:
    """用受控语义目录重新解析模型提取出的指标词和机构词。"""

    RULE_ID = "semantic-catalog-resolution"

    def __init__(self, resolver: SemanticResolver) -> None:
        if not isinstance(resolver, SemanticResolver):
            raise TypeError("resolver must be a SemanticResolver")
        self._resolver = resolver

    def resolve_metrics(
        self,
        metrics: tuple[MetricRef, ...],
    ) -> tuple[tuple[MetricRef, ...], tuple[EnhancementDecision, ...]]:
        resolved_metrics: list[MetricRef] = []
        decisions: list[EnhancementDecision] = []
        seen_codes: set[str] = set()

        for original in metrics:
            resolved = self._resolver.resolve_metric(original.raw_text)
            if resolved != original:
                decisions.append(
                    self._decision(
                        field=IntentField.METRIC,
                        original_value=(
                            original.metric_code or original.resolution.value
                        ),
                        enhanced_value=self._metric_result_value(resolved),
                        reason=(
                            f"根据语义目录重新解析指标“{original.raw_text}”"
                        ),
                    )
                )

            # 两个不同说法可能都指向同一指标。保留一个即可，避免 SQL
            # 规划器重复生成同一指标列。
            if resolved.metric_code is not None:
                if resolved.metric_code in seen_codes:
                    decisions.append(
                        EnhancementDecision(
                            field=IntentField.METRIC,
                            source=EnhancementSource.DERIVED_RULE,
                            rule_id="deduplicate-resolved-metric",
                            original_value=resolved.raw_text,
                            enhanced_value=resolved.metric_code,
                            reason="同一标准指标只保留一次",
                        )
                    )
                    continue
                seen_codes.add(resolved.metric_code)
            resolved_metrics.append(resolved)

        return tuple(resolved_metrics), tuple(decisions)

    def resolve_organizations(
        self,
        organizations: tuple[OrganizationRef, ...],
    ) -> tuple[tuple[OrganizationRef, ...], tuple[EnhancementDecision, ...]]:
        resolved_organizations: list[OrganizationRef] = []
        decisions: list[EnhancementDecision] = []
        seen_codes: set[str] = set()

        for original in organizations:
            resolved = self._resolver.resolve_organization(original.raw_text)
            if resolved != original:
                decisions.append(
                    self._decision(
                        field=IntentField.ORGANIZATION,
                        original_value=(
                            original.organization_code
                            or original.resolution.value
                        ),
                        enhanced_value=self._organization_result_value(resolved),
                        reason=(
                            f"根据语义目录重新解析机构“{original.raw_text}”"
                        ),
                    )
                )

            if resolved.organization_code is not None:
                if resolved.organization_code in seen_codes:
                    decisions.append(
                        EnhancementDecision(
                            field=IntentField.ORGANIZATION,
                            source=EnhancementSource.DERIVED_RULE,
                            rule_id="deduplicate-resolved-organization",
                            original_value=resolved.raw_text,
                            enhanced_value=resolved.organization_code,
                            reason="同一标准机构只保留一次",
                        )
                    )
                    continue
                seen_codes.add(resolved.organization_code)
            resolved_organizations.append(resolved)

        return tuple(resolved_organizations), tuple(decisions)

    @classmethod
    def _decision(
        cls,
        *,
        field: IntentField,
        original_value: str,
        enhanced_value: str,
        reason: str,
    ) -> EnhancementDecision:
        return EnhancementDecision(
            field=field,
            source=EnhancementSource.SEMANTIC_CATALOG,
            rule_id=cls.RULE_ID,
            original_value=original_value,
            enhanced_value=enhanced_value,
            reason=reason,
        )

    @staticmethod
    def _metric_result_value(metric: MetricRef) -> str:
        if metric.metric_code is not None:
            return metric.metric_code
        if metric.candidates:
            return "candidates:" + ",".join(metric.candidates)
        return metric.resolution.value

    @staticmethod
    def _organization_result_value(organization: OrganizationRef) -> str:
        if organization.organization_code is not None:
            return organization.organization_code
        if organization.candidates:
            return "candidates:" + ",".join(organization.candidates)
        return organization.resolution.value


class PrincipalContextRule:
    """只使用可信 Principal 解析“我行、本机构”等当前机构表达。"""

    RULE_ID = "resolve-current-principal-organization"
    _CURRENT_TERMS = frozenset(
        normalize_semantic_text(term)
        for term in ("我行", "本行", "本机构", "当前机构", "我们银行")
    )

    def __init__(self, catalog: SemanticCatalog) -> None:
        if not isinstance(catalog, SemanticCatalog):
            raise TypeError("catalog must be a SemanticCatalog")
        self._catalog = catalog

    def apply(
        self,
        scope: OrganizationScope,
        organizations: tuple[OrganizationRef, ...],
        context: EnhancementContext,
    ) -> tuple[
        OrganizationScope,
        tuple[OrganizationRef, ...],
        tuple[EnhancementDecision, ...],
    ]:
        principal_organization = self._principal_organization(context)

        if scope is OrganizationScope.CURRENT:
            # 增强后的 Intent 使用 EXPLICIT + 标准编码，SQL 规划器不再需要
            # 理解 CURRENT，也不会接收模型自行填写的机构编码。
            if principal_organization is None:
                return OrganizationScope.EXPLICIT, (), ()
            reference = self._reference("我行", principal_organization)
            return (
                OrganizationScope.EXPLICIT,
                (reference,),
                (
                    self._decision(
                        original_value=OrganizationScope.CURRENT.value,
                        reference=reference,
                    ),
                ),
            )

        if scope is not OrganizationScope.EXPLICIT or not organizations:
            return scope, organizations, ()

        updated: list[OrganizationRef] = []
        decisions: list[EnhancementDecision] = []
        seen_codes: set[str] = set()
        for reference in organizations:
            is_current_term = (
                normalize_semantic_text(reference.raw_text)
                in self._CURRENT_TERMS
            )
            if is_current_term and principal_organization is not None:
                enhanced = self._reference(
                    reference.raw_text,
                    principal_organization,
                )
                decisions.append(
                    self._decision(
                        original_value=reference.raw_text,
                        reference=enhanced,
                    )
                )
            else:
                enhanced = reference

            if enhanced.organization_code is not None:
                if enhanced.organization_code in seen_codes:
                    decisions.append(
                        EnhancementDecision(
                            field=IntentField.ORGANIZATION,
                            source=EnhancementSource.DERIVED_RULE,
                            rule_id="deduplicate-principal-organization",
                            original_value=enhanced.raw_text,
                            enhanced_value=enhanced.organization_code,
                            reason="身份上下文与显式机构指向同一机构，只保留一次",
                        )
                    )
                    continue
                seen_codes.add(enhanced.organization_code)
            updated.append(enhanced)

        return scope, tuple(updated), tuple(decisions)

    def _principal_organization(self, context: EnhancementContext):
        organization_id = context.principal.organization_id
        if organization_id is None:
            return None
        return self._catalog.get_organization(organization_id.strip())

    @staticmethod
    def _reference(raw_text: str, organization) -> OrganizationRef:
        return OrganizationRef(
            raw_text=raw_text,
            organization_code=organization.organization_code,
            organization_name=organization.organization_name,
            resolution=ResolutionType.NORMALIZED,
        )

    @classmethod
    def _decision(
        cls,
        *,
        original_value: str,
        reference: OrganizationRef,
    ) -> EnhancementDecision:
        assert reference.organization_code is not None
        return EnhancementDecision(
            field=IntentField.ORGANIZATION,
            source=EnhancementSource.PRINCIPAL_CONTEXT,
            rule_id=cls.RULE_ID,
            original_value=original_value,
            enhanced_value=reference.organization_code,
            reason="根据认证主体所属机构解析当前机构",
        )


class TimeDefaultRule:
    """在策略允许时，把缺失时间补成“当前范围内最新一期”。"""

    RULE_ID = "default-to-latest-time"

    def __init__(self, policy: EnhancementPolicy) -> None:
        self._policy = policy

    def apply(
        self,
        time: TimeSpec | None,
        context: EnhancementContext,
    ) -> tuple[TimeSpec | None, tuple[EnhancementDecision, ...]]:
        if time is not None or not self._policy.default_to_latest_time:
            return time, ()

        enhanced = TimeSpec(
            raw_text="未指定（默认最新一期）",
            resolution=ResolutionType.NORMALIZED,
            mode=TimeMode.LATEST,
            granularity=TimeGranularity.DAY,
            as_of_date=context.as_of_date,
        )
        decision = EnhancementDecision(
            field=IntentField.TIME,
            source=EnhancementSource.BUSINESS_DEFAULT,
            rule_id=self.RULE_ID,
            original_value=None,
            enhanced_value=TimeMode.LATEST.value,
            reason="用户未指定时间，按业务策略查询最新一期",
        )
        return enhanced, (decision,)


class TimeExpressionRule:
    """在应用默认时间之前，优先解析用户明确说出的时间表达。"""

    RULE_ID = "resolve-time-expression"

    def __init__(self, resolver: TimeExpressionResolver) -> None:
        if not isinstance(resolver, TimeExpressionResolver):
            raise TypeError("resolver must be a TimeExpressionResolver")
        self._resolver = resolver

    def apply(
        self,
        time: TimeSpec | None,
        context: EnhancementContext,
    ) -> tuple[TimeSpec | None, tuple[EnhancementDecision, ...]]:
        if (
            time is None
            or time.resolution is not ResolutionType.UNRESOLVED
        ):
            return time, ()

        enhanced = self._resolver.resolve(
            time.raw_text,
            as_of_date=context.as_of_date,
        )
        if not enhanced.resolution.is_resolved:
            return time, ()

        return enhanced, (
            EnhancementDecision(
                field=IntentField.TIME,
                source=EnhancementSource.DERIVED_RULE,
                rule_id=self.RULE_ID,
                original_value=time.raw_text,
                enhanced_value=(
                    enhanced.mode.value
                    if enhanced.mode is not None
                    else enhanced.resolution.value
                ),
                reason="根据服务端基准日期解析用户时间表达",
            ),
        )


class AnalysisDefaultRule:
    """补全默认查询方式和排名数量。"""

    def __init__(self, policy: EnhancementPolicy) -> None:
        self._policy = policy

    def apply(
        self,
        analysis: AnalysisSpec | None,
    ) -> tuple[AnalysisSpec | None, tuple[EnhancementDecision, ...]]:
        if analysis is None:
            if not self._policy.default_to_point_analysis:
                return None, ()
            enhanced = AnalysisSpec(analysis_type=AnalysisType.POINT_VALUE)
            return enhanced, (
                EnhancementDecision(
                    field=IntentField.ANALYSIS,
                    source=EnhancementSource.BUSINESS_DEFAULT,
                    rule_id="default-to-point-analysis",
                    original_value=None,
                    enhanced_value=AnalysisType.POINT_VALUE.value,
                    reason="用户未指定分析动作，默认查询指标值",
                ),
            )

        if (
            analysis.analysis_type is AnalysisType.RANKING
            and analysis.top_n is None
        ):
            payload = analysis.model_dump(mode="python")
            payload["top_n"] = self._policy.default_ranking_limit
            enhanced = AnalysisSpec.model_validate(payload)
            return enhanced, (
                EnhancementDecision(
                    field=IntentField.ANALYSIS,
                    source=EnhancementSource.BUSINESS_DEFAULT,
                    rule_id="default-ranking-limit",
                    original_value=None,
                    enhanced_value=str(self._policy.default_ranking_limit),
                    reason="用户未指定排名数量，使用受限的默认数量",
                ),
            )

        return analysis, ()
