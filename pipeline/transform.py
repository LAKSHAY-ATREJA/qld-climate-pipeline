"""Transform: build SQL models in dependency order (a tiny dbt-style runner).

Each ``models/**/<name>.sql`` file is a single SELECT. References to other
models are written ``{{ ref('model_name') }}``; the runner reads those refs,
sorts models topologically and materialises each one as a table. Cycles and
unknown refs fail loudly before anything is built.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

from .config import MODELS_DIR

REF = re.compile(r"\{\{\s*ref\(\s*['\"](\w+)['\"]\s*\)\s*\}\}")
SOURCES = {"raw_daily_weather", "seed_locations"}


@dataclass(frozen=True)
class Model:
    name: str
    path: Path
    sql: str
    refs: frozenset[str]


def discover(models_dir: Path = MODELS_DIR) -> dict[str, Model]:
    models = {}
    for path in sorted(models_dir.rglob("*.sql")):
        sql = path.read_text()
        name = path.stem
        if name in models:
            raise ValueError(f"duplicate model name {name!r}")
        models[name] = Model(name, path, sql, frozenset(REF.findall(sql)))
    return models


def build_order(models: dict[str, Model]) -> list[str]:
    graph = {}
    for model in models.values():
        unknown = model.refs - models.keys() - SOURCES
        if unknown:
            raise ValueError(f"{model.name} refers to unknown model(s): {sorted(unknown)}")
        graph[model.name] = {r for r in model.refs if r in models}
    try:
        return list(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise ValueError(f"model dependency cycle: {exc.args[1]}") from None


def render(sql: str) -> str:
    return REF.sub(lambda m: m.group(1), sql)


def run_models(conn: sqlite3.Connection, models_dir: Path = MODELS_DIR) -> list[tuple[str, int]]:
    models = discover(models_dir)
    built = []
    for name in build_order(models):
        select = render(models[name].sql).strip().rstrip(";")
        with conn:
            conn.execute(f"DROP TABLE IF EXISTS {name}")
            conn.execute(f"CREATE TABLE {name} AS {select}")
        rows = conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        built.append((name, rows))
    return built
