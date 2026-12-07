import uuid


def new_id(prefix: str = "", n: int = 10) -> str:
    return f"{prefix}{uuid.uuid4().hex[:n]}"
