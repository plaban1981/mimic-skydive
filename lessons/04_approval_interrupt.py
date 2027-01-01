"""Lesson 4 (no key): pause a LangGraph graph for a human, then resume it."""
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


class State(TypedDict, total=False):
    action: str
    result: str


def approve(state: State) -> State:
    answer = interrupt(f"Allow: {state['action']}?")   # the graph stops here
    return {"result": "sent" if answer else "cancelled"}


builder = StateGraph(State)
builder.add_node("approve", approve)
builder.add_edge(START, "approve")
builder.add_edge("approve", END)
graph = builder.compile(checkpointer=InMemorySaver())   # a checkpointer is required to pause

config = {"configurable": {"thread_id": "demo"}}
paused = graph.invoke({"action": "click Send"}, config)
print("graph paused with:", paused["__interrupt__"][0].value)
reply = input("yes / no: ").strip().lower() == "yes"
print(graph.invoke(Command(resume=reply), config))
