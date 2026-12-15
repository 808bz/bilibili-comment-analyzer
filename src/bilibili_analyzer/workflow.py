"""
P4 工作流引擎

职责：把数据管线拆成可独立记录的分阶段工作流——每阶段记录状态、
耗时、输出文件；支持断点续跑（--resume）与结构化运行日志
（run.log 人类可读 + run_log.json 结构化 + run_state.json 状态）。
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional


@dataclass
class StageRecord:
    name: str
    status: str = "pending"  # pending / running / ok / failed / skipped
    started_at: str = ""
    finished_at: str = ""
    duration: float = 0.0
    output_files: list[str] = field(default_factory=list)
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["duration"] = round(self.duration, 3)
        return data


class RunLogger:
    """结构化运行日志：写 run.log（文本）+ run_log.json（结构化）。"""

    def __init__(self, out_dir: Path):
        self.out_dir = Path(out_dir)
        self.entries: list[dict[str, Any]] = []
        self.log_path = self.out_dir / "run.log"

    def log(self, level: str, message: str, **extra: Any) -> None:
        entry = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "level": level,
            "message": message,
            **extra,
        }
        self.entries.append(entry)
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(f"[{entry['ts']}] [{level}] {message}\n")

    def info(self, message: str, **extra: Any) -> None:
        self.log("INFO", message, **extra)

    def warning(self, message: str, **extra: Any) -> None:
        self.log("WARN", message, **extra)

    def error(self, message: str, **extra: Any) -> None:
        self.log("ERROR", message, **extra)

    def save(self) -> Path:
        path = self.out_dir / "run_log.json"
        path.write_text(json.dumps(self.entries, ensure_ascii=False, indent=2), encoding="utf-8")
        return path


class Workflow:
    """分阶段工作流执行器。

    - add_stage 注册阶段（skip=True 表示该阶段本次未启用）
    - run(target) 按注册顺序执行到 target（"all" 或阶段名）
    - resume=True 时，上次已成功的阶段自动跳过，并从产物文件恢复
    """

    def __init__(self, *, out_dir: Path, resume: bool = False, logger: Optional[RunLogger] = None):
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.logger = logger or RunLogger(self.out_dir)
        self.resume = resume
        self.stages: dict[str, Callable[[Workflow], dict[str, Any]]] = {}
        self.skip_flags: dict[str, bool] = {}
        self.data: dict[str, Any] = {}
        self.records: dict[str, StageRecord] = {}
        self._prev_state = self._load_prev_state()

    def _load_prev_state(self) -> dict[str, Any]:
        path = self.out_dir / "run_state.json"
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8")).get("stages", {})
            except (json.JSONDecodeError, OSError):
                return {}
        return {}

    def add_stage(self, name: str, fn: Callable[[Workflow], dict[str, Any]], *, skip: bool = False) -> None:
        self.stages[name] = fn
        self.skip_flags[name] = skip

    def _save_state(self) -> Path:
        path = self.out_dir / "run_state.json"
        path.write_text(
            json.dumps(
                {
                    "stages": {name: rec.to_dict() for name, rec in self.records.items()},
                    "updated_at": datetime.now().isoformat(timespec="seconds"),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return path

    def run(self, target: str = "all") -> list[StageRecord]:
        names = list(self.stages.keys())
        if target == "all":
            selected = names
        else:
            if target not in names:
                raise ValueError(f"未知阶段: {target}（可选: {names}）")
            selected = names[: names.index(target) + 1]

        for name in selected:
            record = self.records.setdefault(name, StageRecord(name=name))
            if self.skip_flags.get(name):
                record.status = "skipped"
                self.logger.info(f"阶段 {name} 已跳过（本次未启用）")
                continue

            prev = self._prev_state.get(name, {})
            if self.resume and prev.get("status") == "ok":
                record.status = "skipped"
                record.output_files = prev.get("output_files", [])
                self.logger.info(f"阶段 {name} 上次已成功，跳过（--resume）")
                continue

            record.status = "running"
            record.started_at = datetime.now().isoformat(timespec="seconds")
            started = time.monotonic()
            try:
                result = self.stages[name](self) or {}
                record.output_files = result.get("output_files", [])
                record.error = ""
                record.status = "ok"
                self.logger.info(f"阶段 {name} 完成，输出 {len(record.output_files)} 个文件")
            except Exception as exc:
                record.error = str(exc)
                record.status = "failed"
                self.logger.error(f"阶段 {name} 失败: {exc}")
                self._save_state()
                raise
            finally:
                record.finished_at = datetime.now().isoformat(timespec="seconds")
                record.duration = time.monotonic() - started

            self._save_state()

        self.logger.save()
        return [self.records[name] for name in selected]

    def stage_status(self, name: str) -> str:
        record = self.records.get(name)
        return record.status if record else "pending"

    def output_files_of(self, name: str) -> list[str]:
        record = self.records.get(name)
        return list(record.output_files) if record else []