import pytest

from app import JobQueue


@pytest.mark.functional
def test_empty_queue():
    queue = JobQueue()
    assert len(queue) == 0
    assert queue.pop() is None


@pytest.mark.functional
def test_priority_and_fifo():
    queue = JobQueue()
    low = queue.enqueue("low", priority=-2)
    first = queue.enqueue("first", priority=5)
    second = queue.enqueue("second", priority=5)
    assert [queue.pop(), queue.pop(), queue.pop()] == [
        (first, "first", 1),
        (second, "second", 1),
        (low, "low", 1),
    ]
    assert queue.pop() is None


@pytest.mark.functional
def test_ids_and_duplicate_tasks():
    queue = JobQueue()
    a = queue.enqueue("repeat")
    b = queue.enqueue("repeat")
    assert (a, b) == (1, 2)
    assert queue.pop() == (a, "repeat", 1)
    assert queue.pop() == (b, "repeat", 1)


@pytest.mark.functional
def test_in_flight_is_not_queued():
    queue = JobQueue()
    job = queue.enqueue("compile")
    assert queue.pop() == (job, "compile", 1)
    assert len(queue) == 0
    assert queue.pop() is None
    assert queue.complete(job) is None
    assert queue.pop() is None


@pytest.mark.functional
def test_retry_joins_end_of_same_priority():
    queue = JobQueue()
    first = queue.enqueue("first", priority=3, max_retries=1)
    second = queue.enqueue("second", priority=3)
    assert queue.pop() == (first, "first", 1)
    assert queue.fail(first) is True
    assert len(queue) == 2
    assert queue.pop() == (second, "second", 1)
    assert queue.pop() == (first, "first", 2)


@pytest.mark.functional
def test_retry_respects_priority():
    queue = JobQueue()
    high = queue.enqueue("high", priority=4, max_retries=1)
    assert queue.pop() == (high, "high", 1)
    queue.enqueue("low", priority=0)
    assert queue.fail(high) is True
    assert queue.pop() == (high, "high", 2)


@pytest.mark.functional
def test_retry_limit_and_exhaustion():
    queue = JobQueue()
    job = queue.enqueue("scan", max_retries=2)
    for attempt in (1, 2):
        assert queue.pop() == (job, "scan", attempt)
        assert queue.fail(job) is True
    assert queue.pop() == (job, "scan", 3)
    assert queue.fail(job) is False
    assert len(queue) == 0
    assert queue.pop() is None


@pytest.mark.functional
def test_zero_retries():
    queue = JobQueue()
    job = queue.enqueue("once")
    assert queue.pop() == (job, "once", 1)
    assert queue.fail(job) is False
    with pytest.raises(KeyError):
        queue.complete(job)


@pytest.mark.functional
def test_invalid_enqueue_inputs():
    queue = JobQueue()
    with pytest.raises(TypeError):
        queue.enqueue(None)
    with pytest.raises(ValueError):
        queue.enqueue("")
    with pytest.raises(TypeError):
        queue.enqueue("task", priority=True)
    with pytest.raises(TypeError):
        queue.enqueue("task", priority=1.5)
    with pytest.raises(TypeError):
        queue.enqueue("task", max_retries=False)
    with pytest.raises(ValueError):
        queue.enqueue("task", max_retries=-1)
    assert queue.enqueue("valid") == 1


@pytest.mark.functional
def test_complete_and_fail_require_in_flight_jobs():
    queue = JobQueue()
    queued = queue.enqueue("queued")
    for operation in (queue.complete, queue.fail):
        with pytest.raises(KeyError):
            operation(queued)
        with pytest.raises(KeyError):
            operation(999)
        with pytest.raises(TypeError):
            operation(True)
        with pytest.raises(TypeError):
            operation("1")
    assert queue.pop() == (queued, "queued", 1)
    queue.complete(queued)
    for operation in (queue.complete, queue.fail):
        with pytest.raises(KeyError):
            operation(queued)


@pytest.mark.functional
def test_completing_one_job_does_not_affect_another():
    queue = JobQueue()
    a = queue.enqueue("a", max_retries=1)
    b = queue.enqueue("b", max_retries=1)
    assert queue.pop() == (a, "a", 1)
    assert queue.pop() == (b, "b", 1)
    queue.complete(a)
    assert queue.fail(b) is True
    assert queue.pop() == (b, "b", 2)
    assert queue.pop() is None
