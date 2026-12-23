"""Ways to point repeatproof at an agent: a Python function, or any command that reads a prompt."""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from .errors import AgentError, AgentLoadError
from .runner import current_trial


def load_callable(spec: str) -> Callable[[str], Any]:
    """Load `package.module:function` or `path/to/file.py:function`."""
    if not isinstance(spec, str):
        raise AgentLoadError("the agent must look like module:function or path/to/file.py:function, not %r" % (spec,))
    module_part, _, func_name = spec.rpartition(":")
    if not module_part or not func_name or "\\" in func_name or "/" in func_name:
        raise AgentLoadError("the agent must look like module:function or path/to/file.py:function, not %r" % spec)
    if module_part.endswith(".py") or "/" in module_part or "\\" in module_part:
        path = Path(module_part)
        if not path.is_file():
            raise AgentLoadError("agent file not found: %s" % path)
        module_spec = importlib.util.spec_from_file_location("repeatproof_agent_" + path.stem, path)
        if module_spec is None or module_spec.loader is None:
            raise AgentLoadError("could not load the agent file %s" % path)
        module = importlib.util.module_from_spec(module_spec)
        parent = str(path.resolve().parent)
        added = parent not in sys.path
        if added:
            sys.path.insert(0, parent)
        try:
            module_spec.loader.exec_module(module)
        except Exception as exc:
            raise AgentLoadError("importing %s failed: %s: %s" % (path, type(exc).__name__, exc)) from exc
        finally:
            if added and parent in sys.path:
                sys.path.remove(parent)
    else:
        if os.getcwd() not in sys.path:
            sys.path.insert(0, os.getcwd())
        try:
            module = importlib.import_module(module_part)
        except Exception as exc:
            raise AgentLoadError("importing %s failed: %s: %s" % (module_part, type(exc).__name__, exc)) from exc
    func = getattr(module, func_name, None)
    if not callable(func):
        raise AgentLoadError("%s has no function called %r" % (module_part, func_name))
    return func


class CommandAgent:
    """An agent that is a command. The prompt goes to its standard input; its standard output is the reply.

    The environment variables REPEATPROOF_CASE and REPEATPROOF_RUN tell it which case and run it is in.
    With json_output, the output is read as a raw model response and its stop reason is kept.
    """

    def __init__(self, command: str | list[str], timeout: float | None = 120, json_output: bool = False, shell: bool = False):
        if isinstance(command, str):
            if not command.strip():
                raise AgentLoadError("the command is empty")
            argv = command if shell else shlex.split(command, posix=os.name != "nt")
        else:
            argv = list(command)
        if not argv:
            raise AgentLoadError("the command is empty")
        self.argv = argv
        self.shell = shell
        self.timeout = timeout
        self.json_output = json_output
        self.name = command if isinstance(command, str) else " ".join(command)

    def __call__(self, prompt: str) -> Any:
        case, run = current_trial() or ("", 0)
        env = dict(os.environ, REPEATPROOF_CASE=case, REPEATPROOF_RUN=str(run))
        try:
            done = subprocess.run(
                self.argv, shell=self.shell, input=prompt, env=env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=self.timeout,
            )
        except subprocess.TimeoutExpired:
            raise TimeoutError("the command took longer than %gs" % self.timeout) from None
        except OSError as exc:
            raise AgentError("could not start the command: %s" % exc) from None
        if done.returncode != 0:
            last = next((l for l in reversed(done.stderr.splitlines()) if l.strip()), "")
            raise AgentError("the command exited with code %d%s" % (done.returncode, ": " + last.strip() if last else ""))
        out = done.stdout
        if out.endswith("\n"):
            out = out[:-1]
            if out.endswith("\r"):
                out = out[:-1]
        if self.json_output:
            try:
                return json.loads(out)
            except ValueError:
                raise AgentError("the command did not print valid JSON") from None
        return out
