from datetime import date

from fastapi import status
from core.exceptions import NotFoundException, AppException

class BatchNotFoundException(NotFoundException):
    def __init__(self, batch_id: int):
        super().__init__(
            identifier=batch_id,
            resource='Batch'
        )
class BatchNotUniqueException(AppException):
    def __init__(self, batch_number: int, batch_data: date):
        super().__init__(
            message=f"Batch with number {batch_number} at {batch_data} is not unique",
            status_code=status.HTTP_409_CONFLICT
        )


class BatchesNotFoundException(AppException):
    def __init__(self, batch_ids: list[int]):
        super().__init__(
            message=f"Batches with ids {batch_ids} not found",
            status_code=status.HTTP_404_NOT_FOUND,
        )
