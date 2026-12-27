"""Per operation and model, shared across workers via the existing admission Redis."""

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import hashlib
import json
import threading
import time
from uuid import uuid4

from app.chat_limits import shared_enabled


class ModelProviderError(RuntimeError):
    pass


class TemporaryFailure(ModelProviderError):
    pass


class CircuitOpen(ModelProviderError):
    pass


@dataclass
class Health:
    failures: int = 0
    until: float = 0
    epoch: str = ""
    probe: str = ""


_local = {}
_lock = threading.Lock()


def identity(endpoint, model, purpose="text"):
    return (
        "plan:circuit:"
        + hashlib.sha256((purpose + "\n" + endpoint.rstrip("/") + "\n" + model).encode()).hexdigest()
    )


@contextmanager
def locked(key):
    if not shared_enabled():
        with _lock:
            state = _local.setdefault(key, Health())
            yield state, time.monotonic()
        return
    from app.shared_admission import cache
    from redis.exceptions import RedisError

    try:
        client = cache()
        with client.lock(key + ":mutex", timeout=10, blocking_timeout=2):
            raw = client.get(key)
            state = Health(**json.loads(raw)) if raw else Health()
            before = asdict(state)
            seconds, micro = client.time()
            yield state, seconds + micro / 1e6
            if before != asdict(state):
                client.set(key, json.dumps(asdict(state)), ex=3600)
    except RedisError:
        raise ModelProviderError("模型健康服务暂不可用") from None


def inspect(key):
    with locked(key) as (state, now):
        label = (
            "半开探测中"
            if state.probe and now < state.until
            else "熔断中"
            if now < state.until
            else "等待探测"
            if state.until
            else "正常"
        )
        return dict(
            status=label,
            failures=state.failures,
            seconds=max(0, int(state.until - now + 0.999)),
        )


@contextmanager
def attempt(key):
    with locked(key) as (state, now):
        if now < state.until:
            raise CircuitOpen("模型暂时熔断，请稍后再试")
        if state.until:
            state.probe = uuid4().hex
            state.until = now + 150
        if not state.epoch:
            state.epoch = uuid4().hex
        epoch, probe = state.epoch, state.probe
    result = "neutral"
    try:
        yield
        result = "ok"
    except TemporaryFailure:
        result = "fail"
        raise
    finally:
        try:
            with locked(key) as (state, now):
                if (state.epoch, state.probe) == (epoch, probe):
                    if result == "fail":
                        state.failures += 1
                        if probe or state.failures >= 2:
                            state.until = now + 30
                            state.epoch = uuid4().hex
                            state.probe = ""
                    elif probe and result == "neutral":
                        state.probe = ""
                        state.until = now
                    else:
                        state.failures = 0
                        state.until = 0
                        state.probe = ""
        except ModelProviderError:
            # A lost health update must never replay an already billed request.
            import logging

            logging.getLogger(__name__).warning("Could not update model health")
