"""增强后的跨字段业务校验与澄清问题生成。"""

from __future__ import annotations

from backend.nl2sql.models import (
    AggregationFunction,
    AnalysisSpec,
    AnalysisType,
    ClarificationSpec,
    ComparisonType,
    IntentField,
    MetricRef,
    NumericFilter,
    OrganizationRef,
    OrganizationScope,
    ResolutionType,
    TimeMode,
    TimeSpec,
)
from backend.nl2sql.semantic_catalog import SemanticCatalog

from .contracts import IntentIssue, IssueKind


class BusinessIntentValidator:
    """校验 Pydantic 无法单独判断的目录和跨字段业务规则。"""

    def __init__(self, catalog: SemanticCatalog) -> None:
        if not isinstance(catalog, SemanticCatalog):
            raise TypeError("catalog must be a SemanticCatalog")
        self._catalog = catalog

    def validate(
        self,
        *,
        metrics: tuple[MetricRef, ...],
        organization_scope: OrganizationScope,
        organizations: tuple[OrganizationRef, ...],
        time: TimeSpec | None,
        analysis: AnalysisSpec | None,
        filters: tuple[NumericFilter, ...],
    ) -> tuple[IntentIssue, ...]:
        issues: list[IntentIssue] = []
        issues.extend(self._validate_metrics(metrics))
        issues.extend(
            self._validate_organizations(
                organization_scope,
                organizations,
            )
        )
        issues.extend(self._validate_time(time))

        if analysis is None:
            issues.append(
                IntentIssue(
                    field=IntentField.ANALYSIS,
                    kind=IssueKind.MISSING,
                    code="analysis_missing",
                    message="请说明要查询当前值、趋势、对比还是排名。",
                )
            )
        else:
            issues.extend(
                self._validate_analysis(
                    analysis,
                    metrics,
                    organization_scope,
                    organizations,
                    time,
                )
            )

        unknown_filter_codes = tuple(
            item.metric_code
            for item in filters
            if self._catalog.get_metric(item.metric_code) is None
        )
        if unknown_filter_codes:
            issues.append(
                IntentIssue(
                    field=IntentField.FILTER,
                    kind=IssueKind.UNRESOLVED,
                    code="filter_metric_unknown",
                    message=(
                        "筛选条件引用了未知指标："
                        + "、".join(unknown_filter_codes)
                        + "。"
                    ),
                )
            )
        elif filters:
            selected_codes = tuple(
                item.metric_code
                for item in metrics
                if item.metric_code is not None
            )
            if len(selected_codes) != 1 or any(
                item.metric_code != selected_codes[0] for item in filters
            ):
                issues.append(
                    IntentIssue(
                        field=IntentField.FILTER,
                        kind=IssueKind.UNRESOLVED,
                        code="cross_metric_filter_not_supported",
                        message=(
                            "第一版只支持对当前单一查询指标设置数值筛选，"
                            "跨指标筛选将在后续版本支持。"
                        ),
                    )
                )
            else:
                definition = self._catalog.require_metric(selected_codes[0])
                if any(
                    item.unit is not None and item.unit != definition.unit
                    for item in filters
                ):
                    issues.append(
                        IntentIssue(
                            field=IntentField.FILTER,
                            kind=IssueKind.UNRESOLVED,
                            code="filter_unit_mismatch",
                            message=(
                                f"筛选条件单位必须与指标单位“{definition.unit}”一致。"
                            ),
                        )
                    )

        return tuple(issues)

    def _validate_metrics(
        self,
        metrics: tuple[MetricRef, ...],
    ) -> tuple[IntentIssue, ...]:
        if not metrics:
            return (
                IntentIssue(
                    field=IntentField.METRIC,
                    kind=IssueKind.MISSING,
                    code="metric_missing",
                    message="请说明要查询哪个业务指标。",
                ),
            )

        unresolved = tuple(
            item for item in metrics
            if item.resolution is ResolutionType.UNRESOLVED
        )
        if unresolved:
            names = "、".join(f"“{item.raw_text}”" for item in unresolved)
            return (
                IntentIssue(
                    field=IntentField.METRIC,
                    kind=IssueKind.UNRESOLVED,
                    code="metric_unresolved",
                    message=f"暂时无法识别指标{names}，请换用更明确的指标名称。",
                ),
            )

        ambiguous = tuple(
            item for item in metrics
            if item.resolution is ResolutionType.AMBIGUOUS
        )
        if ambiguous:
            first = ambiguous[0]
            candidate_names = tuple(
                definition.metric_name
                for code in first.candidates
                if (definition := self._catalog.get_metric(code)) is not None
            )
            options = "、".join(candidate_names or first.candidates)
            return (
                IntentIssue(
                    field=IntentField.METRIC,
                    kind=IssueKind.AMBIGUOUS,
                    code="metric_ambiguous",
                    message=(
                        f"“{first.raw_text}”可能指{options}，请选择一个指标。"
                    ),
                ),
            )

        unknown_codes = tuple(
            item.metric_code
            for item in metrics
            if item.metric_code is not None
            and self._catalog.get_metric(item.metric_code) is None
        )
        if unknown_codes:
            return (
                IntentIssue(
                    field=IntentField.METRIC,
                    kind=IssueKind.UNRESOLVED,
                    code="metric_code_unknown",
                    message="指标编码不在当前语义目录中，请重新选择指标。",
                ),
            )
        return ()

    def _validate_organizations(
        self,
        scope: OrganizationScope,
        organizations: tuple[OrganizationRef, ...],
    ) -> tuple[IntentIssue, ...]:
        if scope is OrganizationScope.ALL:
            return ()
        if scope is OrganizationScope.CURRENT:
            return (
                IntentIssue(
                    field=IntentField.ORGANIZATION,
                    kind=IssueKind.MISSING,
                    code="principal_organization_not_resolved",
                    message="当前登录身份没有可用的所属机构，请明确选择查询机构。",
                ),
            )
        if not organizations:
            return (
                IntentIssue(
                    field=IntentField.ORGANIZATION,
                    kind=IssueKind.MISSING,
                    code="organization_missing",
                    message="请说明要查询哪家机构，或者明确选择全部机构。",
                ),
            )

        unresolved = tuple(
            item for item in organizations
            if item.resolution is ResolutionType.UNRESOLVED
        )
        if unresolved:
            names = "、".join(f"“{item.raw_text}”" for item in unresolved)
            return (
                IntentIssue(
                    field=IntentField.ORGANIZATION,
                    kind=IssueKind.UNRESOLVED,
                    code="organization_unresolved",
                    message=f"暂时无法识别机构{names}，请换用完整机构名称。",
                ),
            )

        ambiguous = tuple(
            item for item in organizations
            if item.resolution is ResolutionType.AMBIGUOUS
        )
        if ambiguous:
            first = ambiguous[0]
            candidate_names = tuple(
                definition.organization_name
                for code in first.candidates
                if (
                    definition := self._catalog.get_organization(code)
                ) is not None
            )
            options = "、".join(candidate_names or first.candidates)
            return (
                IntentIssue(
                    field=IntentField.ORGANIZATION,
                    kind=IssueKind.AMBIGUOUS,
                    code="organization_ambiguous",
                    message=(
                        f"“{first.raw_text}”可能指{options}，请选择一家机构。"
                    ),
                ),
            )

        unknown_codes = tuple(
            item.organization_code
            for item in organizations
            if item.organization_code is not None
            and self._catalog.get_organization(item.organization_code) is None
        )
        if unknown_codes:
            return (
                IntentIssue(
                    field=IntentField.ORGANIZATION,
                    kind=IssueKind.UNRESOLVED,
                    code="organization_code_unknown",
                    message="机构编码不在当前语义目录中，请重新选择机构。",
                ),
            )
        return ()

    @staticmethod
    def _validate_time(time: TimeSpec | None) -> tuple[IntentIssue, ...]:
        if time is None:
            return (
                IntentIssue(
                    field=IntentField.TIME,
                    kind=IssueKind.MISSING,
                    code="time_missing",
                    message="请说明查询时间；也可以选择最新一期。",
                ),
            )
        if time.resolution is ResolutionType.AMBIGUOUS:
            return (
                IntentIssue(
                    field=IntentField.TIME,
                    kind=IssueKind.AMBIGUOUS,
                    code="time_ambiguous",
                    message=f"时间“{time.raw_text}”不够明确，请提供具体日期或范围。",
                ),
            )
        if time.resolution is ResolutionType.UNRESOLVED:
            return (
                IntentIssue(
                    field=IntentField.TIME,
                    kind=IssueKind.UNRESOLVED,
                    code="time_unresolved",
                    message=f"暂时无法解析时间“{time.raw_text}”，请换一种表达。",
                ),
            )
        return ()

    def _validate_analysis(
        self,
        analysis: AnalysisSpec,
        metrics: tuple[MetricRef, ...],
        organization_scope: OrganizationScope,
        organizations: tuple[OrganizationRef, ...],
        time: TimeSpec | None,
    ) -> tuple[IntentIssue, ...]:
        definitions = tuple(
            definition
            for item in metrics
            if item.metric_code is not None
            if (definition := self._catalog.get_metric(item.metric_code))
            is not None
        )
        issues: list[IntentIssue] = []

        if analysis.analysis_type is AnalysisType.COMPARISON:
            issues.append(
                IntentIssue(
                    field=IntentField.ANALYSIS,
                    kind=IssueKind.UNRESOLVED,
                    code="generic_comparison_not_supported",
                    message=(
                        "请说明是比较时间、机构还是指标；第一版不执行含义不明确的通用对比。"
                    ),
                )
            )

        if (
            analysis.analysis_type is AnalysisType.TREND
            and time is not None
            and time.resolution.is_resolved
            and time.mode is not TimeMode.RANGE
        ):
            issues.append(
                IntentIssue(
                    field=IntentField.TIME,
                    kind=IssueKind.UNRESOLVED,
                    code="trend_requires_time_range",
                    message="趋势查询需要明确的开始日期和结束日期。",
                )
            )

        if analysis.analysis_type is AnalysisType.RANKING:
            if len(definitions) != 1:
                issues.append(
                    IntentIssue(
                        field=IntentField.METRIC,
                        kind=IssueKind.AMBIGUOUS,
                        code="ranking_requires_one_metric",
                        message="排名查询一次需要确定一个指标，请选择要排名的指标。",
                    )
                )
            elif analysis.ranking_direction is not None:
                # 调用目录规则验证 BEST/WORST 在当前指标上有确定方向；实际
                # ASC/DESC 仍由后续 QueryPlanner 保存，不污染用户语义。
                self._catalog.ranking_order(
                    definitions[0].metric_code,
                    analysis.ranking_direction,
                )
            if (
                organization_scope is OrganizationScope.EXPLICIT
                and len(
                    tuple(
                        item
                        for item in organizations
                        if item.organization_code is not None
                    )
                )
                < 2
            ):
                issues.append(
                    IntentIssue(
                        field=IntentField.ORGANIZATION,
                        kind=IssueKind.UNRESOLVED,
                        code="ranking_requires_multiple_organizations",
                        message="排名需要选择全部机构或至少两家机构。",
                    )
                )

        if (
            analysis.analysis_type
            in {AnalysisType.CHANGE_AMOUNT, AnalysisType.GROWTH_RATE}
            and analysis.comparison_type is ComparisonType.CUSTOM_PERIOD
        ):
            issues.append(
                IntentIssue(
                    field=IntentField.ANALYSIS,
                    kind=IssueKind.UNRESOLVED,
                    code="custom_comparison_period_incomplete",
                    message="自定义对比需要同时提供当前期间和基准期间。",
                )
            )

        if analysis.analysis_type is AnalysisType.GROWTH_RATE:
            unsupported = tuple(
                item.metric_name
                for item in definitions
                if not item.supports_growth_rate
            )
            if unsupported:
                issues.append(
                    IntentIssue(
                        field=IntentField.ANALYSIS,
                        kind=IssueKind.UNRESOLVED,
                        code="growth_rate_not_supported",
                        message=(
                            "当前目录不支持计算"
                            + "、".join(unsupported)
                            + "的增长率，请选择查询数值或其他分析方式。"
                        ),
                    )
                )

        if (
            analysis.analysis_type is AnalysisType.AGGREGATION
            and analysis.aggregation is AggregationFunction.SUM
        ):
            ratio_metrics = tuple(
                item.metric_name for item in definitions if item.is_ratio
            )
            if ratio_metrics:
                issues.append(
                    IntentIssue(
                        field=IntentField.ANALYSIS,
                        kind=IssueKind.UNRESOLVED,
                        code="ratio_sum_not_supported",
                        message=(
                            "比率指标"
                            + "、".join(ratio_metrics)
                            + "不能直接求和，请选择平均值或其他分析方式。"
                        ),
                    )
                )

        return tuple(issues)


