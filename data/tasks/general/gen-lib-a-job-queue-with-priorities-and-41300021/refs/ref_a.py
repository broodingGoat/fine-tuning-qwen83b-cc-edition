import heapq


class JobQueue:
    def __init__(self):
        self._jobs = {}
        self._ready = []
        self._next_id = 1
        self._sequence = 0

    def _queue(self, job_id):
        priority = self._jobs[job_id]["priority"]
        heapq.heappush(self._ready, (-priority, self._sequence, job_id))
        self._sequence += 1

    def enqueue(self, task: str, priority: int = 0, max_retries: int = 0) -> int:
        if not isinstance(task, str):
            raise TypeError("task must be a string")
        if not task:
            raise ValueError("task must not be empty")
        if type(priority) is not int:
            raise TypeError("priority must be an integer")
        if type(max_retries) is not int:
            raise TypeError("max_retries must be an integer")
        if max_retries < 0:
            raise ValueError("max_retries must be nonnegative")

        job_id = self._next_id
        self._next_id += 1
        self._jobs[job_id] = {
            "task": task,
            "priority": priority,
            "max_retries": max_retries,
            "attempts": 0,
            "in_flight": False,
        }
        self._queue(job_id)
        return job_id

    def pop(self) -> tuple[int, str, int] | None:
        if not self._ready:
            return None
        _, _, job_id = heapq.heappop(self._ready)
        job = self._jobs[job_id]
        job["attempts"] += 1
        job["in_flight"] = True
        return job_id, job["task"], job["attempts"]

    def _in_flight(self, job_id):
        if type(job_id) is not int:
            raise TypeError("job_id must be an integer")
        job = self._jobs.get(job_id)
        if job is None or not job["in_flight"]:
            raise KeyError(job_id)
        return job

    def complete(self, job_id: int) -> None:
        self._in_flight(job_id)
        del self._jobs[job_id]

    def fail(self, job_id: int) -> bool:
        job = self._in_flight(job_id)
        if job["attempts"] > job["max_retries"]:
            del self._jobs[job_id]
            return False
        job["in_flight"] = False
        self._queue(job_id)
        return True

    def __len__(self) -> int:
        return len(self._ready)
