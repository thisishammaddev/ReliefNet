
"""Full LangGraph interrupt() + SqliteSaver resume cycle. Run: python scripts/hitl_demo.py"""
import sqlite3, sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__),".."))
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from app.agents_graph import build_hitl_graph
conn=sqlite3.connect("/tmp/hitl.db", check_same_thread=False)
graph=build_hitl_graph(SqliteSaver(conn))
cfg={"configurable":{"thread_id":"demo-1"}}
print(graph.invoke({}, cfg))  # pauses at interrupt
print("Paused. Resuming with approve...")
print(graph.invoke(Command(resume="approve"), cfg))
