# Offline analyses for Online Resource 1

[Find a table or result](../REVIEWER_GUIDE.md) before running an analysis.

From the repository root, run the following with Python 3.12 and an empty working directory outside the repository.

    python3.12 -B posthoc/reproduce.py /path/to/zenodo-files /path/to/work

The input directory contains the original result ZIPs. The wrapper validates SHA-256 before using them. Use --part frequency, --part random or --part pairs for one group. The pairs step extracts Exp69 and needs room for more than 200,000 files. Only use trusted, verified code and data. No Lean tactics or model inference run.

- frequency reduces Exp65 fix1, Exp66 fix1, Exp67 and Exp74 fix1, then runs posthoc_stricter_frequency.py and posthoc_neural_procedure.py. The four files in archived/ are byte copies of analysis/summary.json in the corresponding archives.
- random runs random_lists_posthoc.py on Exp65 fix1. The comparison allows absolute error up to 1e-12 only for floating-point values in this output. Original reference values are preserved.
- pairs runs exp69_posthoc_classification.py and exp69_clustered_posthoc.py on Exp69 fix1. The clustered reference was regenerated from the archive during packaging.

All other reference comparisons use exact parsed JSON equality. Earlier table numbers in frozen script comments refer to earlier drafts. Use Section 4 of REPRODUCTION.md in Replication_Guide_v1.23.0.zip for the current table mapping.
