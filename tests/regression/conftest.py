import pytest

# The offline guard is shared with the API and core suites in tests/conftest.py.

@pytest.fixture
def make_task():
    from app.schemas.planner.task import Task, TaskStatus
    def _make(task_id: int, tool_name: str = "get_current_weather", arguments: dict = None, depends_on: list[int] = None, status: TaskStatus = TaskStatus.PENDING):
        return Task(
            id=task_id,
            tool_name=tool_name,
            description=f"Task {task_id}",
            arguments=arguments if arguments is not None else {"city": "Jaipur"},
            depends_on=depends_on or [],
            status=status,
        )
    return _make
