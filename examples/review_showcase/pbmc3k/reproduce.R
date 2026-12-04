# Rebuild the PBMC3K QC input and independent membership reference.
# Rscript --vanilla reproduce.R ARCHIVE.tar.gz OUTPUT_DIR [--seurat]
args <- commandArgs(trailingOnly = TRUE)
if (!(length(args) %in% 2:3) || (length(args) == 3 && args[3] != "--seurat")) {
  stop("Usage: Rscript --vanilla reproduce.R ARCHIVE.tar.gz OUTPUT_DIR [--seurat]")
}

main <- function(archive, output_dir, verify_seurat) {
  sha256 <- function(file) digest::digest(file = file, algo = "sha256", serialize = FALSE)
  expected <- "847d6ebd9a1ec9a768f2be7e40ca42cbfe75ebeb6d76a4c24167041699dc28b5"
  archive_hash <- sha256(archive)
  if (!identical(archive_hash, expected)) stop("Unexpected 10x archive SHA-256: ", archive_hash)
  scratch <- tempfile("pbmc3k-")
  dir.create(scratch)
  on.exit(unlink(scratch, recursive = TRUE), add = TRUE)
  rel <- "filtered_gene_bc_matrices/hg19"
  members <- file.path(rel, c("matrix.mtx", "genes.tsv", "barcodes.tsv"))
  utils::untar(archive, files = members, exdir = scratch)
  data_dir <- file.path(scratch, rel)
  matrix <- as(Matrix::readMM(file.path(data_dir, "matrix.mtx")), "CsparseMatrix")
  genes <- read.delim(file.path(data_dir, "genes.tsv"), header = FALSE,
                      colClasses = "character", quote = "", comment.char = "")
  cells <- readLines(file.path(data_dir, "barcodes.tsv"))
  stopifnot(identical(dim(matrix), c(32738L, 2700L)), nrow(genes) == nrow(matrix),
            length(cells) == ncol(matrix), !anyDuplicated(cells), all(matrix@x > 0),
            all(matrix@x == floor(matrix@x)))

  # Same feature prefilter as CreateSeuratObject(..., min.cells = 3).
  detected <- Matrix::rowSums(matrix > 0) >= 3
  matrix <- matrix[detected, , drop = FALSE]
  mt <- startsWith(genes[[2]][detected], "MT-")
  n_features <- as.integer(Matrix::colSums(matrix > 0))
  total_umi <- Matrix::colSums(matrix)
  mito_umi <- Matrix::colSums(matrix[mt, , drop = FALSE])
  stopifnot(nrow(matrix) == 13714L, sum(mt) == 13L, all(n_features >= 200L), all(total_umi > 0))
  percent <- 100 * (mito_umi / total_umi)

  # Exact integer cross-products on the sparse counts form an independent oracle.
  baseline <- n_features >= 200L & 100 * mito_umi <= 5 * total_umi
  candidate <- n_features >= 500L & 100 * mito_umi <= 10 * total_umi
  if (verify_seurat) {
    counts <- Seurat::Read10X(data.dir = data_dir)
    object <- Seurat::CreateSeuratObject(counts = counts, project = "pbmc3k", min.cells = 3, min.features = 200)
    metadata <- object[[]]
    seurat_percent <- Seurat::PercentageFeatureSet(object, pattern = "^MT-")
    stopifnot(identical(rownames(metadata), cells), all(metadata$nFeature_RNA == n_features),
              all(metadata$nCount_RNA == total_umi), max(abs(as.numeric(seurat_percent) - percent)) < 1e-12)
    message("Verified all cells against Seurat ", utils::packageVersion("Seurat"))
    # Export the independently matched Seurat metrics when available.
    n_features <- as.integer(metadata$nFeature_RNA)
    percent <- as.numeric(seurat_percent)
  }

  # Check that exact threshold decisions survive the exported decimal precision.
  # Mitochondrial percentage is in 0–100 units in every CSV row.
  formatted <- sprintf("%.10f", percent)
  stopifnot(all((as.numeric(formatted) <= 5) == (100 * mito_umi <= 5 * total_umi)),
            all((as.numeric(formatted) <= 10) == (100 * mito_umi <= 10 * total_umi)))
  order_index <- order(cells, method = "radix")
  identities <- data.frame(dataset_id = "PBMC3K", sample_id = "pbmc3k", cell_id = cells)
  metrics <- data.frame(identities, n_features = n_features, mito_pct = formatted, mito_unit = "percent")
  reference <- data.frame(identities, baseline_kept = as.integer(baseline), candidate_kept = as.integer(candidate))
  dir.create(output_dir, recursive = TRUE, showWarnings = FALSE)
  write_csv <- function(table, name) {
    path <- file.path(output_dir, name)
    # A binary connection makes LF bytes reproducible on Windows as well.
    connection <- file(path, open = "wb")
    tryCatch(write.table(table[order_index, ], connection, sep = ",", eol = "\n",
                         row.names = FALSE, quote = FALSE), finally = close(connection))
    message(name, "  ", sha256(path))
  }
  message("Archive  ", archive_hash)
  message(R.version.string, ", Matrix ", utils::packageVersion("Matrix"))
  write_csv(metrics, "qc_metrics.csv")
  write_csv(reference, "reference_membership.csv")
  message("Baseline ", sum(baseline), "; candidate ", sum(candidate), "; both ", sum(baseline & candidate),
          "; newly kept ", sum(!baseline & candidate), "; newly excluded ", sum(baseline & !candidate),
          "; excluded in both ", sum(!baseline & !candidate))
}

main(args[1], args[2], length(args) == 3)
