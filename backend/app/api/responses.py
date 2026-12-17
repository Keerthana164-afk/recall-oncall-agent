from typing import Any


def success(data: Any) -> dict[str, Any]:
    return {"data": data, "error": None}


def failure(code: str, message: str) -> dict[str, Any]:
    return {
        "data": None,
        "error": {"code": code, "message": message},
    }
