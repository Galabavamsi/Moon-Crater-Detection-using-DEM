# LU60645 reference catalog

This folder will hold the **LU60645GT** lunar crater catalog used as ground
truth for evaluation. See the main [`docs/dataset.md`](../../../docs/dataset.md)
for context.

**Not checked in** (see `.gitignore`) — download on first use via
`scripts/fetch_lu60645.sh` (to be added in Phase 1).

Expected final contents:

```
LU60645.csv         # consolidated, deduplicated catalog
LU60645.sha256      # integrity checksum
provenance.txt      # source URL + download date
```
