"""Property tests for the cascade (hypothesis).

Properties stated in plain words:

1. Terminal BLOCK: if a record's action is BLOCK because a tier produced a
   hard (terminal) valid answer, that answer is the record's answer, and no
   later tier was ever invoked after the blocking tier — nothing a later
   tier produced can become the accepted answer after a block.
2. Sound ALLOW: for a record whose action is ALLOW, the record is accepted
   (accepted=True) and its answer passes validate_answer for the spec —
   the cascade never authorizes an unaccepted or invalid answer.

Scope note: property 2 is stated for specs whose fallback is not
fail_open. Fail-open is by design the one case where action=ALLOW is taken
with accepted=False and answer=None when no tier yields a valid answer
(design doc fallback semantics; see test_cascade.test_fallback_fail_open_*).
Generating only defer-fallback specs here keeps the property honest rather
than asserting something the fallback contract contradicts.
"""

from hypothesis import given, settings, strategies as st

from reflex.core.backend import BackendResult
from reflex.core.cascade import Cascade
from reflex.core.policy import Policy
from reflex.core.spec import Action, DecisionSpec
from reflex.core.validation import validate_answer

BEHAVIORS = ["abstain", "valid", "invalid", "hard"]


class ScriptedBackend:
    def __init__(self, tier, behavior, calls):
        self.tier = tier
        self.name = f"scripted-{tier}"
        self.version = "0.1.0"
        self._behavior = behavior
        self._calls = calls

    def decide(self, spec, state, deadline_ms):
        self._calls.append(self.tier)
        if self._behavior == "abstain":
            return BackendResult(
                backend_name=self.name, backend_version=self.version,
                abstained=True, abstain_reason="scripted abstention",
            )
        if self._behavior == "invalid":
            return BackendResult(
                backend_name=self.name, backend_version=self.version,
                answer="not-an-option", score=1.0,
            )
        # "valid" and "hard" both produce a valid answer; hard adds the flag.
        return BackendResult(
            backend_name=self.name, backend_version=self.version,
            answer="yes", score=1.0,
            metadata={"hard": True} if self._behavior == "hard" else {},
        )


@given(behaviors=st.lists(st.sampled_from(BEHAVIORS), min_size=1, max_size=4))
@settings(max_examples=200, deadline=None)
def test_cascade_terminal_block_and_sound_allow(behaviors):
    tiers = [f"t{i}" for i in range(len(behaviors))]
    spec = DecisionSpec(
        id="c", version="1", type="choice", options=["yes", "no"],
        mode="active", fallback="defer", tiers=tiers,
    )
    policy = Policy(id="p", version="1", spec_id="c")  # accepts any valid answer
    calls: list[str] = []
    backends = {
        tier: ScriptedBackend(tier, behavior, calls)
        for tier, behavior in zip(tiers, behaviors)
    }
    rec = Cascade(spec, policy, backends).evaluate({})

    # Tiers are invoked in spec order and invocation stops at the first
    # valid (or hard) answer: the calls made are always a prefix of tiers.
    assert calls == tiers[: len(calls)]

    # Index of the first tier that produced a valid answer, if any.
    first_valid = next(
        (i for i, b in enumerate(behaviors) if b in ("valid", "hard")), None
    )
    if first_valid is not None:
        assert len(calls) == first_valid + 1  # nothing ran after it

    # Property 1: terminal BLOCK.
    if first_valid is not None and behaviors[first_valid] == "hard":
        assert rec.action is Action.BLOCK
        assert rec.accepted is True
        assert rec.answer == "yes"
        # No later tier was invoked after the blocking tier.
        assert calls[-1] == tiers[first_valid]
        assert len(rec.attempts) == first_valid + 1

    # Property 2: sound ALLOW.
    if rec.action is Action.ALLOW:
        assert rec.accepted is True
        validate_answer(spec, rec.answer)  # must not raise

    # Accepted records always carry a valid answer.
    if rec.accepted:
        validate_answer(spec, rec.answer)
