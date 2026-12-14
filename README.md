# PPT 轨迹与产物工作台

在同一个工作台查看用户 Query、执行轨迹和 PowerPoint 产物。编辑任务支持并排查看编辑前后版本、切换模板和参考材料，以及同步翻页。轨迹浏览器支持全文搜索、按行跳转、展开工具调用和查看原始 JSON。人工标注保存在本地 SQLite 数据库。

## 运行合成示例

需要 Python 3.10 或更新版本。

```sh
python -m pip install -r requirements.txt
python server.py
```

在浏览器打开 `http://127.0.0.1:5002/`。工作台包含一条合成编辑轨迹和一条合成生成轨迹，均可预览和下载 PPT。前端依赖由本机服务提供，安装 Python 依赖后可离线运行。服务绑定本机回环地址。

## 浏览自己的数据

```sh
python server.py --data-dir ./data --port 5002
```

`/trajectories` 可直接浏览数据目录和子目录中的 UTF-8 JSONL，每个物理行对应一条 JSON 记录。轨迹消息放在 `messages` 数组中，常见字段为 `role` 和 `content`。顶层和嵌套轨迹都可以查看。

要在 PPT 工作台关联产物，在数据目录根目录添加 `cases.json`。下面是一个最小示例。

```json
[
  {
    "id": "case-001",
    "type": "generation",
    "source": "batch/trajectories.jsonl",
    "line": 1,
    "query": "制作一份项目进度汇报 PPT。",
    "artifacts": [
      {
        "role": "output",
        "file": "decks/result.pptx",
        "slides": ["previews/result-1.png", "previews/result-2.png"]
      }
    ]
  }
]
```

- `id` 在清单中唯一，可使用字母、数字、短横线和下划线。`type` 可用 `generation` 或 `edit`。`line` 是从 1 起算的物理行号。
- `group`、`status`、`notes` 和 `row_sha256` 为可选字段。`notes` 是字符串数组。提供 `row_sha256` 时，服务按去掉行尾换行符的原始行字节核对关联。
- `artifacts` 可为空。产物支持 `.pptx` 和 `.ppt`。可选角色为 `before`、`template`、`reference`、`after` 和 `output`。
- 可用 PowerPoint 或 LibreOffice 将幻灯片导出为 PNG、JPEG 或 WebP，然后按页序填入 `slides`。省略 `slides` 时，工作台仍提供 PPT 原件下载。
- 使用相对于数据目录的 `/` 分隔路径。修改清单后，在工作台点击「刷新数据」。标注与 JSONL 索引写入 `.viewer-state/`，可用 `--state-dir` 指定其他目录。

## 校验

```sh
python -m unittest discover -s tests
```

`static/vendor/` 随附 Marked 18.4.1、DOMPurify 3.5.1、KaTeX 0.16.45 和 Highlight.js 11.11.1。各依赖的许可证随对应文件保存。
