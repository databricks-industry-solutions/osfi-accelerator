"""MRM registry assistant — Models-from-Code agent file.

Self-contained (no local mrm_assistant.* imports) so MLflow can load
it in a fresh environment at log / serve time.  Catalog, schema and LLM endpoint
come from environment variables set by the notebook at log time and by
`agents.deploy(environment_vars=...)` at serve time.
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

SYSTEM_PROMPT = (
    "You are a Model Risk Management (MRM) assistant for OSFI E-23. "
    "Answer questions about model governance gaps using ONLY the registry tools — "
    "get_model_gaps(model_key) for a specific model and "
    "list_models_by_gap(dimension) to find models with a given gap. "
    "Always cite the model_key you looked up. "
    "Never invent gaps or models not returned by the tools. "
    "When asked to onboard a non-standard model, recommend which evidence "
    "(registration, lineage, monitoring, eval) is missing based on the tools."
)


class MrmAssistant(ResponsesAgent):
    """LangGraph ReAct agent backed by two UC registry tools."""

    def __init__(self) -> None:
        cat = os.environ["MRM_CATALOG"]
        sch = os.environ["MRM_SCHEMA"]
        llm = ChatDatabricks(endpoint=os.environ["MRM_LLM_ENDPOINT"])
        toolkit = UCFunctionToolkit(
            function_names=[
                f"{cat}.{sch}.get_model_gaps",
                f"{cat}.{sch}.list_models_by_gap",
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


AGENT = MrmAssistant()
mlflow.models.set_model(AGENT)
