# PBMC3K 单细胞 QC 审查 · PBMC3K barcode review

这个示例比较同一份单细胞表达数据上的两套筛选条件。打开变更审查中的 PBMC3K 示例，检查哪些 barcode 改变了去留，以及哪个阈值解释了这一变化。阈值用于演示审查流程，是否适合具体研究由分析者判断。

Review both directions of membership change on one public PBMC sample. Every row uses the key `(PBMC3K, pbmc3k, cell_id)`, with the original 10x barcode retained as `cell_id`. Missing values are errors. Both comparisons include equality.

| 筛选 / Filter | 最少检测特征 / Min features | 线粒体 UMI 上限 / Max mitochondrial UMI % | 保留细胞 / Kept |
| --- | ---: | ---: | ---: |
| 基线 / Baseline | 200 | 5 | 2,643 |
| 候选 / Candidate | 500 | 10 | 2,481 |

两者都保留 2,456 个细胞，新保留 25 个，新排除 187 个，两者都排除 32 个，合计 2,700 个。新保留的 `AAAGATCTGGGCAA-1` 检测到 551 个特征，线粒体占比约 5.94%。新排除的 `AAAGAGACGGACTT-1` 检测到 457 个特征，占比约 2.35%。

The candidate admits 25 barcodes by raising the mitochondrial percentage limit, and loses 187 by raising the minimum feature count. The net change is 25 − 187 = −162. The complete independent reference, including all unchanged cells, is in `reference_membership.csv`. A value of 1 means kept, and 0 means excluded.

## 指标来源 · Source and calculations

数据来自 10x Genomics 的 **3k PBMCs from a Healthy Donor**。源文件是 Cell Ranger 1.1.0 的 hg19 过滤表达矩阵，有 32,738 个特征和 2,700 个细胞。参照 Seurat 教程的对象初始化，仅保留至少在 3 个细胞中检测到的基因。13,714 个特征进入计算，包括 13 个名字以 `MT-` 开头的基因。全部 2,700 个细胞仍有至少 200 个检出特征。两组筛选条件均为本示例的审查策略。[10x 数据集](https://www.10xgenomics.com/datasets/3-k-pbm-cs-from-a-healthy-donor-1-standard-1-1-0) · [Seurat PBMC3K 教程](https://satijalab.org/seurat/articles/pbmc3k_tutorial)

The case was built with R 4.6.1, Matrix 1.7.5, digest 0.6.39 and Seurat 6.0.1. Seurat supplied `nFeature_RNA` and `PercentageFeatureSet(pattern = "^MT-")`. An independent R/Matrix implementation recomputed feature counts, total UMI counts and mitochondrial percentages for every barcode. For a cell with total UMI count T and mitochondrial UMI count M, the export records 100 × M / T to ten decimal places. The R reference uses the exact integer comparison 100 × M ≤ threshold × T. The script checks that writing the decimal values preserves both thresholds' decisions. VibeDoc reads the percentage units from the CSV and uses the two settings in the proposal to compute its preview.

| 文件 / File | 内容 / Contents |
| --- | --- |
| `qc_config.json` | Baseline policy. The candidate changes `min_features` and `max_mito_pct`. |
| `qc_metrics.csv` | Seurat-derived metrics for all barcodes. Both the config and every input row declare `percent`. |
| `reference_membership.csv` | Independent R results. Each barcode has its original and proposed 0/1 membership. |
| `reproduce.R` | Rebuild both CSVs from the checksum-pinned 10x archive. The optional Seurat run validates all exported cells. |

## 复算 · Reproduce

在安装 Matrix 和 digest 的 R 环境中，从此目录运行以下命令。如已安装 Seurat，可在最后一条 Rscript 命令末尾加上 `--seurat`，直接核对其元数据和线粒体占比，再导出两份 CSV。桌面版直接读取随附的指标，交互预览期间无需安装 R。

The downloaded matrix and rebuilt CSVs are written to a temporary directory. The default mode uses R/Matrix. Adding `--seurat` exports the independently checked Seurat metrics. Both modes produced identical files in the verified environment.

```sh
workdir=$(mktemp -d)
curl -fL -o "$workdir/pbmc3k.tar.gz" https://cf.10xgenomics.com/samples/cell-exp/1.1.0/pbmc3k/pbmc3k_filtered_gene_bc_matrices.tar.gz
Rscript --vanilla reproduce.R "$workdir/pbmc3k.tar.gz" "$workdir/derived"
cmp qc_metrics.csv "$workdir/derived/qc_metrics.csv"
cmp reference_membership.csv "$workdir/derived/reference_membership.csv"
```

| 文件 / File | SHA-256 |
| --- | --- |
| 10x filtered matrix archive | `847d6ebd9a1ec9a768f2be7e40ca42cbfe75ebeb6d76a4c24167041699dc28b5` |
| `qc_metrics.csv` | `1d64a4aa907461ef1df6f439766772796f067a176ba03413f41b04e00f3d80a3` |
| `reference_membership.csv` | `ef5c942eb3e965156d3ed4e6fb3f9445b54c7996a983fd7c813e736a755cb9e9` |

**Dataset attribution.** 10x Genomics, *3k PBMCs from a Healthy Donor*, processed with Cell Ranger 1.1.0. The original dataset and the two derived CSVs in this directory are available under CC BY 4.0. VibeDoc selected the features, computed the QC metrics and generated the two membership labels described above. [Dataset](https://www.10xgenomics.com/datasets/3-k-pbm-cs-from-a-healthy-donor-1-standard-1-1-0) · [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/)
