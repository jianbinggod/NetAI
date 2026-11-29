import time


class RunRegistry:
    """记录正在执行的任务，供外部发起终止。"""

    def __init__(self) -> None:
        self._runs: dict[str, dict] = {}

    def start(self, run_id: str) -> None:
        self._runs[run_id] = {"cancelled": False, "started": time.time()}

    def cancel(self, run_id: str) -> bool:
        """终止主任务及其所有子任务（多设备编排中每台设备是 run_id:device）。"""
        hit = False
        for key, run in self._runs.items():
            if key == run_id or key.startswith(run_id + ":"):
                run["cancelled"] = True
                hit = True
        return hit

    def cancelled(self, run_id: str) -> bool:
        run = self._runs.get(run_id)
        return bool(run and run["cancelled"])

    def finish(self, run_id: str) -> None:
        self._runs.pop(run_id, None)


runs = RunRegistry()
