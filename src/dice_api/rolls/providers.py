from dishka import Provider, Scope, provide

from dice_api.rolls.ports import RandomStrategyFactory
from dice_api.rolls.random import DicingRandomStrategyFactory


class RollsProvider(Provider):
    scope = Scope.APP

    @provide
    def random_factory(self) -> RandomStrategyFactory:
        return DicingRandomStrategyFactory()
