from __future__ import annotations

from collections.abc import Sequence

from dishka import AsyncContainer, Provider, make_async_container
from dishka.integrations.fastapi import FromDishka
from sqlalchemy.ext.asyncio import AsyncSession

from dice_api.auth.providers import AuthProvider
from dice_api.config import Settings
from dice_api.rolls.ports import RandomStrategyFactory
from dice_api.rolls.providers import RollsProvider
from dice_api.shared.providers import AppProvider, RequestProvider

SessionDep = FromDishka[AsyncSession]
SettingsDep = FromDishka[Settings]
RandomStrategyFactoryDep = FromDishka[RandomStrategyFactory]


def create_container(settings: Settings, extra_providers: Sequence[Provider] = ()) -> AsyncContainer:
    return make_async_container(
        AppProvider(settings),
        RequestProvider(),
        AuthProvider(),
        RollsProvider(),
        *extra_providers,
    )
