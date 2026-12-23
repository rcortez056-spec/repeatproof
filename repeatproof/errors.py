"""Every error repeatproof raises on purpose inherits from RepeatproofError."""

from __future__ import annotations


class RepeatproofError(Exception):
    """Base class. The command line prints these as one plain line and exits with 2."""


class TaskFileError(RepeatproofError):
    """The task file is missing, unreadable or does not follow the format."""


class ProofFileError(RepeatproofError):
    """The proof file is missing, unreadable, edited, or does not follow the format."""


class StaleProof(ProofFileError):
    """The proof was recorded for different prompts than the task file has now."""


class AgentLoadError(RepeatproofError):
    """The agent function or command could not be loaded or started."""


class AgentError(RepeatproofError):
    """The agent ran but failed: it exited badly or returned something unusable."""


class CheckCrashed(RepeatproofError):
    """A check written in Python raised an error that was not an AssertionError."""
