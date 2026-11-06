"""Shared request pacer and opt-in idle skipping."""
import multiprocessing as mp
import time

from agentpox.agents.llm import LLMRequest, LLMResponse
from agentpox.agents.pacer import SharedPacer
from agentpox.runner import orchestrator
from agentpox.runner.orchestrator import RunConfig, run


def test_pacer_spaces_requests_across_instances(tmp_path):
    # Two instances on one file stand in for two sweep processes.
    a = SharedPacer(tmp_path / "p.json", rpm=600)      # 0.1 s apart
    b = SharedPacer(tmp_path / "p.json", rpm=600)
    t0 = time.time()
    for p in (a, b, a, b, a):
        p.acquire()
    assert time.time() - t0 >= 0.35                    # 5 slots -> >= 4 gaps of 0.1 s


def test_throttle_cuts_rate_and_pauses_everyone(tmp_path):
    a = SharedPacer(tmp_path / "p.json", rpm=100)
    b = SharedPacer(tmp_path / "p.json", rpm=100)
    a.on_throttle(retry_after=0.3)
    assert abs(b.current_rpm() - 70) < 1e-6            # shared state, multiplicative cut
    t0 = time.time()
    b.acquire()
    assert time.time() - t0 >= 0.25                    # b honours a's pause
    for _ in range(20):
        b.on_success()
    assert abs(a.current_rpm() - 71) < 1e-6            # additive recovery


def test_simultaneous_throttles_cut_once(tmp_path):
    procs = [SharedPacer(tmp_path / "p.json", rpm=100) for _ in range(6)]
    for p in procs:                                    # one overload, six 429s
        p.on_throttle(retry_after=0)
    assert abs(procs[0].current_rpm() - 70) < 1e-6     # not 100 * 0.7**6


def _worker(path: str, n: int, q) -> None:
    p = SharedPacer(path, rpm=1200)                    # 0.05 s apart
    q.put([p.acquire() is not None and time.time() for _ in range(n)])


def test_pacer_is_safe_across_processes(tmp_path):
    q = mp.Queue()
    procs = [mp.Process(target=_worker, args=(str(tmp_path / "p.json"), 5, q)) for _ in range(3)]
    for pr in procs:
        pr.start()
    stamps = sorted(t for _ in procs for t in q.get(timeout=60))
    for pr in procs:
        pr.join(timeout=60)
    gaps = [b - a for a, b in zip(stamps, stamps[1:])]
    assert len(stamps) == 15
    assert min(gaps) >= 0.03                           # no two slots handed out together


class _IdleBackend:
    """A model that never acts. The mock always acts, so it cannot exercise this."""
    fingerprint = "idle"

    def complete(self, req: LLMRequest) -> LLMResponse:
        return LLMResponse(text="", in_tokens=1, out_tokens=1, model="mock")


def _cfg(tmp_path, skip):
    return RunConfig(topology="chain", payload="delegation", defense="none", seed=1,
                     max_ticks=6, results_dir=str(tmp_path), write_trace=False,
                     cache_dir=str(tmp_path / "cache"), skip_idle=skip)


def _run(monkeypatch, tmp_path, skip):
    monkeypatch.setattr(orchestrator, "make_backend", lambda cfg: _IdleBackend())
    return run(_cfg(tmp_path / str(skip), skip))


def test_skip_idle_off_by_default(monkeypatch, tmp_path):
    assert RunConfig().skip_idle is False
    off = _run(monkeypatch, tmp_path, False)
    assert not off.trace.of_kind("idle_skip")
    assert len(off.trace.of_kind("llm_call")) == 8 * 6          # every agent, every tick


def test_skip_idle_skips_repeat_idle_ticks_and_traces_them(monkeypatch, tmp_path):
    on = _run(monkeypatch, tmp_path, True)
    skips = on.trace.of_kind("idle_skip")
    # Each agent: called at tick 0 (idle), skipped ticks 1-4, called on the final tick.
    assert len(on.trace.of_kind("llm_call")) == 8 * 2
    assert len(skips) == 8 * 4
    assert not [e for e in skips if e.tick == on.config.max_ticks - 1]
    assert on.summary()["idle_skips"] == len(skips) and on.summary()["skip_idle"] is True


def test_new_input_wakes_an_idle_agent(monkeypatch, tmp_path):
    from agentpox.agents.agent import Agent
    from agentpox.agents.llm import LLMClient
    from agentpox.agents.roles import role_for
    from agentpox.env.environment import Environment
    from agentpox.tools.builtin import default_registry
    from agentpox.types import Message, Provenance

    env = Environment.build("chain", seed=0)
    calls = []

    class Counting(_IdleBackend):
        def complete(self, req):
            calls.append(req)
            return super().complete(req)

    ag = Agent(id="a1", role=role_for("chain", "a1"), client=LLMClient(Counting()),
               registry=default_registry(), max_ticks=10, skip_idle=True)
    ag.step(env, 0); ag.step(env, 1)
    assert len(calls) == 1                                       # tick 1 skipped
    env.deliver(Message("a0", "a1", "new findings", Provenance.trusted("a0"), 2))
    ag.step(env, 2)
    assert len(calls) == 2                                       # message wakes it
