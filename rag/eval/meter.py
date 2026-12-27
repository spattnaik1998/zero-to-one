"""Pre-dispatch accounting for the paid evaluation CLI. Amounts are nano-USD."""
from decimal import Decimal
import json
import math
import os
from pathlib import Path
import threading
import time
from types import SimpleNamespace

UNIT = 10**9
CHAT = "claude-opus-5-5"
EMBED = "text-embedding-3-small"
# Standard input, output, cache read, ephemeral five-minute write.
RATES = (4000, 20000, 200, 5000)
EMBED_RATE = 20


class BudgetStop(RuntimeError):
    pass


def tokens(n):
    if type(n) is not int or n < 0:
        raise ValueError("Missing or invalid token count")
    return n


def request_bound(params, embedding=False):
    if params["model"] != (EMBED if embedding else CHAT):
        raise BudgetStop("Unpriced model")
    if embedding:
        texts = params["input"]
        if not isinstance(texts, list) or not all(isinstance(t, str) for t in texts):
            raise BudgetStop("Expected embedding texts")
        return sum(len(t.encode()) + 16 for t in texts) * EMBED_RATE
    # Include the complete conversation, structured SDK blocks and tool schemas.
    # Charge every input byte at the cache write rate plus protocol headroom.
    size = len(json.dumps(params, ensure_ascii=False,
                          default=lambda obj: obj.model_dump(mode="json")).encode())
    return (size + 5000) * RATES[3] + tokens(params["max_tokens"]) * RATES[1]


def charge(response, embedding):
    usage = response.usage
    if embedding:
        return tokens(usage.total_tokens) * EMBED_RATE
    counts = [usage.input_tokens, usage.output_tokens, usage.cache_read_input_tokens,
              usage.cache_creation_input_tokens]
    return sum(tokens(n) * rate for n, rate in zip(counts, RATES))


def reconcile(path: Path):
    """Recover cost and outstanding holds even if the process never wrote a report."""
    pending = {}
    uncertain = set()
    spent = held = peak = attempts = 0
    stopped = False
    with path.open(encoding="ascii") as stream:
        first = json.loads(stream.readline())
        if first["event"] != "start" or first["request"] != 0 or first["provider"] is not None:
            raise ValueError("Missing allowance")
        limit = tokens(first["nano_usd"])
        if not limit:
            raise ValueError("Empty allowance")
        for line in stream:
            row = json.loads(line)
            event, number, amount = row["event"], tokens(row["request"]), tokens(row["nano_usd"])
            provider = row["provider"]
            if provider not in ("anthropic", "openai"):
                raise ValueError("Unknown provider")
            if event == "reserve" and number == attempts + 1 and not stopped and amount:
                attempts += 1
                pending[number] = provider, amount
                held += amount
                peak = max(peak, spent + held)
                if peak > limit:
                    raise ValueError("Outstanding reservations exceeded allowance")
            elif event == "denied" and not stopped and not pending and number == 0 and spent + amount > limit:
                stopped = True
            elif number in pending and number not in uncertain:
                owner, bound = pending[number]
                if provider != owner or amount > bound:
                    raise ValueError("Provider or reservation mismatch")
                if event == "unresolved" and amount == bound:
                    uncertain.add(number)
                    stopped = True
                    continue
                if event != "settled" and not (event == "rejected" and amount == 0):
                    raise ValueError("Invalid settlement")
                del pending[number]
                held -= bound
                spent += amount
            else:
                raise ValueError("Inconsistent request ledger")
    return dict(limit_usd=limit / UNIT, attempts=attempts, spent_usd=spent / UNIT,
                unresolved_usd=held / UNIT, pending=list(pending), peak_usd=peak / UNIT,
                stopped=stopped)


class Meter:
    """One process, one run. A pending reservation survives an ambiguous interruption."""

    def __init__(self, limit, path: Path):
        if not math.isfinite(limit) or limit <= 0:
            raise ValueError("Expected a positive finite USD allowance")
        self.limit = int(Decimal(str(limit)) * UNIT)
        self.path = path
        self.lock = threading.Condition()
        self.spent = self.held = self.sequence = 0
        self.stop = None
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=False)
        self.record("start", 0, self.limit)

    def record(self, event, number, amount, provider=None):
        row = dict(event=event, request=number, nano_usd=amount, provider=provider)
        try:
            with self.path.open("a", encoding="ascii") as stream:
                print(json.dumps(row), file=stream)
                stream.flush()
                os.fsync(stream.fileno())
        except OSError:
            self.stop = "Usage ledger unavailable"
            raise

    def reserve(self, amount, provider):
        with self.lock:
            while not self.stop and self.spent + self.held + amount > self.limit:
                if not self.held:
                    self.stop = "Insufficient remaining allowance for next request"
                    self.record("denied", 0, amount, provider)
                    break
                self.lock.wait()
            if self.stop:
                raise BudgetStop(self.stop)
            self.sequence += 1
            self.record("reserve", self.sequence, amount, provider)
            self.held += amount
            return self.sequence

    def send(self, create, params, embedding=False):
        provider = "openai" if embedding else "anthropic"
        amount = request_bound(params, embedding)
        for attempt in range(2):
            number = self.reserve(amount, provider)
            try:
                result = create(**params)
                actual = charge(result, embedding)
            except BaseException as exc:
                # Retry only a definite rate-limit rejection, never an unknown outcome.
                rejected = (getattr(exc, "status_code", None) == 429
                            and getattr(exc, "code", None) != "insufficient_quota")
                with self.lock:
                    self.lock.notify_all()
                    if not rejected:
                        self.stop = "Interrupted request: reconcile outstanding reservations"
                        self.record("unresolved", number, amount, provider)
                        raise
                    self.held -= amount
                    self.record("rejected", number, 0, provider)
                    if attempt:
                        self.stop = "Repeated rate limit"
                        raise
                time.sleep(1)
                continue
            with self.lock:
                self.lock.notify_all()
                self.held -= amount
                self.spent += actual
                self.record("settled", number, actual, provider)
                if actual > amount:
                    self.stop = "Provider usage exceeded reservation"
                    raise BudgetStop(self.stop)
            return result

    def attach(self, session):
        """Wrap both transports before constructing the baseline from the same client."""
        embedder = session.toolset.embedder
        if session.model != CHAT or session.provider != "anthropic" or embedder.model != EMBED:
            raise BudgetStop("Evaluation model or provider has no approved rate")
        messages = session.client.with_options(max_retries=0).beta.messages
        embeddings = embedder.client.with_options(max_retries=0).embeddings
        session.client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(
            create=lambda **kw: self.send(messages.create, kw))))
        embedder.client = SimpleNamespace(embeddings=SimpleNamespace(
            create=lambda **kw: self.send(embeddings.create, kw, True)))

    def summary(self):
        with self.lock:
            return dict(ledger=self.path.name, attempts=self.sequence, spent_usd=self.spent / UNIT,
                        unresolved_usd=self.held / UNIT, stopped=self.stop)


if __name__ == "__main__":
    import argparse
    cli = argparse.ArgumentParser(description=reconcile.__doc__)
    cli.add_argument("ledger", type=Path)
    args = cli.parse_args()
    print(json.dumps(reconcile(args.ledger), indent=2))
