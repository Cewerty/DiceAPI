from dice_api.auth.adapters.argon2 import Argon2PasswordHasher


def test_password_roundtrip() -> None:
    hasher = Argon2PasswordHasher()
    password_hash = hasher.hash("correct horse battery staple")

    assert password_hash != "correct horse battery staple"
    assert hasher.verify("correct horse battery staple", password_hash)
    assert not hasher.verify("wrong password", password_hash)


def test_verify_handles_garbage_hash() -> None:
    hasher = Argon2PasswordHasher()

    assert not hasher.verify("secret", "not-a-hash")
