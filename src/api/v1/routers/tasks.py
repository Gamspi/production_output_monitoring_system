from celery.result import AsyncResult
from fastapi import APIRouter

from api.v1.schemas.tasks import TaskStatusResponse
from celery_app import celery_app

router = APIRouter(prefix="/tasks", tags=["Tasks"])


@router.get("/{task_id}", response_model=TaskStatusResponse)
async def get_task_status(task_id: str):
    """
    Статус фоновой задачи Celery.

    Celery не различает «неизвестный task_id» и «ещё не начатую задачу» —
    в обоих случаях state будет PENDING.
    """
    result = AsyncResult(task_id, app=celery_app)

    if result.state == "PROGRESS":
        return TaskStatusResponse(
            task_id=task_id, status=result.state, result=result.info
        )
    if result.state == "SUCCESS":
        return TaskStatusResponse(
            task_id=task_id, status=result.state, result=result.result
        )
    if result.state == "FAILURE":
        return TaskStatusResponse(
            task_id=task_id, status=result.state, result={"error": str(result.info)}
        )

    return TaskStatusResponse(task_id=task_id, status=result.state)
