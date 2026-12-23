"""A stand-in agent for trying repeatproof without a model.

It is simulated: replies are scripted by case and run number. To test a real agent,
write a function from a prompt string to a reply string and point --agent at it.
"""

from repeatproof.demo import simulated_agent as support_agent  # noqa: F401
