#!/bin/sh
# #5619 Before merge line 2: the loop's, gatekeeper's and chief of staff's docs state the same rule, word for word.
set -e
for file in \
    loop/skills/engineering-loop/SKILL.md \
    gatekeeper/skills/gatekeeper/references/verbs-approvals.md \
    chief-of-staff/skills/chief-of-staff/SKILL.md; do
    grep -o "An approval is the owner's word, given for one change.*review in the branch rules\." "$file"
done | awk '{ n++; seen[$0] = 1 } END { for (r in seen) kinds++; exit !(n == 3 && kinds == 1) }'
