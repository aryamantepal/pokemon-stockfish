"""A tiny searchless policy for Random Battles (#171): one forward pass a decision.

``vocab`` and ``encoder`` turn a ``BattleState`` into a fixed-size vector, ``actions`` maps the 13 output slots to and
from ``Action``, ``model`` is the network and its checkpoints, ``data`` and ``train`` clone a teacher from the decision
log (``arena/decision_log.py``), and ``agent`` plays the trained network. See docs/tinypolicy.md.
"""
