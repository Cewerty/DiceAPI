from __future__ import annotations

from typing import Protocol

from dicing import RandomStrategy


class RandomStrategyFactory(Protocol):
    def create(self, seed: int | str) -> RandomStrategy: ...
