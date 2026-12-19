# Reproducibility release v1.23.0

Different Tactics, Same State: When Is Duplicate-State Pruning Safe in Automated Proof Search for Lean 4?

Prepared on 19 December 2026 from the v1.22.5 code snapshot. The accompanying article and Online Resource 1 remain under revision. Section S2 specifies the number of scope arguments (numScopeArgs) used in the structural key. The dataset concept DOI is 10.5281/zenodo.22110050. Use the version-specific DOI shown on the published record.

**Exp66 fix1 audit exception.** The original `audit/audit.json` records `audit_passed: false`. Of 17 checks, only `fix1_only_expected_differences` failed. The comparison of 350 rows flagged one unexpected difference at `strict_frame:67ec60342f5a68f10d74` for `aesop?`. Both nested simp calls reached the 200,000-heartbeat limit. The reported location under the earlier criterion changed from `whnf` to `isDefEq`. The lenient diagnostic changed from 300 to 303 bytes and its SHA-256 changed. Both runs recorded failure under both criteria. The primary recount and row seals passed. The original flag, comparison report and corrected execution rows are preserved. A successful checksum verification does not override this audit result.
