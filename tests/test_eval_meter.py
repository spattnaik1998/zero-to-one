"""No SDK clients or credentials. All transports below are local functions."""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Event
from types import SimpleNamespace as NS

import pytest

from rag.eval.meter import BudgetStop, CHAT, EMBED, Meter, UNIT, charge, reconcile, request_bound

PARAMS = dict(model=CHAT, messages=[{"role": "user", "content": "private question"}], max_tokens=100)
REPLY = NS(usage=NS(input_tokens=12, output_tokens=7, cache_read_input_tokens=100, cache_creation_input_tokens=9))
COST = 12*4000 + 7*20000 + 100*200 + 9*5000


def test_cache_embedding_and_structured_blocks(tmp_path):
    from anthropic.types.beta import BetaToolUseBlock, BetaThinkingBlock
    blocks = [BetaToolUseBlock(type="tool_use", id="lookup", name="find_data", input={"query": "private"}),
              BetaThinkingBlock(type="thinking", thinking="private", signature="dummy")]
    params = dict(PARAMS, messages=[{"role": "assistant", "content": blocks}])
    assert request_bound(params) > request_bound(PARAMS)
    assert charge(REPLY, False) == COST
    meter = Meter(1, tmp_path / "ledger")
    meter.send(lambda **kw: REPLY, params)
    meter.send(lambda **kw: NS(usage=NS(total_tokens=3)), dict(model=EMBED, input=["private"]), True)
    assert meter.spent == COST + 60 and meter.held == 0
    assert "private" not in meter.path.read_text()


@pytest.mark.parametrize("limit", [0, -1, float("inf"), float("nan")])
def test_invalid_limit(limit, tmp_path):
    with pytest.raises(ValueError):
        Meter(limit, tmp_path / "ledger")


def test_too_expensive_never_sent(tmp_path):
    meter = Meter((request_bound(PARAMS)-1)/UNIT, tmp_path / "ledger")
    with pytest.raises(BudgetStop):
        meter.send(lambda **kw: pytest.fail("sent"), PARAMS)
    assert meter.sequence == meter.spent == 0
    with pytest.raises(BudgetStop):
        request_bound(dict(PARAMS, model="unpriced"))


def test_parallel_cannot_spend_same_allowance(tmp_path):
    meter = Meter(request_bound(PARAMS)/UNIT, tmp_path / "ledger")
    started, waiting, finish = Event(), Event(), Event()

    def first(**kw):
        started.set()
        assert finish.wait(5)
        return REPLY

    def second():
        waiting.set()
        return meter.send(lambda **kw: pytest.fail("second request dispatched"), PARAMS)

    with ThreadPoolExecutor(2) as pool:
        one = pool.submit(meter.send, first, PARAMS)
        assert started.wait(5)
        two = pool.submit(second)
        assert waiting.wait(5)
        assert not two.done() and meter.held == meter.limit
        finish.set()
        assert one.result() is REPLY
        with pytest.raises(BudgetStop):
            two.result()
    assert meter.sequence == 1 and meter.spent == COST and not meter.held


@pytest.mark.parametrize("exc", [TimeoutError, KeyboardInterrupt])
def test_interrupted_followup(tmp_path, exc):
    meter = Meter(1, tmp_path / "ledger")
    meter.send(lambda **kw: REPLY, PARAMS)

    def interrupted(**kw):
        raise exc()

    with pytest.raises(exc):
        meter.send(interrupted, PARAMS)
    assert meter.spent == COST and meter.held == request_bound(PARAMS)
    with pytest.raises(BudgetStop):
        meter.send(lambda **kw: pytest.fail("retried"), PARAMS)
    with pytest.raises(FileExistsError):
        Meter(1, meter.path)
    assert reconcile(meter.path)["pending"] == [2]
    assert reconcile(meter.path)["spent_usd"] == COST / UNIT
    assert [json.loads(line)["event"] for line in meter.path.read_text().splitlines()] == [
        "start", "reserve", "settled", "reserve", "unresolved"]


@pytest.mark.parametrize("recover", [True, False])
def test_rate_limit_retries_once(tmp_path, monkeypatch, recover):
    monkeypatch.setattr("rag.eval.meter.time.sleep", lambda n: None)
    meter = Meter(1, tmp_path / "ledger")

    def limited(**kw):
        if meter.sequence == 1 or not recover:
            exc = RuntimeError("rate limited")
            exc.status_code = 429
            raise exc
        return REPLY

    if recover:
        assert meter.send(limited, PARAMS) is REPLY
    else:
        with pytest.raises(RuntimeError):
            meter.send(limited, PARAMS)
    assert meter.sequence == 2 and meter.spent == (COST if recover else 0)
    assert not meter.held and bool(meter.stop) != recover


def test_transport_shared(tmp_path):
    meter = Meter(1, tmp_path / "ledger")
    def sdk(max_retries):
        assert max_retries == 0
        return NS(beta=NS(messages=NS(create=lambda **kw: REPLY)),
                  embeddings=NS(create=lambda **kw: NS(usage=NS(total_tokens=2))))
    embedder = NS(model=EMBED, client=NS(with_options=sdk))
    session = NS(model=CHAT, provider="anthropic", client=NS(with_options=sdk), toolset=NS(embedder=embedder))
    meter.attach(session)
    session.client.beta.messages.create(**PARAMS)
    embedder.client.embeddings.create(model=EMBED, input=["example"])
    assert meter.spent == COST + 40


def test_abrupt_exit_and_corrupt_ledger(tmp_path):
    meter = Meter(1, tmp_path / "ledger")
    meter.reserve(1000, "anthropic")
    assert reconcile(meter.path)["unresolved_usd"] == 0.000001
    with meter.path.open("a") as stream:
        stream.write("{")
    with pytest.raises(ValueError):
        reconcile(meter.path)
