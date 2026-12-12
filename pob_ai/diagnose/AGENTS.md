# pob_ai.diagnose

This package measures an existing character under its current PoB configuration. It reads through
the public `pob_ai.engine` and `pob_ai.validate` APIs. The caller owns the engine and all changes.

| Public function | Responsibility |
|---|---|
| `probe_sensitivity(engine)` | Compare every standard modifier with the same baseline in one `what_if` batch. Include minion modifiers for a minion main skill. |
| `detect_core_locks(engine)` | Explain which linked delivery supports, allocated keystones, tree-changing sockets, and equipped uniques merit protection. |
| `audit_build(engine, branch_limit=8, top_n=8, include_core=False)` | Measure active slots and connected passive branches. The optional core assessment reuses the same slot measurements. |
| `diagnose(engine, branch_limit=8, top_n=8)` | Combine the audits, core locks, probes, and the error/caution findings from `validate.describe` and `validate.judge`. |

`sensitivity.py` uses `validate.damage_stat` to choose the character's baseline metric. The same
metric is used for both sides of every comparison. Gains and losses are fractions. A zero baseline
or an unbounded measurement has no percentage. Report physical maximum hit separately from total
EHP. Mana sustain measures the change in mana per second left after regeneration, applicable
leech and on-hit gain, and the selected skill's spend.
PoE2 probes use the native critical hit and critical damage modifiers, Deflection and Spirit.
The slot audit tracks native charm slots and whether a replacement leaves enough Spirit reserved.

`_slots.py` compares each equipped item with its own base crafted without affixes. That base keeps
its inherent properties. Report newly missed resistance caps, attribute requirements and the mana
needed for one use of the main skill. Empty equipment, flask and active jewel slots lead the list, followed by
modelled slots whose replacement still meets those requirements. Keep refused
comparisons and partially modelled modifier lines visible. Exclude those from replacement rankings.
`locks.py` follows enabled granted skills to the passive or slot PoB identifies as their source,
including each source of on-kill explosions. Allocated passives with unmodelled lines carry a
lock with those lines as evidence. It also protects uniques granting active skills or changing which flasks apply to whom, and those whose
replacement costs at least 25% of modelled damage or EHP. The same comparison protects rares
at a 35% loss. Active tinctures are recorded with their flask slot.
If a PoE2 build references Surrounded, the same comparison also protects a slot whose replacement
raises the required enemy count, including when the configuration forces Surrounded.

`audit.py` tests each eligible branch with its dependents in a single batch, excluding starts and
branches that touch a tree-changing socket or its dependents. Divide damage and EHP loss by the
points actually refunded. The greater share sets the rank. Branches can overlap, so their values
cannot be added. A branch with unmodelled passive or jewel lines is reported separately. The batch
asks for per-case status. A branch the engine refuses to measure (`unsupported_what_if`, such as a
PoE 2 weapon-set change that needs a full tree edit) is not scored. It is listed under
`unsupported` with the engine's `reason`, and `tested` counts only the branches measured.

`tests/diagnose/` uses real ladder codes on the latest tree. The MCP import, diagnosis and
replacement lifecycle is covered by `tests/agent/test_mcp_server.py` over stdio.
