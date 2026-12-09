from polyfactory.factories.pydantic_factory import ModelFactory

from dice_api.auth.schemas import RegisterRequest


class RegisterRequestFactory(ModelFactory[RegisterRequest]):
    __model__ = RegisterRequest


def test_generated_register_dto_roundtrips() -> None:
    dto = RegisterRequestFactory.build()

    assert RegisterRequest.model_validate(dto.model_dump()) == dto
