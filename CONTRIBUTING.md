# 参与 VibeDoc · Contributing to VibeDoc

欢迎用中文或英文参与。第一次打开 VibeDoc 时，你点了哪里？在哪一步犹豫了？说清这一点就能帮我们改进产品，无需写代码。

Contributions in English and Chinese are welcome. Tell us where you clicked first or what made you hesitate. You can help without writing code.

## 从一个问题开始 · Try one task

**哪一行让订单和计价两个模块开始相互依赖？**

**Which line makes checkout and billing depend on each other?**

- [网页演示 · Web demo](https://qinzi27.github.io/VibeDoc/) — 打开即可体验，无需安装。 Try the example in your browser.
- [桌面预览版 · Desktop preview](https://github.com/Qinzi27/VibeDoc/releases/tag/v0.9.0-preview.20) — 按 `⌘4` 或 `Ctrl+4` 打开「变更审查」，选择「预检示例」，点击「候选稿 L1」。 Press `⌘4` or `Ctrl+4` to open **Review**, then choose **Preflight demo → Candidate L1**.

<details>
<summary>核对答案 · Check your answer</summary>

订单模块本来就从计价模块导入 `total`。候选稿在 `billing/prices.py` 第 1 行加入 `from checkout.order import DEFAULT_QUANTITY`，让计价模块也依赖订单模块。这个[只读示例](core/review_architecture.py)展示的是静态导入关系，单凭这条提示无法断定程序会崩溃。

Checkout already imports `total` from billing. Line 1 of the proposed `billing/prices.py` imports `DEFAULT_QUANTITY` from `checkout.order`, closing the cycle. The [read-only example](core/review_architecture.py) shows a static import cycle. Whether it causes a runtime error depends on how the code runs.

</details>

## 分享反馈 · Share feedback

| 你想告诉我们什么？ · What would you like to share? | 入口 · Link |
| --- | --- |
| 第一次用，某个步骤很有帮助或不容易理解。 A step helped or confused you. | [试用反馈 · First impressions](https://github.com/Qinzi27/VibeDoc/issues/new?template=feedback.yml) |
| 操作结果与预期不符。 Something behaved unexpectedly. | [报告问题 · Bug report](https://github.com/Qinzi27/VibeDoc/issues/new?template=bug.yml) |
| 你有更好的做法、措辞或使用场景。 You have a suggestion for a workflow, label or translation. | [改进建议 · Suggest an improvement](https://github.com/Qinzi27/VibeDoc/issues/new?template=idea.yml) |

提交反馈需要登录 GitHub。内容公开可见，建议使用内置示例。贴图或引用报错前，请遮住本地路径、姓名、密钥和未公开数据。

GitHub requires sign-in to post an issue. Posts are public. Use built-in examples where possible and redact personal paths, names, credentials and private data from screenshots and errors.

## 修改文档或代码 · Work on docs or code

修改文档时，可以直接从 GitHub 的铅笔图标开始，预览排版并检查链接。修改代码时，先从自己的 Fork 新建分支。以下命令在仓库根目录运行，使用 Python 3.12 和 Git。Windows 如使用 Python Launcher，可将 `python3` 换成 `py -3.12`。

For a docs edit, use GitHub’s pencil button, preview your changes and check the links. For code, work on a branch in your fork. Run the commands below from the repository root with Python 3.12 and Git. On Windows with the Python launcher, replace `python3` with `py -3.12`.

启动本地服务后，在浏览器打开 `http://127.0.0.1:8765`。按 `Ctrl+C` 停止服务。

Start the local server, open `http://127.0.0.1:8765` in a browser and press `Ctrl+C` in the terminal to stop it.

```sh
python3 app.py --no-window
```

以下命令分别运行架构预检测试和完整测试。前端测试使用 macOS 上的 JavaScriptCore 或 Node.js。可参考[持续集成配置](.github/workflows/build-release.yml)。

The first command runs the preflight tests. The second runs the full suite. Frontend tests use JavaScriptCore on macOS or Node.js. See the [CI workflow](.github/workflows/build-release.yml) for the test environment.

```sh
python3 -m unittest discover -s tests -p "test_review_architecture*.py" -v
python3 -m unittest discover -s tests -v
```

提交到 `master` 的拉取请求（PR）中，说明改进了谁的哪一步操作、如何验证，以及还有哪些平台未经测试。若新功能需要随桌面应用分发的文件，请检查[打包清单](packaging/app-files.txt)。

Open a pull request against `master`. Describe the task your change improves, how you verified it and any platforms you could not test. If you added files the desktop app needs at runtime, check the [packaging manifest](packaging/app-files.txt).
