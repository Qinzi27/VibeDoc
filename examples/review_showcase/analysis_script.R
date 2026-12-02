# Synthetic R script fixture for verifying honest unsupported syntax checks (A10)

# @AI:LOCK compute_baseline
compute_baseline <- function(x) {
  mean(x, na.rm = TRUE)
}
# @AI:END

# @AI:EDIT summarize_counts
summarize_counts <- function(df) {
  nrow(df)
}
# @AI:END
