# VibeDoc

[简体中文](README.md) · [Browse 11 screenshots](https://qinzi27.github.io/VibeDoc/en/) · [Try the demo](https://qinzi27.github.io/VibeDoc/en/#demo) · [Download v0.9.0](https://github.com/Qinzi27/VibeDoc/releases/tag/v0.9.0) · [User guide](docs/GUIDE.md) · [Send feedback](https://github.com/Qinzi27/VibeDoc/issues/new/choose)

VibeDoc is an open-source desktop editor for macOS and Windows. Review AI edits locally, trace calls across a project, and follow Git changes down to a paragraph or table cell.

## Why does one report say +7 ms and another +22 ms?

Open `timing.csv` in **Git → Git diff → Docs & tables**. On the Index row, the baseline stays at 40 ms. The committed measurement was 47 ms and the latest run took 62 ms. The difference between runs is **62 − 47 = 15 ms**.

[![Git compares timing.csv by step. The Index measurement changes from 47 to 62 ms and its delta from 7 to 22 ms.](docs/showcase/v090/git-table.jpg)](docs/showcase/v090/git-table.jpg)

*All 11 screenshots show VibeDoc v0.9.0 running in Chinese with Atlas, a temporary Git repository with fictional contributors and sample measurements. Select any image for the full-size view.*

## Trace a line and check what will be committed

Open a repository root with `⌘O` / `Ctrl+O`. Select **Git** in the sidebar or search for `Git` with `⌘K` / `Ctrl+K`.

| **Branch graph** | **Blame** |
| --- | --- |
| [![In the Atlas graph, merge commit 067c5a30 connects two parent commits.](docs/showcase/v090/git-graph.jpg)](docs/showcase/v090/git-graph.jpg) | [![Line 13 of README.md is attributed to 乔安 in commit 99cce0b0.](docs/showcase/v090/git-blame.jpg)](docs/showcase/v090/git-blame.jpg) |
| Select the double ring to compare a merge with either parent. | Line 13 at HEAD still reads 47 − 40 = **+7 ms**. Select it to see the author and commit. |

| **Source control** | **AI changes** |
| --- | --- |
| [![README.md is selected in the working tree. Only timing.csv appears in the index.](docs/showcase/v090/git-control.jpg)](docs/showcase/v090/git-control.jpg) | [![Two review proposals with affected functions, line ranges and comparisons against disk and HEAD.](docs/showcase/v090/git-tasks.jpg)](docs/showcase/v090/git-tasks.jpg) |
| The checkbox selects `README.md` for staging. Only `timing.csv` is staged. A commit includes the entire index. | The saved `metrics.py` matches the proposal. HEAD matches the original. A content match alone cannot establish authorship. |

Configure an upstream to push or pull with fast-forward only. Confirm writes in the panel. The macOS SwiftUI app also asks for native confirmation. [Git tools guide](docs/GUIDE.md#git-tools) · [Explore screenshots](https://qinzi27.github.io/VibeDoc/en/#git-graph)

## Compare Markdown paragraphs and table cells

| **Sections and paragraphs** | **Tables in Markdown** |
| --- | --- |
| [![Side-by-side text highlights the change to the timing method.](docs/showcase/v090/git-docs.jpg)](docs/showcase/v090/git-docs.jpg) | [![Matching rows by step shows the new Index value of 62 ms next to the old 47 ms.](docs/showcase/v090/git-mdtable.jpg)](docs/showcase/v090/git-mdtable.jpg) |
| The revised report explains how each step was timed. It takes the median of three runs. | Six cells changed across three rows. The CSV also tracks notes, bringing its total to nine changed cells. |

## Navigate a document and chart a table

Try the [bundled timing report](examples/content_tour/README.md) in **Blocks** (`⌘1` / `Ctrl+1`).

| **Contents and outline** | **Task filter** |
| --- | --- |
| [![The section strip and outline show headings, tables, tasks and code blocks.](docs/showcase/v090/doc-outline.jpg)](docs/showcase/v090/doc-outline.jpg) | [![Two open tasks in the outline alongside the four-item checklist.](docs/showcase/v090/doc-tasks.jpg)](docs/showcase/v090/doc-tasks.jpg) |
| Select a heading to jump to the text or a line number to inspect the Markdown source. | Filter to open tasks. Check one in the outline or document, then save with `⌘S` / `Ctrl+S`. |

| **CSV and TSV explorer** | **Bar chart** |
| --- | --- |
| [![Index appears first in the CSV sorted by descending time delta.](docs/showcase/v090/doc-explore.jpg)](docs/showcase/v090/doc-explore.jpg) | [![Parsing takes 30 ms less and indexing 22 ms more. Rendering is unchanged and export has no data.](docs/showcase/v090/doc-chart.jpg)](docs/showcase/v090/doc-chart.jpg) |
| Search across pages or sort a numeric column. Here the largest increase comes first. | Choose **Explore table → Bar chart** and set **Values** to **变化 ms**. Indexing took **62 − 40 = 22 ms** longer. Parsing saved **120 − 90 = 30 ms**. |

[Sample CSV](examples/content_tour/timing.csv) · [Contents and tables](docs/GUIDE.md#contents-and-tables) · [View the chart](https://qinzi27.github.io/VibeDoc/en/#doc-chart) · [CLI and MCP](docs/GUIDE.md#cli-与-mcp)

## How does one import create a cycle?

[![A new import in billing closes an import cycle with checkout. Open the interactive example.](docs/showcase/project-map-en.png)](https://qinzi27.github.io/VibeDoc/en/#demo)

*Diagram based on the built-in preflight example. Click it to switch between versions in your browser.*

`checkout/order.py` already imports `total` from billing. To reuse the default order quantity, a proposed edit adds this line at the top of `billing/prices.py`.

```python
from checkout.order import DEFAULT_QUANTITY
```

Now the two files import each other. The new **checkout → billing → checkout** cycle also breaks the example rule that billing must not import checkout.

Try it in the desktop release. Press `⌘4` / `Ctrl+4`, choose **Review → Preflight demo**, and select **Candidate L1** to see the import in context. The example is read-only and needs no model, account or existing proposal. [See the fixture](core/review_architecture.py#L191-L206) · [Review guide](docs/CHANGE_REVIEW.md)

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
