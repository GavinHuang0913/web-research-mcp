
## II-MCP consolidation (2026-12-18)
- [ ] II-MCP-03B: review sanitized source and reconcile GitHub history before push.
- [ ] II-REQ-001–007: general web search, single/batch fetch, PDF reader, deep research, XLSX attachment, financial research, source citation.
- [ ] II-REQ-008–013: consolidation, safe retirement, GitHub management, TODO maintenance, SSRF protection, entity/relationship capability audit.
- Retirement HOLD until equivalent functionality and dependency tests pass.
- Every requirement, decision, acceptance criterion and deployment result must be maintained in TODO.md.

## 2026-12-18 GitHub onboarding checkpoint
- II-MCP-03A/03B/03C: VERIFIED (inventory, staging, remote comparison).
- II-MCP-03D-01: VERIFIED (three private repositories).
- II-MCP-03D-02: REVIEW_READY; local secret review required before push.
- II-MCP-03D-03: PENDING; push approved source only.
- II-MCP-03E: PENDING; reconcile research-agent Phase 1 with production snapshot; preserve main.
- II-MCP-04: APPROVED; web search, fetch/batch fetch, PDF, XLSX, source citations, SSRF safeguards; capability parity before migration.
- II-MCP-05: PENDING; Open WebUI end-to-end acceptance.
- II-MCP-06: HOLD; no service retirement before parity and rollback verification.
- Maintain TODO.md for every requirement, decision, acceptance result and next action.

## II-MCP-04 — Consolidation decision (APPROVED 2026-12-18)
- Canonical repository: research-agent; preserve main and Phase 1 history.
- Web Research and Footwear Intelligence repositories are migration baselines, not long-term independent products.
- Consolidate search, fetch/batch, browser, PDF, XLSX, deep research, entity/relationship, citations, FX and security capabilities after inventory and parity tests.
- Preserve Company Intelligence, Financial-RAG and Company News authority boundaries.
- Keep 8099 as proposed unified endpoint; retire 8100/8101 only after client migration, parity, dependency checks and rollback rehearsal.
- II-MCP-03D-02 initial run blocked by whitespace; retry in isolated workspace. No production changes.
