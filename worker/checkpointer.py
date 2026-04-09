"""Supabase-backed LangGraph checkpointer scaffold.

This module should eventually persist checkpoint state keyed by batch/thread identifiers
so the workflow can pause on failed-link fallback and resume later.
"""


class SupabaseCheckpointSaver:
    def save(self, *args, **kwargs):
        raise NotImplementedError("TODO: persist LangGraph checkpoint state in Supabase")

    def load(self, *args, **kwargs):
        raise NotImplementedError("TODO: restore LangGraph checkpoint state from Supabase")
