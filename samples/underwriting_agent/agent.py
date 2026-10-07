"""Underwriting policy advisor — Models-from-Code agent file.

Self-contained (no local underwriting_agent.* imports) so MLflow can load
it in a fresh environment at log / serve time.  Catalog and schema are read
from env vars set by the notebook at log time.
"""

import os

import mlflow
from databricks_langchain import ChatDatabricks, UCFunctionToolkit
from langgraph.prebuilt import ToolNode, create_react_agent
from mlflow.entities import SpanType
from mlflow.pyfunc import ResponsesAgent
from mlflow.types.responses import (
    ResponsesAgentRequest,
    ResponsesAgentResponse,
    ResponsesAgentStreamEvent,
)

mlflow.langchain.autolog()

LLM_ENDPOINT = os.environ["UW_LLM_ENDPOINT"]

SYSTEM_PROMPT = (
    "You are an underwriting policy advisor for a mortgage lender. "
    "When answering questions, always cite the specific policy section you relied on "
    "(e.g., 'Per Policy 3.1 — Minimum credit score, ...'). "
    "Provide advisory guidance only — you MUST NOT issue binding approvals, "
    "guarantees, or decisions. "
    "Use the available tools to look up policy text and evaluate applicant "
    "eligibility against stated criteria. "
    "When calling lookup_underwriting_policy, pass a non-empty topic — one of: "
    "min_fico, max_dti, max_ltv, doc_requirements. "
    "Only call evaluate_applicant when you have all of product, fico, dti, and ltv; "
    "if any are missing, do not guess — ask the user for them and give advisory "
    "guidance from the policy instead."
)


class UnderwritingAgent(ResponsesAgent):
    """LangGraph ReAct agent backed by two UC function tools."""

    def __init__(self) -> None:
        cat = os.environ["UW_CATALOG"]
        sch = os.environ["UW_SCHEMA"]
        llm = ChatDatabricks(endpoint=LLM_ENDPOINT)
        toolkit = UCFunctionToolkit(
            function_names=[
                f"{cat}.{sch}.lookup_underwriting_policy",
                f"{cat}.{sch}.evaluate_applicant",
            ]
        )
        # handle_tool_errors: a bad/underspecified tool call (e.g. a null UC
        # function arg) returns the error to the model as an observation to
        # recover from, instead of crashing the agent run.
        tool_node = ToolNode(toolkit.tools, handle_tool_errors=True)
        self._graph = create_react_agent(llm, tools=tool_node, prompt=SYSTEM_PROMPT)

    @mlflow.trace(span_type=SpanType.AGENT)
    def _invoke(self, messages: list) -> dict:
        """Invoke the LangGraph ReAct graph; traced as an AGENT span."""
        return self._graph.invoke({"messages": messages})

    def predict(self, request: ResponsesAgentRequest) -> ResponsesAgentResponse:
        messages = [{"role": item.role, "content": item.content} for item in request.input]
        result = self._invoke(messages)
        answer = result["messages"][-1].content
        return ResponsesAgentResponse(
            output=[self.create_text_output_item(text=answer, id="msg_1")]
        )

    def predict_stream(self, request: ResponsesAgentRequest):  # type: ignore[override]
        result = self.predict(request)
        for item in result.output:
            yield ResponsesAgentStreamEvent(type="response.output_item.done", item=item)


AGENT = UnderwritingAgent()
mlflow.models.set_model(AGENT)
