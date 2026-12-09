from argon2 import PasswordHasher as _Argon2Hasher
from argon2.exceptions import Argon2Error, InvalidHashError


class Argon2PasswordHasher:
    def __init__(self) -> None:
        self._hasher = _Argon2Hasher()

    def hash(self, password: str) -> str:
        return self._hasher.hash(password)

    def verify(self, password: str, password_hash: str) -> bool:
        try:
            return self._hasher.verify(password_hash, password)
        except Argon2Error, InvalidHashError:
            return False
