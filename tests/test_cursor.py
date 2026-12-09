import pytest

from dice_api.audit.cursor import HistoryFilters, decode_cursor, encode_cursor
from dice_api.rolls.repository import hash_request
from dice_api.rolls.schemas import RollRequest
from dice_api.shared.errors import AppError


def test_cursor_roundtrip() -> None:
    filters = HistoryFilters(sort="-created_at", source="notation")

    cursor = encode_cursor(42, filters)

    assert decode_cursor(cursor, filters) == 42
    assert cursor == encode_cursor(42, filters)


def test_cursor_rejects_other_filters() -> None:
    cursor = encode_cursor(42, HistoryFilters(sort="-created_at"))

    with pytest.raises(AppError) as exc_info:
        decode_cursor(cursor, HistoryFilters(sort="-created_at", source="prefab"))
    assert exc_info.value.slug == "invalid-cursor"


@pytest.mark.parametrize("cursor", ["", "not-base64!", "e30", "W10"])
def test_cursor_rejects_garbage(cursor: str) -> None:
    with pytest.raises(AppError) as exc_info:
        decode_cursor(cursor, HistoryFilters())
    assert exc_info.value.slug == "invalid-cursor"


def test_request_hash_is_canonical() -> None:
    assert hash_request(RollRequest(notation="1d6")) == hash_request(RollRequest(notation="1d6", seed=None))
    assert hash_request(RollRequest(notation="1d6", seed=1)) != hash_request(RollRequest(notation="1d6", seed=2))
