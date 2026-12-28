from core.exceptions import AppException
from fastapi import status

class ProductCodeNotUniqueException(AppException):
    def __init__(self, unique_code: str):
        super().__init__(
            message=f"product with {unique_code} unique code already exist",
            status_code=status.HTTP_409_CONFLICT
        )
