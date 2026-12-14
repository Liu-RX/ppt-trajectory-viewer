"""Read cases and serve only the artifacts linked by the local dataset manifest."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re

from flask import Blueprint, current_app, jsonify, request, send_file, send_from_directory

from jsonl_index import get_index
import ppt_annotations as annotations


bp = Blueprint('ppt', __name__)
CASE_ID = re.compile(r'[a-zA-Z0-9_-]{1,100}')
IMAGE_TYPES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp'}


def resolve_file(root, name, suffixes=None):
    if not isinstance(name, str) or not name or any(char in name for char in '\\:\x00'):
        raise ValueError('需要使用数据目录内的相对路径')
    relative = PurePosixPath(name)
    if relative.is_absolute() or '..' in relative.parts or any(part.startswith('.') for part in relative.parts):
        raise PermissionError
    path = (root / relative).resolve(strict=False)
    if not path.is_relative_to(root):
        raise PermissionError
    if suffixes and (path.suffix.lower() not in suffixes or not path.is_file()):
        raise FileNotFoundError
    return path


def read_manifest(root):
    manifest = resolve_file(root, 'cases.json')
    if not manifest.is_file():
        return []
    data = json.loads(manifest.read_text(encoding='utf-8-sig'))
    if not isinstance(data, list):
        raise ValueError('cases.json 必须包含 case 数组')
    return data


def load_cases(root):
    cases = {}
    for raw in read_manifest(root):
        if not isinstance(raw, dict):
            raise ValueError('每个 case 必须是 JSON 对象')
        key = raw.get('id')
        kind = raw.get('type')
        line = raw.get('line')
        query = raw.get('query')
        if not isinstance(key, str) or not CASE_ID.fullmatch(key) or key in cases:
            raise ValueError('case ID 必须唯一，由字母、数字、短横线或下划线组成')
        if kind not in ('generation', 'edit') or type(line) is not int or line < 1 or not isinstance(query, str):
            raise ValueError(f'{key} 需要有效的 type、line 和 query')
        source = resolve_file(root, raw.get('source'), {'.jsonl'}).relative_to(root).as_posix()
        expected = raw.get('row_sha256', '')
        if not isinstance(expected, str) or (expected and not re.fullmatch('[a-f0-9]{64}', expected)):
            raise ValueError(f'{key} 的 row_sha256 格式无效')
        group = raw.get('group', '默认分组')
        status = raw.get('status', '')
        notes = raw.get('notes', [])
        products = raw.get('artifacts', [])
        if (not isinstance(group, str) or not isinstance(status, str) or not isinstance(notes, list)
                or not all(isinstance(note, str) for note in notes) or not isinstance(products, list)):
            raise ValueError(f'{key} 的可选字段格式有误')
        artifacts = []
        for product in products:
            if not isinstance(product, dict) or product.get('role') not in ('before', 'template', 'reference', 'after', 'output'):
                raise ValueError(f'{key} 包含未知的 PPT 产物角色')
            path = resolve_file(root, product.get('file'), {'.pptx', '.ppt'})
            slides = product.get('slides', [])
            if not isinstance(slides, list):
                raise ValueError(f'{key} 的 slides 必须是图片路径数组')
            pages = [resolve_file(root, page, IMAGE_TYPES).relative_to(root).as_posix() for page in slides]
            artifacts.append(dict(index=len(artifacts), name=path.name, size=path.stat().st_size,
                                  role=product['role'], _file=path.relative_to(root).as_posix(), _slides=pages))
        cases[key] = dict(id=key, task_type=kind, group=group, source=source, source_line=line,
                          trajectory_file=source, source_sha=expected, query=query, notes=notes,
                          status=status, artifacts=artifacts)
    return cases


def current_cases():
    return current_app.config['PPT_CASES']


def public(record):
    return dict(record, artifacts=[{key: value for key, value in artifact.items() if not key.startswith('_')}
                                   for artifact in record['artifacts']])


def get_case(key):
    try:
        return current_cases()[key]
    except KeyError:
        raise FileNotFoundError from None


def get_artifact(key, index):
    artifacts = get_case(key)['artifacts']
    if index >= len(artifacts):
        raise FileNotFoundError
    return artifacts[index]


@bp.get('/ppt')
@bp.get('/ppt/')
def page():
    return send_from_directory(current_app.root_path, 'ppt.html')


@bp.get('/api/ppt/records')
def listing():
    cases = current_cases()
    saved = annotations.all_annotations()
    q = request.args.get('q', '').casefold()
    group = request.args.get('group', '')
    task_type = request.args.get('type', '')
    source = request.args.get('source', '')
    verdict = request.args.get('verdict', '')
    available = sorted((record for record in cases.values()
                        if (not group or group == record['group'])
                        and (not task_type or task_type == record['task_type'])),
                       key=lambda record: (record['source'], record['source_line'], record['id']))
    source_counts = Counter(record['source'] for record in available)
    source_offsets = Counter()
    selected = []
    for record in available:
        name = record['source']
        source_offsets[name] += 1
        review = saved.get(record['id'], annotations.empty())
        if source and name != source or verdict and review['verdict'] != verdict:
            continue
        if q and q not in ' '.join((record['query'], name, record['source_sha'])).casefold():
            continue
        selected.append(dict(public(record), annotation=review, ppt_number=source_offsets[name],
                             ppt_total=source_counts[name]))

    start = max(0, int(request.args.get('start', '0')))
    limit = min(100, max(1, int(request.args.get('limit', '40'))))
    focus = request.args.get('focus', '')
    ppt = request.args.get('ppt')
    selection = None
    if ppt is not None:
        if not source:
            raise ValueError('请先选择来源轨迹文件')
        ordinal = int(ppt)
        selection = next((i for i, record in enumerate(selected) if record['ppt_number'] == ordinal), None)
        if selection is None:
            return jsonify(error='该 PPT 序号不在当前筛选结果中'), 404
    elif focus:
        selection = next((i for i, record in enumerate(selected) if record['id'] == focus), None)
        if selection is not None:
            move = int(request.args.get('move', '0'))
            if move not in (-1, 0, 1):
                raise ValueError('无效的导航方向')
            selection = min(len(selected) - 1, max(0, selection + move))
    if selection is not None:
        start = selection // limit * limit
    elif selected:
        start = min(start, ((len(selected) - 1) // limit) * limit)
        selection = start
    return jsonify(records=selected[start:start + limit], start=start, selection_index=selection,
                   selected_id=selected[selection]['id'] if selection is not None else None,
                   total=len(selected), count=len(cases), groups=sorted({case['group'] for case in cases.values()}),
                   sources=[dict(path=path, count=source_counts[path]) for path in sorted(source_counts)],
                   loading=False, updated=True)


@bp.post('/api/ppt/refresh')
def refresh():
    current_app.config['PPT_CASES'] = load_cases(current_app.config['DATA_DIR'])
    return jsonify(loading=False, updated=True)


@bp.get('/api/ppt/trajectory/<key>')
def trajectory(key):
    case = get_case(key)
    source = resolve_file(current_app.config['DATA_DIR'], case['source'], {'.jsonl'})
    index = get_index(source)
    index.future.result()
    if index.status()['index_error']:
        return jsonify(error='无法索引关联的轨迹文件'), 409
    position = index.position(case['source_line'] - 1)
    if position is None:
        raise FileNotFoundError
    with source.open('rb') as stream:
        stream.seek(position)
        raw = stream.readline()
    if case['source_sha'] and sha256(raw.rstrip(b'\r\n')).hexdigest() != case['source_sha']:
        return jsonify(error='关联轨迹的 SHA256 与清单不符'), 409
    try:
        return jsonify(data=json.loads(raw))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        return jsonify(error='关联轨迹行不是有效的 JSON'), 422


@bp.get('/api/ppt/artifact/<key>/<int:index>')
def download(key, index):
    artifact = get_artifact(key, index)
    path = resolve_file(current_app.config['DATA_DIR'], artifact['_file'], {'.pptx', '.ppt'})
    return send_file(path, as_attachment=True)


@bp.get('/api/ppt/preview/<key>/<int:index>')
def preview(key, index):
    pages = get_artifact(key, index)['_slides']
    if not pages:
        return jsonify(status='error', error='未配置预览图片，可以下载 PPT 原件。')
    return jsonify(status='ready', pages=list(range(1, len(pages) + 1)))


@bp.get('/api/ppt/slide/<key>/<int:index>/<int:page_number>')
def slide(key, index, page_number):
    pages = get_artifact(key, index)['_slides']
    if not 1 <= page_number <= len(pages):
        raise FileNotFoundError
    path = resolve_file(current_app.config['DATA_DIR'], pages[page_number - 1], IMAGE_TYPES)
    return send_file(path, mimetype=IMAGE_TYPES[path.suffix.lower()])


@bp.route('/api/ppt/annotation/<key>', methods=['GET', 'PUT'])
def annotation(key):
    case = get_case(key)
    if request.method == 'GET':
        return jsonify(annotation=annotations.read(key))
    if not request.is_json:
        raise ValueError('请使用 JSON 提交标注')
    origin = request.headers.get('Origin')
    if origin and origin.rstrip('/') != request.host_url.rstrip('/'):
        return jsonify(error='标注必须从当前工作台提交'), 403
    result = annotations.save(case, request.get_json())
    if result is None:
        return jsonify(error='标注已更新，请重新加载后再保存。', annotation=annotations.read(key)), 409
    return jsonify(annotation=result)
