from pydantic import BaseModel


class ErrorDetail(BaseModel):
    """Тело ответа обработчика AppException: {"detail": "..."}."""

    detail: str


def error_responses(codes: dict[int, str]) -> dict[int, dict]:
    return {
        code: {"model": ErrorDetail, "description": description}
        for code, description in codes.items()
    }