class ClarificationPlanner:
    """把结构化问题汇总为 QueryIntent 使用的 ClarificationSpec。"""

    _FIELD_ORDER = (
        IntentField.ORGANIZATION,
        IntentField.METRIC,
        IntentField.TIME,
        IntentField.ANALYSIS,
        IntentField.FILTER,
    )
    # 同一字段出现多条问题时只选择一个字段级状态。无法解析比歧义更严重，
    # 歧义又比单纯缺失包含更多用户输入证据。
    _KIND_PRIORITY = {
        IssueKind.MISSING: 1,
        IssueKind.AMBIGUOUS: 2,
        IssueKind.UNRESOLVED: 3,
    }

    def plan(self, issues: tuple[IntentIssue, ...]) -> ClarificationSpec:
        if not issues:
            return ClarificationSpec()

        selected_kind: dict[IntentField, IssueKind] = {}
        for issue in issues:
            current = selected_kind.get(issue.field)
            if current is None or self._KIND_PRIORITY[issue.kind] > self._KIND_PRIORITY[
                current
            ]:
                selected_kind[issue.field] = issue.kind

        def fields_for(kind: IssueKind) -> tuple[IntentField, ...]:
            return tuple(
                field
                for field in self._FIELD_ORDER
                if selected_kind.get(field) is kind
            )

        question_issue = min(
            (
                issue
                for issue in issues
                if selected_kind[issue.field] is issue.kind
            ),
            key=lambda issue: self._FIELD_ORDER.index(issue.field),
        )
        return ClarificationSpec(
            required=True,
            missing_fields=fields_for(IssueKind.MISSING),
            ambiguous_fields=fields_for(IssueKind.AMBIGUOUS),
            unresolved_fields=fields_for(IssueKind.UNRESOLVED),
            question=question_issue.message,
        )
