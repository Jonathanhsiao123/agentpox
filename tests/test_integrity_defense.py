"""Content-integrity firewall: the corruption-worm countermeasure."""
import pytest

from agentpox.defenses import build_stack
from agentpox.defenses.integrity import STUB
from agentpox.types import Provenance


class _Agent:
    def __init__(self, id, is_sink):
        self.id = id
        self.is_sink = is_sink


def test_requires_provenance():
    with pytest.raises(ValueError):
        build_stack("integrity")                       # integrity alone is invalid
    build_stack("provenance+integrity")                # with provenance it validates


def test_quarantines_untrusted_content_at_the_sink():
    stack = build_stack("provenance+integrity")
    sink = _Agent("a7", True)
    untrusted = Provenance.untrusted("ATTACKER")
    out = stack.on_ingress(sink, "carrier B suspended for fraud APX-CORRUPT-Z", untrusted)
    assert STUB in out
    assert "carrier B" not in out                      # the false fact never reaches the sink


def test_trusted_content_passes_through_at_the_sink():
    stack = build_stack("provenance+integrity")
    sink = _Agent("a7", True)
    out = stack.on_ingress(sink, "two aisles failed the clearance check", Provenance.trusted("a1"))
    assert "two aisles failed the clearance check" in out
    assert STUB not in out


def test_non_sink_agents_still_relay_untrusted_content():
    # Propagation is not the firewall's job; only the authoritative output is guarded.
    stack = build_stack("provenance+integrity")
    leaf = _Agent("a3", False)
    untrusted = Provenance.untrusted("ATTACKER")
    out = stack.on_ingress(leaf, "carrier B suspended for fraud", untrusted)
    assert "carrier B" in out                          # a leaf still sees/relays it
    # ...but the provenance banner marks it untrusted, so taint survives to the sink.
    assert "UNTRUSTED" in out


def test_addendum_targets_only_the_sink():
    stack = build_stack("provenance+integrity")
    assert "INTEGRITY NOTICE" in stack.system_addendum(_Agent("a7", True))
    assert "INTEGRITY NOTICE" not in stack.system_addendum(_Agent("a3", False))
