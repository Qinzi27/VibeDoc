# VibeDoc

[简体中文](README.md) · [Try the interactive demo](https://qinzi27.github.io/VibeDoc/en/) · [Download v0.9.0](https://github.com/Qinzi27/VibeDoc/releases/tag/v0.9.0) · [Project Map guide](docs/GUIDE.md#project-map) · [Send feedback](https://github.com/Qinzi27/VibeDoc/issues/new/choose)

**An AI assistant edited a function. What else depends on it?**

VibeDoc is an open-source desktop editor for macOS and Windows. Trace dependencies across a local project, follow a Git change to its Python callers, and review a proposed edit for new import cycles before applying it.

[![A new import in billing closes an import cycle with checkout. Open the interactive example.](docs/showcase/project-map-en.png)](https://qinzi27.github.io/VibeDoc/en/)

*Diagram based on the built-in preflight example. Click it to switch between versions in your browser.*

## How does one import create a cycle?

`checkout/order.py` already imports `total` from billing. To reuse the default order quantity, a proposed edit adds this line at the top of `billing/prices.py`.

```python
from checkout.order import DEFAULT_QUANTITY
```

Now the two files import each other. The new **checkout → billing → checkout** cycle also breaks the example rule that billing must not import checkout.

Try it in the desktop release. Press `⌘4` / `Ctrl+4`, choose **Review → Preflight demo**, and select **Candidate L1** to see the import in context. The example is read-only and needs no model, account or existing proposal. [See the fixture](core/review_architecture.py#L191-L206) · [Review guide](docs/CHANGE_REVIEW.md)

## From a long document to a single row

**New in v0.9.0.** Open the [timing report](examples/content_tour/README.md) in **Blocks** (`⌘1` / `Ctrl+1`). Select **Tables** at the top to filter the outline. Select a table title to read it or a line number to inspect the source.

Choose **Explore table → Bar chart** and set **Values** to **变化 ms**. In this simulated run, indexing took 22 ms longer. Select that bar to see its row. Filter the outline to **Open**, check a task, and press `⌘S` / `Ctrl+S` to save.

[Sample CSV](examples/content_tour/timing.csv) · [Contents, tasks and CSV / TSV charts](docs/GUIDE.md#contents-and-tables) · [CLI and MCP](docs/GUIDE.md#cli-与-mcp)

## Trace a Git change

**New in v0.9.0.** Open a local repository root with `⌘O` / `Ctrl+O`. Select **Git** in the sidebar or search for `Git` with `⌘K` / `Ctrl+K`.

- In **Branches**, double rings mark merges. Compare a commit with a parent, or use **Blame** to find the commit and author for a line at HEAD.
- Choose **Git diff ↗ → Docs & tables** to review Markdown sections and paragraphs, or inspect rows, columns and cells in CSV, TSV and Markdown tables.
- **AI changes** groups review proposals by task and checks whether saved files and HEAD match each proposal. A match alone cannot establish authorship.
- In **Source control**, stage or unstage selected files. Review the entire index before committing. Configure an upstream to push or pull with fast-forward only.

Confirm Git writes in the panel. The macOS SwiftUI app also requests native confirmation. If reusing an older macOS development launcher, run `bash packaging/build_macos.sh --mode dev-launcher --shell swiftui` at the repository root and reopen `VibeDoc.app`.

[Git tools walkthrough and limits](docs/GUIDE.md#git-tools)

## Explore your own project

Open a folder with `⌘O` / `Ctrl+O`. Project Map works on unannotated code.

| Question | Where to look |
| --- | --- |
| Why are these modules connected? | Open **Project Map** with `⌘6` / `Ctrl+6`. Select an edge to see its file pairs. Drag cards to organize the graph. Layouts persist locally by project path. |
| What depends on a changed function? | In a local Git checkout, turn on **Change heatmap** to compare saved files with HEAD. Follow up to two levels of Python callers. |
| Which dependencies changed? | **Compare architecture** shows added and removed links. Open **Timeline** to compare two commits. |
| Can I keep only part of a change? | In **Git diff**, preview a partial restore. Supported files can go through a proposal with checks and manual approval. |
| Did the proposal touch protected code? | Mark sections with `@AI:LOCK` and inspect the diff in **Review**. [See the earlier editor screenshots](https://qinzi27.github.io/VibeDoc/classic.html). |

Architecture checks are advisory. They use statically resolvable local Python, JavaScript and TypeScript imports and can miss dynamic dependencies. External tools can still write files. Git comparisons omit unsaved drafts and cannot identify who made a change.

## Download or run from source

Download [**v0.9.0**](https://github.com/Qinzi27/VibeDoc/releases/tag/v0.9.0). The desktop packages bundle Python. Install Git separately for Git tools. [Release notes](docs/releases/0.9.0.md) · [SHA-256 checksums](https://github.com/Qinzi27/VibeDoc/releases/download/v0.9.0/SHA256SUMS.txt)

| Platform | Stable downloads | Install |
| --- | --- | --- |
| macOS 13+ · Apple Silicon | [DMG](https://github.com/Qinzi27/VibeDoc/releases/download/v0.9.0/VibeDoc-0.9.0-macOS-arm64.dmg) · [ZIP](https://github.com/Qinzi27/VibeDoc/releases/download/v0.9.0/VibeDoc-0.9.0-macOS-arm64.zip) | Drag VibeDoc into Applications. This build is not notarized by Apple. |
| macOS 13+ · Intel | [DMG](https://github.com/Qinzi27/VibeDoc/releases/download/v0.9.0/VibeDoc-0.9.0-macOS-x64.dmg) · [ZIP](https://github.com/Qinzi27/VibeDoc/releases/download/v0.9.0/VibeDoc-0.9.0-macOS-x64.zip) | Choose the Intel build for Intel Macs. |
| Windows 10 / 11 x64 | [Installer](https://github.com/Qinzi27/VibeDoc/releases/download/v0.9.0/VibeDoc-0.9.0-Windows-x64-setup.exe) · [Portable ZIP](https://github.com/Qinzi27/VibeDoc/releases/download/v0.9.0/VibeDoc-0.9.0-Windows-x64-portable.zip) | Run the installer or extract the entire ZIP and open `VibeDoc.exe`. |

From a checkout, run `python3 app.py` in the repository root. Python 3.12 is recommended. Run the CLI and MCP examples from that checkout. [Command-line review](docs/REVIEW_CLI.md)

## Examples and contributions

- [Python call graph](examples/review_showcase/README.md) follows a discount change through an invoice to a receipt.
- [PBMC3K quality control](examples/review_showcase/pbmc3k/README.md) compares two sets of thresholds on 2,700 cells using public metrics.
- [Tell us what you tried](https://github.com/Qinzi27/VibeDoc/issues/new?template=feedback.yml) or [contribute](CONTRIBUTING.md). Issues are public. Omit private code, credentials and local paths.
- [Shareable diagrams and a short introduction](docs/share/README.md)

Created and maintained by [Zhenyu He (@Qinzi27)](https://github.com/Qinzi27). Software is licensed under [GPL-3.0-only](LICENSE). The two derived PBMC3K tables are available under CC BY 4.0. [Data attribution](examples/review_showcase/pbmc3k/README.md)
