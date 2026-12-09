from dicing import RandomStrategy, SeededRandomStrategy


class DicingRandomStrategyFactory:
    def create(self, seed: int | str) -> RandomStrategy:
        return SeededRandomStrategy(seed)
