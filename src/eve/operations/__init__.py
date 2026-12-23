from eve.operations.apply import apply_edit, apply_edits, apply_node_replace
from eve.operations.transaction import begin_candidate, commit_candidate

__all__ = [
    "apply_edit",
    "apply_edits",
    "apply_node_replace",
    "begin_candidate",
    "commit_candidate",
]
