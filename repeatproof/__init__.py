"""repeatproof: run an AI agent's tasks many times, then prove how often and how steadily it gets them right."""

from .analysis import Settings, SuiteResult, analyze, passed
from .checks import evaluate
from .comparison import compare
from .errors import (AgentError, AgentLoadError, CheckCrashed, ProofFileError, RepeatproofError,
                     StaleProof, TaskFileError)
from .proof import Proof, check_against, load, save
from .reply import Reply
from .runner import current_trial, run_suite
from .stats import wilson
from .taskfile import Case, Suite, load_suite, make_suite, parse_suite

__version__ = "0.1.0"

__all__ = [
    "AgentError", "AgentLoadError", "Case", "CheckCrashed", "Proof", "ProofFileError", "Reply",
    "RepeatproofError", "Settings", "StaleProof", "Suite", "SuiteResult", "TaskFileError", "analyze",
    "check_against", "compare", "current_trial", "evaluate", "load", "load_suite", "make_suite",
    "parse_suite", "passed", "run_suite", "save", "wilson", "__version__",
]
