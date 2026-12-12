from collections import deque


class JobQueue:
    def __init__(self):
        self._waiting = {}
        self._records = {}
        self._running = set()
        self._counter = 0
        self._waiting_count = 0

    def enqueue(self, task: str, priority: int = 0, max_retries: int = 0) -> int:
        if not isinstance(task, str):
            raise TypeError("invalid task type")
        if task == "":
            raise ValueError("empty task")
        if isinstance(priority, bool) or not isinstance(priority, int):
            raise TypeError("invalid priority type")
        if isinstance(max_retries, bool) or not isinstance(max_retries, int):
            raise TypeError("invalid retry type")
        if max_retries < 0:
            raise ValueError("negative retry count")

        self._counter += 1
        job_id = self._counter
        # Record: task, priority, retry allowance, dispatch count.
        self._records[job_id] = [task, priority, max_retries, 0]
        self._put(job_id)
        return job_id

    def _put(self, job_id):
        priority = self._records[job_id][1]
        self._waiting.setdefault(priority, deque()).append(job_id)
        self._waiting_count += 1

    def pop(self) -> tuple[int, str, int] | None:
        if not self._waiting_count:
            return None
        priority = max(self._waiting)
        ids = self._waiting[priority]
        job_id = ids.popleft()
        if not ids:
            del self._waiting[priority]
        self._waiting_count -= 1
        self._running.add(job_id)
        record = self._records[job_id]
        record[3] += 1
        return job_id, record[0], record[3]

    def _check_running(self, job_id):
        if isinstance(job_id, bool) or not isinstance(job_id, int):
            raise TypeError("invalid job ID type")
        if job_id not in self._running:
            raise KeyError(job_id)

    def complete(self, job_id: int) -> None:
        self._check_running(job_id)
        self._running.remove(job_id)
        del self._records[job_id]

    def fail(self, job_id: int) -> bool:
        self._check_running(job_id)
        self._running.remove(job_id)
        record = self._records[job_id]
        if record[3] <= record[2]:
            self._put(job_id)
            return True
        del self._records[job_id]
        return False

    def __len__(self) -> int:
        return self._waiting_count
