#!/bin/sh
set -eu
cd "$(dirname "$0")"
lean --version
lake build
for file in Theorem1.lean Corollary.lean Weaker.lean Checks.lean ExtraChecks.lean Ancestor.lean AncestorChoice.lean AncestorChecks.lean SuccessorClasses.lean RepresentativeExamples.lean; do
  echo "Checking $file"
  lake env lean -DwarningAsError=true "$file"
done
if grep -Enw 'sorry|admit|axiom|sorryAx' ./*.lean; then exit 1; fi
echo 'All ten Lean modules passed.'
