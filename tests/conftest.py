from uuid import uuid4

import pytest

from mail_router.domain.routing import Job, Message


@pytest.fixture
def message():
    return Message("jan.nowak@example.com", "Nie działa mi komputer")


@pytest.fixture
def job(message):
    return Job(uuid4(), message, 1)
