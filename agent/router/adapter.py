"""Public Router boundary for API/CLI consumers (SRS FR1.3)."""
from __future__ import annotations

from agent.router.rule_router import RuleRouter
from schemas.models import RouteDecision


class RuleRouterAdapter:
    """Expose the canonical decision without duplicating internal route mapping."""

    def __init__(self, router: RuleRouter | None = None, *, understand_family: bool = False):
        self.router = router if router is not None else RuleRouter()
        self.understand_family = understand_family

    def route(self, *, query: str, query_id: str, as_of_date: str) -> RouteDecision:
        decision = self.router.route(
            query, query_id=query_id, as_of_date=as_of_date, source="ask_service",
        )
        if self.understand_family:
            from dataclasses import replace
            from agent.query_understanding import VERSION, understand_family_query
            from agent.router.rule_router import Route, RouteReason

            if decision.route == Route.LEGAL_SCOPE_UNCERTAIN and understand_family_query(query).intent:
                decision = replace(decision, route=Route.LEGAL_HNGD, route_reason=RouteReason.HNGD_DOMAIN_MATCH)
                canonical = decision.to_canonical()
                return canonical.model_copy(update={"policy_version": canonical.policy_version + "+" + VERSION})
        return decision.to_canonical()
