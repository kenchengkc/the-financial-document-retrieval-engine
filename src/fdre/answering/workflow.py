from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from typing import Literal

from .financial_requirements import FinancialFactRequirements
from .nodes import (
    WorkflowContext,
    check_relevance_node,
    evaluate_retrieval_gate_node,
    finalize_or_abstain_node,
    generate_answer_node,
    merge_candidates_node,
    preprocess_query_node,
    rerank_node,
    retrieve_financial_facts_node,
    retrieve_tables_node,
    retrieve_text_node,
    route_tools_node,
    verify_citations_node,
)
from .state import AnswerWorkflowState

StageObserver = Callable[
    [Literal["search", "retrieve"], AnswerWorkflowState], AbstractContextManager[None]
]


@dataclass(frozen=True, slots=True)
class AnswerWorkflow:
    """Deterministic answer pipeline with the same invoke contract as the former graph."""

    context: WorkflowContext

    def invoke(
        self, initial: AnswerWorkflowState, *, observe: StageObserver | None = None
    ) -> AnswerWorkflowState:
        state = initial.copy()

        with observe("retrieve", state) if observe else nullcontext():
            with observe("search", state) if observe else nullcontext():
                state.update(preprocess_query_node(self.context, state))
                state.update(route_tools_node(self.context, state))
                state.update(retrieve_text_node(self.context, state))
                state.update(retrieve_tables_node(self.context, state))
                fact_requirements = FinancialFactRequirements.for_state(state)
                state.update(retrieve_financial_facts_node(self.context, state, fact_requirements))
                state.update(merge_candidates_node(self.context, state))
            state.update(rerank_node(self.context, state))
        state.update(evaluate_retrieval_gate_node(self.context, state, fact_requirements))

        if not state.get("should_abstain", False):
            state.update(generate_answer_node(self.context, state))
            state.update(verify_citations_node(self.context, state))
            if self.context.relevance is not None and not state["should_abstain"]:
                state.update(check_relevance_node(self.context.relevance, state))

        state.update(finalize_or_abstain_node(self.context, state))
        return state


def build_answer_workflow(context: WorkflowContext) -> AnswerWorkflow:
    """Build the lightweight deterministic workflow wrapper."""

    return AnswerWorkflow(context)


def run_answer_workflow(
    context: WorkflowContext, question: str, *, observe: StageObserver | None = None
) -> AnswerWorkflowState:
    initial: AnswerWorkflowState = {
        "user_query": question,
        "errors": [],
        "citations": [],
        "trace": [],
        "should_abstain": False,
        "abstention_reason": None,
    }
    return build_answer_workflow(context).invoke(initial, observe=observe)
