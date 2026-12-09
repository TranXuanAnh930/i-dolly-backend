import hashlib

from passlib.context import CryptContext

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def hash_password(password : str) -> str:
    return pwd_context.hash(password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)

def hash_token(token: str) -> str:
    """SHA-256 hex digest of a random secret token (refresh tokens, invitations), the form it is
    stored and looked up in. See hash_refresh_token for why unsalted and fast is right here."""
    return hashlib.sha256(token.encode()).hexdigest()

def hash_refresh_token(token: str) -> str:
    """SHA-256 hex digest of a refresh token, the form it is stored and looked up in.

    Unsalted and fast on purpose: the token is a random UUID4 (122 bits), so it can't be guessed
    the way a password can, and a deterministic hash keeps the lookup an indexed equality. The same
    digest in SQL is encode(sha256(convert_to(token, 'UTF8')), 'hex')."""
    return hashlib.sha256(token.encode()).hexdigest()