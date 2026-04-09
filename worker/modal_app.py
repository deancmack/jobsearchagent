"""Production worker scaffold for jobsearchagent.

Expected role:
- receive batch IDs from a thin API layer
- run or resume LangGraph-backed batch execution
- persist progress/events/checkpoints in Supabase
"""


def run_batch(batch_id: str) -> None:
    raise NotImplementedError("TODO: trigger LangGraph batch execution for the given batch_id")


def resume_batch(batch_id: str) -> None:
    raise NotImplementedError("TODO: resume LangGraph execution after pasted fallback input arrives")
