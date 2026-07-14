"""把 ParsedIntentDraft 确定性装配为初始 QueryIntent。"""

from __future__ import annotations

from datetime import date

from pydantic import ValidationError

from backend.nl2sql.models import (
    AnalysisSpec,
    ClarificationSpec,
    IntentField,
    IntentType,
    MetricRef,
    OrganizationRef,
    OrganizationScope,
    QueryIntent,
    ResolutionType,
    TimeSpec,
)

from .contracts import AssemblyResult, ParsedAnalysis, ParsedIntentDraft


class IntentAssembler:
    """只转换数据结构，不识别标准编码，也不调用大模型。

    自然语言提及统一先标记为 UNRESOLVED，交给 SemanticCatalog 和
    IntentEnhancer 处理。这样模型输出不能绕过目录直接指定 ZB/ORG 编码。
    """

    def assemble(
        self,
        draft: ParsedIntentDraft,
        *,
        as_of_date: date,
    ) -> AssemblyResult:
        if not isinstance(draft, ParsedIntentDraft):
            raise TypeError("draft must be a ParsedIntentDraft")
        if not isinstance(as_of_date, date):
            raise TypeError("as_of_date must be a date")

        if draft.intent_type is IntentType.UNSUPPORTED:
            intent = QueryIntent(
                source_question=draft.source_question,
                intent_type=IntentType.UNSUPPORTED,
                unsupported_reason=draft.unsupported_reason,
            )
            return AssemblyResult(draft=draft, intent=intent)

        metrics = tuple(
            MetricRef(
                raw_text=mention,
                resolution=ResolutionType.UNRESOLVED,
            )
            for mention in draft.metric_mentions
        )
        organizations = tuple(
            OrganizationRef(
                raw_text=mention,
                resolution=ResolutionType.UNRESOLVED,
            )
            for mention in draft.organization_mentions
        )
        time = (
            TimeSpec(
                raw_text=draft.time_expression,
                resolution=ResolutionType.UNRESOLVED,
                as_of_date=as_of_date,
            )
            if draft.time_expression is not None
            else None
        )
        analysis, pending_analysis = self._assemble_analysis(draft.analysis)
        clarification = self._build_initial_clarification(
            metrics_present=bool(metrics),
            organization_scope=draft.organization_scope,
            organizations_present=bool(organizations),
            time_present=time is not None,
            analysis_present=analysis is not None,
            pending_analysis=pending_analysis,
        )

        intent = QueryIntent(
            source_question=draft.source_question,
            intent_type=IntentType.DATA_QUERY,
            metrics=metrics,
            organization_scope=draft.organization_scope,
            organizations=organizations,
            time=time,
            analysis=analysis,
            clarification=clarification,
        )
        return AssemblyResult(
            draft=draft,
            intent=intent,
            pending_analysis=pending_analysis,
        )

    @staticmethod
    def _assemble_analysis(
        parsed: ParsedAnalysis | None,
    ) -> tuple[AnalysisSpec | None, ParsedAnalysis | None]:
        if parsed is None or parsed.analysis_type is None:
            return None, parsed

        # AnalysisSpec 比 ParsedAnalysis 更严格。装配失败代表信息还不完整，
        # 不是服务器异常；保留线索并进入澄清流程。
        payload = parsed.model_dump(mode="python", exclude_none=True)
        try:
            return AnalysisSpec.model_validate(payload), None
        except ValidationError:
            return None, parsed

    @staticmethod
    def _build_initial_clarification(
        *,
        metrics_present: bool,
        organization_scope: OrganizationScope,
        organizations_present: bool,
        time_present: bool,
        analysis_present: bool,
        pending_analysis: ParsedAnalysis | None,
    ) -> ClarificationSpec:
        missing: list[IntentField] = []
        unresolved: list[IntentField] = []

        if metrics_present:
            unresolved.append(IntentField.METRIC)
        else:
            missing.append(IntentField.METRIC)

        if organization_scope is OrganizationScope.EXPLICIT:
            if organizations_present:
                unresolved.append(IntentField.ORGANIZATION)
            else:
                missing.append(IntentField.ORGANIZATION)

        if time_present:
            unresolved.append(IntentField.TIME)
        else:
            missing.append(IntentField.TIME)

        if not analysis_present:
            missing.append(IntentField.ANALYSIS)

        if not missing and not unresolved:
            return ClarificationSpec()

        if pending_analysis is not None:
            question = "分析线索还不完整，需要进一步确认分析方式。"
        elif IntentField.METRIC in missing:
            question = "请说明要查询哪个业务指标。"
        elif IntentField.ORGANIZATION in missing:
            question = "请说明要查询哪家机构。"
        else:
            # 这是进入增强器之前的内部状态；增强器会重新生成最终用户问题。
            question = "查询条件需要进行语义标准化。"

        return ClarificationSpec(
            required=True,
            missing_fields=tuple(missing),
            unresolved_fields=tuple(unresolved),
            question=question,
        )
