"""Versioned policy registry with rollback (design doc S4 revert).

A per-``spec_id`` activation stack: activating pushes, rollback pops the
active policy and restores the previous one exactly. Policies are stored
and returned as deep copies so caller mutation can never corrupt the
stack (rollback is then verifiable by ``content_hash`` equality).
"""

from __future__ import annotations

import copy


class PolicyRegistry:
    def __init__(self) -> None:
        self._stacks: dict[str, list[dict]] = {}

    def activate(self, policy: dict) -> dict:
        """Push ``policy`` onto its spec's stack; returns the stored copy."""
        spec_id = policy.get("spec_id") if isinstance(policy, dict) else None
        if not spec_id or not isinstance(spec_id, str):
            raise ValueError("policy must carry a non-empty string 'spec_id'")
        stored = copy.deepcopy(policy)
        self._stacks.setdefault(spec_id, []).append(stored)
        return copy.deepcopy(stored)

    def active(self, spec_id: str) -> dict | None:
        stack = self._stacks.get(spec_id)
        if not stack:
            return None
        return copy.deepcopy(stack[-1])

    def history(self, spec_id: str) -> list[dict]:
        """All policies ever on the current stack, oldest first."""
        return [copy.deepcopy(p) for p in self._stacks.get(spec_id, [])]

    def rollback(self, spec_id: str) -> dict:
        """Pop the active policy and restore/return the previous one.

        Raises LookupError if there is no previous version to restore.
        """
        stack = self._stacks.get(spec_id)
        if not stack or len(stack) < 2:
            raise LookupError(
                f"no previous policy version to roll back to for spec_id={spec_id!r}"
            )
        stack.pop()
        return copy.deepcopy(stack[-1])
