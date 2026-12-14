"""Incremental byte-offset indexes. Read JSONL records without scanning the file again."""
from array import array
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import threading

CACHE_DIR = Path(__file__).resolve().parent / '.cache' / 'jsonl-index'
CHUNK_SIZE = 4 * 1024 * 1024
MAX_ENTRIES = 4
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='jsonl-index')
_entries = OrderedDict()
_entries_lock = threading.Lock()


def signature(path):
    stat = os.stat(path)
    return [stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]


class FileIndex:
    def __init__(self, path, stamp):
        self.path = path
        self.stamp = stamp
        self.version = hashlib.sha256((path + repr(stamp)).encode()).hexdigest()
        self.offsets = array('Q', [0] if stamp[0] else [])
        self.scanned = 0
        self.complete = False
        self.error = None
        self.lock = threading.Lock()
        self.future = None

    def status(self):
        with self.lock:
            return {
                'total_lines': len(self.offsets) if self.complete else None,
                'indexed_lines': len(self.offsets) if self.complete else max(0, len(self.offsets) - 1),
                'indexed_bytes': self.scanned, 'size': self.stamp[0],
                'complete': self.complete, 'index_error': self.error, 'version': self.version,
            }

    def position(self, line):
        with self.lock:
            return self.offsets[line] if 0 <= line < len(self.offsets) else None

    def cache_path(self):
        return CACHE_DIR / (hashlib.sha256(self.path.encode()).hexdigest() + '.idx')

    def restore(self):
        try:
            with self.cache_path().open('rb') as fh:
                header = json.loads(fh.readline(4096))
                if header['stamp'] != self.stamp or header['byteorder'] != sys.byteorder:
                    return False
                offsets = array('Q')
                offsets.fromfile(fh, header['count'])
                if fh.read(1) or bool(offsets) != bool(self.stamp[0]):
                    return False
                if offsets and (offsets[0] != 0 or offsets[-1] >= self.stamp[0]):
                    return False
            with self.lock:
                self.offsets = offsets
                self.scanned = self.stamp[0]
                self.complete = True
            return True
        except (OSError, ValueError, KeyError, EOFError, OverflowError):
            return False

    def persist(self):
        temporary = None
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=CACHE_DIR, delete=False) as fh:
                temporary = fh.name
                header = {'stamp': self.stamp, 'byteorder': sys.byteorder, 'count': len(self.offsets)}
                fh.write((json.dumps(header) + '\n').encode())
                self.offsets.tofile(fh)
            os.replace(temporary, self.cache_path())
        except OSError:
            logging.exception('Cannot save JSONL index; memory index remains usable')
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)

    def build(self):
        try:
            if self.restore():
                return
            with open(self.path, 'rb') as fh:
                absolute = 0
                while chunk := fh.read(CHUNK_SIZE):
                    starts = array('Q')
                    cursor = 0
                    while True:
                        newline = chunk.find(b'\n', cursor)
                        if newline < 0:
                            break
                        starts.append(absolute + newline + 1)
                        cursor = newline + 1
                    absolute += len(chunk)
                    with self.lock:
                        self.offsets.extend(starts)
                        self.scanned = absolute
                if signature(self.path) != self.stamp:
                    raise OSError('File changed during indexing; reopen the file to retry')
                with self.lock:
                    if self.offsets and self.offsets[-1] == absolute:
                        self.offsets.pop()
                    self.scanned = absolute
                    self.complete = True
            self.persist()
        except Exception as exc:
            with self.lock:
                self.error = str(exc)
            logging.exception('JSONL indexing failed: %s', self.path)


def get_index(path):
    path = os.path.realpath(path)
    stamp = signature(path)
    with _entries_lock:
        entry = _entries.get(path)
        if entry is None or entry.stamp != stamp:
            entry = FileIndex(path, stamp)
            _entries[path] = entry
            entry.future = _pool.submit(entry.build)
        _entries.move_to_end(path)
        # Keep active builders tracked to avoid starting duplicate scans.
        for key in list(_entries):
            if len(_entries) <= MAX_ENTRIES:
                break
            candidate = _entries[key]
            if key != path and candidate.future.done():
                del _entries[key]
        return entry


def cached_count(path):
    path = os.path.realpath(path)
    stamp = signature(path)
    with _entries_lock:
        entry = _entries.get(path)
        if entry is not None and entry.stamp == stamp:
            return entry.status()['total_lines']
    return None
