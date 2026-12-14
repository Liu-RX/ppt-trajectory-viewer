"""Serve a local PPT workbench and JSONL trajectory browser."""

import argparse
import hashlib
import json
import os
from pathlib import Path

from flask import Flask, jsonify, redirect, request, send_from_directory
from waitress import serve

import jsonl_index
from ppt_workbench import bp, load_cases, resolve_file


HERE = Path(__file__).resolve().parent


def create_app(data_dir, state_dir):
    root = data_dir.resolve(strict=True)
    if not root.is_dir():
        raise ValueError('The data directory must be a directory')
    app = Flask(__name__)
    app.config.update(
        TRUSTED_HOSTS=['127.0.0.1', 'localhost', '[::1]'],
        MAX_CONTENT_LENGTH=64 * 1024,
        DATA_DIR=root,
        ANNOTATION_DB=state_dir / 'annotations.sqlite3',
        PPT_CASES=load_cases(root),
    )
    app.register_blueprint(bp)

    @app.after_request
    def protect_response(response):
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self'; font-src 'self'; connect-src 'self'; object-src 'none'; "
            "frame-ancestors 'self'; base-uri 'none'; form-action 'self'"
        )
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        if request.path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.errorhandler(ValueError)
    def invalid_request(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(FileNotFoundError)
    def missing_file(error):
        return jsonify(error='文件不存在'), 404

    @app.errorhandler(PermissionError)
    def forbidden_file(error):
        return jsonify(error='文件不在配置的数据目录中'), 403

    @app.get('/')
    def index():
        return viewer() if request.args.get('ppt_record') else redirect('/ppt')

    @app.get('/trajectories')
    def viewer():
        return send_from_directory(HERE, 'viewer.html')

    @app.get('/api/folders')
    def folders():
        found = []
        for current, dirs, names in os.walk(root):
            dirs[:] = sorted(d for d in dirs if not d.startswith('.') and not Path(current, d).is_symlink())
            count = sum(name.endswith('.jsonl') and not name.startswith('.') and not Path(current, name).is_symlink()
                        for name in names)
            if count or Path(current) == root:
                relative = Path(current).relative_to(root).as_posix()
                found.append(dict(path='' if relative == '.' else relative,
                                  name='数据目录' if relative == '.' else relative, file_count=count))
        return jsonify(folders=found, base_dir='.')

    @app.get('/api/files')
    def files():
        folder = request.args.get('folder', '')
        directory = resolve_file(root, folder or '.')
        if not directory.is_dir():
            raise FileNotFoundError
        recursive = request.args.get('recursive', 'false').lower() == 'true'
        result = []
        for current, dirs, names in os.walk(directory):
            dirs[:] = sorted(d for d in dirs if not d.startswith('.') and not Path(current, d).is_symlink())
            for name in sorted(names):
                file = Path(current, name)
                if name.endswith('.jsonl') and not name.startswith('.') and not file.is_symlink() and file.is_file():
                    result.append(dict(name=file.relative_to(directory).as_posix(), size=file.stat().st_size,
                                       line_count=jsonl_index.cached_count(file), recursive=recursive))
            if not recursive:
                break
        return jsonify(files=result, folder=folder)

    def requested_index():
        folder = request.args.get('folder', '')
        name = request.args.get('file', '')
        base = resolve_file(root, folder or '.')
        return jsonl_index.get_index(resolve_file(base, name, {'.jsonl'}))

    @app.get('/api/file_status')
    def file_status():
        status = requested_index().status()
        return jsonify(**status, line_count=status['total_lines'], file=request.args.get('file', ''))

    @app.get('/api/line')
    def line():
        number = int(request.args.get('line', '0'))
        if number < 0:
            raise ValueError('行号必须为非负整数')
        entry = requested_index()
        position = entry.position(number)
        status = entry.status()
        if position is None:
            if status['index_error']:
                return jsonify(error=status['index_error']), 409
            if not status['complete']:
                return jsonify(**status, pending=True, line=number), 202
            return jsonify(error='行号超出范围', **status), 404
        with open(entry.path, 'rb') as source:
            source.seek(position)
            raw = source.readline()
            has_next = bool(source.read(1))
        if not raw:
            return jsonify(error='行号超出范围', **status), 404
        try:
            data = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
            return jsonify(error='该行不是有效的 JSON'), 422
        return jsonify(data=data, line=number, file=request.args['file'], folder=request.args.get('folder', ''),
                       has_next=has_next, **entry.status())

    @app.get('/api/search')
    def search():
        query = request.args.get('q', '').casefold()
        if not query:
            raise ValueError('需要输入搜索内容')
        entry = requested_index()
        results = []
        with open(entry.path, 'rb') as source:
            for number, raw in enumerate(source):
                text = raw.decode('utf-8', errors='replace').strip()
                if query in text.casefold():
                    results.append(dict(line=number, preview=text[:200]))
                    if len(results) == 20:
                        break
        return jsonify(results=results)

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=HERE / 'examples' / 'demo')
    parser.add_argument('--state-dir', type=Path, default=HERE / '.viewer-state')
    parser.add_argument('--port', type=int, default=5002)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('--port 必须介于 1 和 65535 之间')
    identity = hashlib.sha256(os.fsencode(args.data_dir.resolve())).hexdigest()
    state = args.state_dir.resolve() / identity
    jsonl_index.CACHE_DIR = state / 'jsonl-index'
    try:
        app = create_app(args.data_dir, state)
    except (OSError, ValueError) as error:
        parser.exit(1, f'{error}\n')
    print(f'PPT viewer: http://127.0.0.1:{args.port}/', flush=True)
    serve(app, host='127.0.0.1', port=args.port, threads=8)


if __name__ == '__main__':
    main()
