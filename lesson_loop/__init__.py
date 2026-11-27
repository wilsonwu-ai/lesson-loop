"""lesson-loop: a lesson memory for agents that retires its own stale advice."""

__version__ = "0.1.0"

from .consolidate import ConsolidateConfig, consolidate_store, plan_retirements
from .distill import Attempt, distill_attempt
from .loop import AgentResult, Loop, LoopConfig
from .retrieve import RetrieveConfig, retrieve_lessons
from .sim import SimConfig, run_all, run_arm
from .store import Lesson, Store

__all__ = [
    "__version__",
    "Lesson", "Store",
    "Attempt", "distill_attempt",
    "RetrieveConfig", "retrieve_lessons",
    "ConsolidateConfig", "consolidate_store", "plan_retirements",
    "AgentResult", "Loop", "LoopConfig",
    "SimConfig", "run_all", "run_arm",
]
