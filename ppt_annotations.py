"""Shared case annotations, stored outside release materials and source control."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from flask import current_app


def connect():
    path = current_app.config['ANNOTATION_DB']
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('CREATE TABLE IF NOT EXISTS annotations (record_id TEXT PRIMARY KEY, verdict TEXT NOT NULL, problem TEXT NOT NULL, revision INTEGER NOT NULL, updated_at TEXT NOT NULL, reviewer TEXT NOT NULL, source_json TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS annotation_history (record_id TEXT NOT NULL, revision INTEGER NOT NULL, verdict TEXT NOT NULL, problem TEXT NOT NULL, updated_at TEXT NOT NULL, reviewer TEXT NOT NULL, source_json TEXT NOT NULL, PRIMARY KEY(record_id, revision))')
    db.commit()
    return db


def empty():
    return dict(verdict='unreviewed', problem='', revision=0, updated_at='', reviewer='')


def visible(row):
    return {key: row[key] for key in ('verdict', 'problem', 'revision', 'updated_at', 'reviewer')}


def all_annotations():
    with closing(connect()) as db:
        return {row['record_id']: visible(row) for row in db.execute('SELECT * FROM annotations')}


def read(key):
    with closing(connect()) as db:
        row = db.execute('SELECT * FROM annotations WHERE record_id=?', (key,)).fetchone()
        return visible(row) if row else empty()


def save(record, data, reviewer=''):
    if not isinstance(data, dict):
        raise ValueError('标注内容必须是 JSON 对象')
    verdict, problem, revision = (data.get(k) for k in ('verdict', 'problem', 'revision'))
    if verdict not in ('unreviewed', 'pass', 'partial_pass', 'fail'):
        raise ValueError('请选择通过、部分通过、不通过或未标注')
    if not isinstance(problem, str) or len(problem) > 10000:
        raise ValueError('问题说明必须为文本，最多 10000 字')
    if type(revision) is not int or revision < 0:
        raise ValueError('缺少标注版本，请重新加载后保存')
    problem = problem.strip() if verdict in ('fail', 'partial_pass') else ''
    if verdict in ('fail', 'partial_pass') and not problem:
        raise ValueError('部分通过或不通过时必须填写问题说明')
    if 'reviewer' in data:
        if not isinstance(data['reviewer'], str) or len(data['reviewer']) > 100:
            raise ValueError('\u6807\u6ce8\u4eba\u5fc5\u987b\u4e3a\u6587\u672c\uff0c\u6700\u591a 100 \u5b57')
        reviewer = data['reviewer'].strip()
    key = record['id']
    updated = datetime.now(timezone.utc).isoformat(timespec='seconds')
    evidence = json.dumps({k: record.get(k) for k in ('id', 'group', 'source', 'source_line', 'source_sha', 'trajectory_file')}, ensure_ascii=False)
    with closing(connect()) as db:
        with db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM annotations WHERE record_id=?', (key,)).fetchone()
            # Older clients omit the editable reviewer field; retain its value.
            if 'reviewer' not in data and row:
                reviewer = row['reviewer']
            actual = row['revision'] if row else 0
            if actual != revision:
                return None
            revision += 1
            values = (key, verdict, problem, revision, updated, reviewer, evidence)
            db.execute('INSERT INTO annotations VALUES (?,?,?,?,?,?,?) ON CONFLICT(record_id) DO UPDATE SET verdict=excluded.verdict, problem=excluded.problem, revision=excluded.revision, updated_at=excluded.updated_at, reviewer=excluded.reviewer, source_json=excluded.source_json', values)
            db.execute('INSERT INTO annotation_history VALUES (?,?,?,?,?,?,?)', (key, revision, verdict, problem, updated, reviewer, evidence))
    return dict(verdict=verdict, problem=problem, revision=revision, updated_at=updated, reviewer=reviewer)
