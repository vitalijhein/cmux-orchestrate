# orch export -- tct
through event ordinal 2409 at 2026-07-16T14:38:57.652734Z

## 2026-07-10-plan000
title: Engine redesign program authority (plans 001-009)
state: in-stage (epoch 0)
events: 333
edge: 2026-07-10-plan001 -[spawned-from]-> 2026-07-10-plan000
edge: 2026-07-10-plan002 -[spawned-from]-> 2026-07-10-plan000
edge: 2026-07-10-plan003 -[spawned-from]-> 2026-07-10-plan000
edge: 2026-07-10-plan004 -[spawned-from]-> 2026-07-10-plan000
edge: 2026-07-10-plan005 -[spawned-from]-> 2026-07-10-plan000
edge: 2026-07-10-plan006 -[spawned-from]-> 2026-07-10-plan000
edge: 2026-07-10-plan007 -[spawned-from]-> 2026-07-10-plan000
edge: 2026-07-10-plan008 -[spawned-from]-> 2026-07-10-plan000
edge: 2026-07-10-plan009 -[spawned-from]-> 2026-07-10-plan000

## 2026-07-10-plan001
title: Plan 001: Incremental Liquidity and Selection Kernel Redesign - Plan
state: in-stage (epoch 0)
events: 16
edge: 2026-07-10-plan001 -[soft-ordering]-> 2026-07-10-plan005
edge: 2026-07-10-plan001 -[soft-ordering]-> 2026-07-10-plan006
edge: 2026-07-10-plan001 -[soft-ordering]-> 2026-07-10-plan006-u10
edge: 2026-07-10-plan001 -[soft-ordering]-> 2026-07-10-plan006-u14
edge: 2026-07-10-plan001 -[soft-ordering]-> 2026-07-10-plan007
edge: 2026-07-10-plan001 -[soft-ordering]-> 2026-07-10-plan007-u13
edge: 2026-07-10-plan001 -[soft-ordering]-> 2026-07-10-plan007-u15
edge: 2026-07-10-plan001 -[soft-ordering]-> 2026-07-10-plan008
edge: 2026-07-10-plan001 -[spawned-from]-> 2026-07-10-plan000
edge: 2026-07-10-plan001-u1 -[spawned-from]-> 2026-07-10-plan001
edge: 2026-07-10-plan001-u10 -[spawned-from]-> 2026-07-10-plan001
edge: 2026-07-10-plan001-u11 -[spawned-from]-> 2026-07-10-plan001
edge: 2026-07-10-plan001-u12 -[spawned-from]-> 2026-07-10-plan001
edge: 2026-07-10-plan001-u2 -[spawned-from]-> 2026-07-10-plan001
edge: 2026-07-10-plan001-u3 -[spawned-from]-> 2026-07-10-plan001
edge: 2026-07-10-plan001-u4 -[spawned-from]-> 2026-07-10-plan001
edge: 2026-07-10-plan001-u5 -[spawned-from]-> 2026-07-10-plan001
edge: 2026-07-10-plan001-u6 -[spawned-from]-> 2026-07-10-plan001
edge: 2026-07-10-plan001-u7 -[spawned-from]-> 2026-07-10-plan001
edge: 2026-07-10-plan001-u8 -[spawned-from]-> 2026-07-10-plan001
edge: 2026-07-10-plan001-u9 -[spawned-from]-> 2026-07-10-plan001

## 2026-07-10-plan001-u1
title: P1-U1: Pin semantic and scaling contracts
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan001-u1 -[hard-blocker]-> 2026-07-10-plan001-u2
edge: 2026-07-10-plan001-u1 -[spawned-from]-> 2026-07-10-plan001

## 2026-07-10-plan001-u10
title: P1-U10: Delete the superseded liquidity facade and enforce the size gate
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan001-u11 -[hard-blocker]-> 2026-07-10-plan001-u10
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan001-u10
edge: 2026-07-10-plan009 -[soft-ordering]-> 2026-07-10-plan001-u10
edge: 2026-07-10-plan001-u10 -[spawned-from]-> 2026-07-10-plan001

## 2026-07-10-plan001-u11
title: P1-U11: Reconcile inherited selection work and retire only consumer-zero internals
state: in-stage (epoch 0)
events: 7
edge: 2026-07-10-plan001-u11 -[hard-blocker]-> 2026-07-10-plan001-u10
edge: 2026-07-10-plan001-u11 -[hard-blocker]-> 2026-07-10-plan006-u17
edge: 2026-07-10-plan001-u9 -[hard-blocker]-> 2026-07-10-plan001-u11
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan001-u11
edge: 2026-07-10-plan006 -[soft-ordering]-> 2026-07-10-plan001-u11
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan001-u11
edge: 2026-07-10-plan001-u11 -[spawned-from]-> 2026-07-10-plan001

## 2026-07-10-plan001-u12
title: P1-U12: Remove provably dead consumer and result-carrier surfaces
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan001-u12 -[hard-blocker]-> 2026-07-10-plan001-u4
edge: 2026-07-10-plan001-u3 -[hard-blocker]-> 2026-07-10-plan001-u12
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan001-u12
edge: 2026-07-10-plan001-u12 -[spawned-from]-> 2026-07-10-plan001

## 2026-07-10-plan001-u2
title: P1-U2: Remove provably dead liquidity surfaces
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan001-u1 -[hard-blocker]-> 2026-07-10-plan001-u2
edge: 2026-07-10-plan001-u2 -[hard-blocker]-> 2026-07-10-plan001-u3
edge: 2026-07-10-plan001-u2 -[spawned-from]-> 2026-07-10-plan001

## 2026-07-10-plan001-u3
title: P1-U3: Remove provably dead selection and pipeline surfaces
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan001-u2 -[hard-blocker]-> 2026-07-10-plan001-u3
edge: 2026-07-10-plan001-u3 -[hard-blocker]-> 2026-07-10-plan001-u12
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan001-u3
edge: 2026-07-10-plan001-u3 -[spawned-from]-> 2026-07-10-plan001

## 2026-07-10-plan001-u4
title: P1-U4: Build the canonical liquidity state and fresh fold
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan001-u12 -[hard-blocker]-> 2026-07-10-plan001-u4
edge: 2026-07-10-plan001-u4 -[hard-blocker]-> 2026-07-10-plan001-u5
edge: 2026-07-10-plan001-u4 -[spawned-from]-> 2026-07-10-plan001

## 2026-07-10-plan001-u5
title: P1-U5: Derive all liquidity projections and events from one view
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan001-u4 -[hard-blocker]-> 2026-07-10-plan001-u5
edge: 2026-07-10-plan001-u5 -[hard-blocker]-> 2026-07-10-plan001-u6
edge: 2026-07-10-plan001-u5 -[hard-blocker]-> 2026-07-10-plan006-u8
edge: 2026-07-10-plan001-u5 -[hard-blocker]-> 2026-07-10-plan007-u9
edge: 2026-07-10-plan001-u5 -[spawned-from]-> 2026-07-10-plan001

## 2026-07-10-plan001-u6
title: P1-U6: Migrate read-side liquidity consumers
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan001-u5 -[hard-blocker]-> 2026-07-10-plan001-u6
edge: 2026-07-10-plan001-u6 -[hard-blocker]-> 2026-07-10-plan001-u7
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan001-u6
edge: 2026-07-10-plan001-u6 -[spawned-from]-> 2026-07-10-plan001

## 2026-07-10-plan001-u7
title: P1-U7: Extract typed selection evidence and ordered policy
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan001-u6 -[hard-blocker]-> 2026-07-10-plan001-u7
edge: 2026-07-10-plan001-u7 -[hard-blocker]-> 2026-07-10-plan001-u8
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan001-u7
edge: 2026-07-10-plan001-u7 -[spawned-from]-> 2026-07-10-plan001

## 2026-07-10-plan001-u8
title: P1-U8: Persist candidate evidence and decisions by entity delta
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan001-u7 -[hard-blocker]-> 2026-07-10-plan001-u8
edge: 2026-07-10-plan001-u8 -[hard-blocker]-> 2026-07-10-plan001-u9
edge: 2026-07-10-plan001-u8 -[spawned-from]-> 2026-07-10-plan001

## 2026-07-10-plan001-u9
title: P1-U9: Publish the liquidity prepared-transition participant
state: in-stage (epoch 0)
events: 6
edge: 2026-07-10-plan001-u8 -[hard-blocker]-> 2026-07-10-plan001-u9
edge: 2026-07-10-plan001-u9 -[hard-blocker]-> 2026-07-10-plan001-u11
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan001-u9
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan001-u9
edge: 2026-07-10-plan001-u9 -[spawned-from]-> 2026-07-10-plan001

## 2026-07-10-plan002
title: Plan 002: Supply Demand State and View Redesign
state: in-stage (epoch 0)
events: 16
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan001-u11
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan001-u12
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan001-u3
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan001-u6
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan001-u7
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan001-u9
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan005
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan007
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan007-u13
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan007-u15
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan008
edge: 2026-07-10-plan002 -[spawned-from]-> 2026-07-10-plan000
edge: 2026-07-10-plan002-u1 -[spawned-from]-> 2026-07-10-plan002
edge: 2026-07-10-plan002-u10 -[spawned-from]-> 2026-07-10-plan002
edge: 2026-07-10-plan002-u11 -[spawned-from]-> 2026-07-10-plan002
edge: 2026-07-10-plan002-u12 -[spawned-from]-> 2026-07-10-plan002
edge: 2026-07-10-plan002-u13 -[spawned-from]-> 2026-07-10-plan002
edge: 2026-07-10-plan002-u14 -[spawned-from]-> 2026-07-10-plan002
edge: 2026-07-10-plan002-u15 -[spawned-from]-> 2026-07-10-plan002
edge: 2026-07-10-plan002-u16 -[spawned-from]-> 2026-07-10-plan002
edge: 2026-07-10-plan002-u17 -[spawned-from]-> 2026-07-10-plan002
edge: 2026-07-10-plan002-u2 -[spawned-from]-> 2026-07-10-plan002
edge: 2026-07-10-plan002-u3 -[spawned-from]-> 2026-07-10-plan002
edge: 2026-07-10-plan002-u4 -[spawned-from]-> 2026-07-10-plan002
edge: 2026-07-10-plan002-u5 -[spawned-from]-> 2026-07-10-plan002
edge: 2026-07-10-plan002-u6 -[spawned-from]-> 2026-07-10-plan002
edge: 2026-07-10-plan002-u7 -[spawned-from]-> 2026-07-10-plan002
edge: 2026-07-10-plan002-u8 -[spawned-from]-> 2026-07-10-plan002
edge: 2026-07-10-plan002-u9 -[spawned-from]-> 2026-07-10-plan002

## 2026-07-10-plan002-u1
title: P2-U1: Step-0 cleanup of primary large files
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan002-u1 -[hard-blocker]-> 2026-07-10-plan002-u2
edge: 2026-07-10-plan002-u3 -[hard-blocker]-> 2026-07-10-plan002-u1
edge: 2026-07-10-plan002-u1 -[spawned-from]-> 2026-07-10-plan002

## 2026-07-10-plan002-u10
title: P2-U10: S/D prepared-transition participant and producer-seed fold
state: transferred (epoch 0)
events: 7
edge: 2026-07-10-plan002-u10 -[hard-blocker]-> 2026-07-10-plan002-u11
edge: 2026-07-10-plan002-u10 -[hard-blocker]-> 2026-07-10-plan006-u14
edge: 2026-07-10-plan002-u9 -[hard-blocker]-> 2026-07-10-plan002-u10
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan002-u10
edge: 2026-07-10-plan002-u10 -[spawned-from]-> 2026-07-10-plan002

## 2026-07-10-plan002-u11
title: P2-U11: Selection delta consumption
state: in-stage (epoch 0)
events: 13
edge: 2026-07-10-plan002-u10 -[hard-blocker]-> 2026-07-10-plan002-u11
edge: 2026-07-10-plan002-u11 -[hard-blocker]-> 2026-07-10-plan002-u12
edge: 2026-07-10-plan002-u11 -[hard-blocker]-> 2026-07-10-plan006-u10
edge: 2026-07-10-plan006 -[soft-ordering]-> 2026-07-10-plan002-u11
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan002-u11
edge: 2026-07-10-plan002-u11 -[spawned-from]-> 2026-07-10-plan002

## 2026-07-10-plan002-u12
title: P2-U12: Scanner, context, liquidity, and path adapters
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan002-u11 -[hard-blocker]-> 2026-07-10-plan002-u12
edge: 2026-07-10-plan002-u12 -[hard-blocker]-> 2026-07-10-plan002-u14
edge: 2026-07-10-plan002-u12 -[spawned-from]-> 2026-07-10-plan002

## 2026-07-10-plan002-u13
title: P2-U13: Public surface, CLI compatibility, and final deletion gate
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan002-u14 -[hard-blocker]-> 2026-07-10-plan002-u13
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan002-u13
edge: 2026-07-10-plan009 -[soft-ordering]-> 2026-07-10-plan002-u13
edge: 2026-07-10-plan002-u13 -[spawned-from]-> 2026-07-10-plan002

## 2026-07-10-plan002-u14
title: P2-U14: Range and entry adapters
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan002-u12 -[hard-blocker]-> 2026-07-10-plan002-u14
edge: 2026-07-10-plan002-u14 -[hard-blocker]-> 2026-07-10-plan002-u13
edge: 2026-07-10-plan002-u14 -[spawned-from]-> 2026-07-10-plan002

## 2026-07-10-plan002-u15
title: P2-U15: Step-0 cleanup of composition and selection files
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan002-u15 -[hard-blocker]-> 2026-07-10-plan002-u16
edge: 2026-07-10-plan002-u2 -[hard-blocker]-> 2026-07-10-plan002-u15
edge: 2026-07-10-plan002-u15 -[spawned-from]-> 2026-07-10-plan002

## 2026-07-10-plan002-u16
title: P2-U16: Step-0 cleanup of large consumer files
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan002-u15 -[hard-blocker]-> 2026-07-10-plan002-u16
edge: 2026-07-10-plan002-u16 -[hard-blocker]-> 2026-07-10-plan002-u17
edge: 2026-07-10-plan002-u16 -[spawned-from]-> 2026-07-10-plan002

## 2026-07-10-plan002-u17
title: P2-U17: Step-0 cleanup of large range files
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan002-u16 -[hard-blocker]-> 2026-07-10-plan002-u17
edge: 2026-07-10-plan002-u17 -[hard-blocker]-> 2026-07-10-plan002-u4
edge: 2026-07-10-plan002-u17 -[spawned-from]-> 2026-07-10-plan002

## 2026-07-10-plan002-u2
title: P2-U2: Step-0 cleanup of remaining large files and exports
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan002-u1 -[hard-blocker]-> 2026-07-10-plan002-u2
edge: 2026-07-10-plan002-u2 -[hard-blocker]-> 2026-07-10-plan002-u15
edge: 2026-07-10-plan002-u2 -[spawned-from]-> 2026-07-10-plan002

## 2026-07-10-plan002-u3
title: P2-U3: Behavioral characterization matrix
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan002-u3 -[hard-blocker]-> 2026-07-10-plan002-u1
edge: 2026-07-10-plan002-u3 -[spawned-from]-> 2026-07-10-plan002

## 2026-07-10-plan002-u4
title: P2-U4: Canonical state and immutable view
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan002-u17 -[hard-blocker]-> 2026-07-10-plan002-u4
edge: 2026-07-10-plan002-u4 -[hard-blocker]-> 2026-07-10-plan002-u5
edge: 2026-07-10-plan002-u4 -[spawned-from]-> 2026-07-10-plan002

## 2026-07-10-plan002-u5
title: P2-U5: Detection, mitigation, and refinement reducers
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan002-u4 -[hard-blocker]-> 2026-07-10-plan002-u5
edge: 2026-07-10-plan002-u5 -[hard-blocker]-> 2026-07-10-plan002-u6
edge: 2026-07-10-plan009-u3 -[hard-blocker]-> 2026-07-10-plan002-u5
edge: 2026-07-10-plan002-u5 -[spawned-from]-> 2026-07-10-plan002

## 2026-07-10-plan002-u6
title: P2-U6: Entity-delta curation and consolidation
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan002-u5 -[hard-blocker]-> 2026-07-10-plan002-u6
edge: 2026-07-10-plan002-u6 -[hard-blocker]-> 2026-07-10-plan002-u7
edge: 2026-07-10-plan002-u6 -[spawned-from]-> 2026-07-10-plan002

## 2026-07-10-plan002-u7
title: P2-U7: Unified retention and explicit live references
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan002-u6 -[hard-blocker]-> 2026-07-10-plan002-u7
edge: 2026-07-10-plan002-u7 -[hard-blocker]-> 2026-07-10-plan002-u8
edge: 2026-07-10-plan002-u7 -[spawned-from]-> 2026-07-10-plan002

## 2026-07-10-plan002-u8
title: P2-U8: Immutable decision view
state: merged (epoch 0)
events: 9
edge: 2026-07-10-plan002-u7 -[hard-blocker]-> 2026-07-10-plan002-u8
edge: 2026-07-10-plan002-u8 -[hard-blocker]-> 2026-07-10-plan002-u9
edge: 2026-07-10-plan002-u8 -[hard-blocker]-> 2026-07-10-plan005-u8
edge: 2026-07-10-plan002-u8 -[spawned-from]-> 2026-07-10-plan002

## 2026-07-10-plan002-u9
title: P2-U9: Targets, nested evidence, and path friction
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan002-u8 -[hard-blocker]-> 2026-07-10-plan002-u9
edge: 2026-07-10-plan002-u9 -[hard-blocker]-> 2026-07-10-plan002-u10
edge: 2026-07-10-plan002-u9 -[hard-blocker]-> 2026-07-10-plan006-u8
edge: 2026-07-10-plan002-u9 -[hard-blocker]-> 2026-07-10-plan007-u9
edge: 2026-07-10-plan002-u9 -[spawned-from]-> 2026-07-10-plan002

## 2026-07-10-plan003
title: Plan 003: Market Structure State and View Redesign - Plan
state: in-stage (epoch 0)
events: 15
edge: 2026-07-10-plan003 -[soft-ordering]-> 2026-07-10-plan005
edge: 2026-07-10-plan003 -[soft-ordering]-> 2026-07-10-plan006-u10
edge: 2026-07-10-plan003 -[soft-ordering]-> 2026-07-10-plan007
edge: 2026-07-10-plan003 -[soft-ordering]-> 2026-07-10-plan007-u13
edge: 2026-07-10-plan003 -[soft-ordering]-> 2026-07-10-plan007-u15
edge: 2026-07-10-plan003 -[soft-ordering]-> 2026-07-10-plan008
edge: 2026-07-10-plan003 -[spawned-from]-> 2026-07-10-plan000
edge: 2026-07-10-plan003-u1 -[spawned-from]-> 2026-07-10-plan003
edge: 2026-07-10-plan003-u10 -[spawned-from]-> 2026-07-10-plan003
edge: 2026-07-10-plan003-u11 -[spawned-from]-> 2026-07-10-plan003
edge: 2026-07-10-plan003-u12 -[spawned-from]-> 2026-07-10-plan003
edge: 2026-07-10-plan003-u13 -[spawned-from]-> 2026-07-10-plan003
edge: 2026-07-10-plan003-u14 -[spawned-from]-> 2026-07-10-plan003
edge: 2026-07-10-plan003-u15 -[spawned-from]-> 2026-07-10-plan003
edge: 2026-07-10-plan003-u16 -[spawned-from]-> 2026-07-10-plan003
edge: 2026-07-10-plan003-u2 -[spawned-from]-> 2026-07-10-plan003
edge: 2026-07-10-plan003-u3 -[spawned-from]-> 2026-07-10-plan003
edge: 2026-07-10-plan003-u4 -[spawned-from]-> 2026-07-10-plan003
edge: 2026-07-10-plan003-u5 -[spawned-from]-> 2026-07-10-plan003
edge: 2026-07-10-plan003-u6 -[spawned-from]-> 2026-07-10-plan003
edge: 2026-07-10-plan003-u7 -[spawned-from]-> 2026-07-10-plan003
edge: 2026-07-10-plan003-u8 -[spawned-from]-> 2026-07-10-plan003
edge: 2026-07-10-plan003-u9 -[spawned-from]-> 2026-07-10-plan003

## 2026-07-10-plan003-u1
title: P3-U1: Behavioral characterization matrix
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan003-u1 -[hard-blocker]-> 2026-07-10-plan003-u2
edge: 2026-07-10-plan003-u1 -[spawned-from]-> 2026-07-10-plan003

## 2026-07-10-plan003-u10
title: P3-U10: Cross-timeframe evidence and L123 projections
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan003-u10 -[hard-blocker]-> 2026-07-10-plan003-u11
edge: 2026-07-10-plan003-u9 -[hard-blocker]-> 2026-07-10-plan003-u10
edge: 2026-07-10-plan003-u10 -[spawned-from]-> 2026-07-10-plan003

## 2026-07-10-plan003-u11
title: P3-U11: Stable identity and registry retirement
state: backlog (epoch 0)
events: 9
edge: 2026-07-10-plan003-u10 -[hard-blocker]-> 2026-07-10-plan003-u11
edge: 2026-07-10-plan003-u11 -[hard-blocker]-> 2026-07-10-plan003-u12
edge: 2026-07-10-plan003-u11 -[hard-blocker]-> 2026-07-10-plan006-u8
edge: 2026-07-10-plan003-u11 -[hard-blocker]-> 2026-07-10-plan007-u8
edge: 2026-07-10-plan003-u11 -[hard-blocker]-> 2026-07-10-plan008-u9
edge: 2026-07-10-plan009-u3 -[hard-blocker]-> 2026-07-10-plan003-u11
edge: 2026-07-10-plan003-u11 -[spawned-from]-> 2026-07-10-plan003

## 2026-07-10-plan003-u12
title: P3-U12: Publish the structural prepared-transition participant
state: transferred (epoch 0)
events: 8
edge: 2026-07-10-plan003-u11 -[hard-blocker]-> 2026-07-10-plan003-u12
edge: 2026-07-10-plan003-u12 -[hard-blocker]-> 2026-07-10-plan006-u14
edge: 2026-07-10-plan008-u13 -[hard-blocker]-> 2026-07-10-plan003-u12
edge: 2026-07-10-plan008-u9 -[hard-blocker]-> 2026-07-10-plan003-u12
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan003-u12
edge: 2026-07-10-plan003-u12 -[spawned-from]-> 2026-07-10-plan003

## 2026-07-10-plan003-u13
title: P3-U13: Structural recovery-seed contract
state: transferred (epoch 0)
events: 6
edge: 2026-07-10-plan003-u13 -[hard-blocker]-> 2026-07-10-plan003-u14
edge: 2026-07-10-plan008-u14 -[hard-blocker]-> 2026-07-10-plan003-u13
edge: 2026-07-10-plan008-u15 -[hard-blocker]-> 2026-07-10-plan003-u13
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan003-u13
edge: 2026-07-10-plan003-u13 -[spawned-from]-> 2026-07-10-plan003

## 2026-07-10-plan003-u14
title: P3-U14: Replay and incremental-flag retirement
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan003-u13 -[hard-blocker]-> 2026-07-10-plan003-u14
edge: 2026-07-10-plan003-u14 -[hard-blocker]-> 2026-07-10-plan003-u15
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan003-u14
edge: 2026-07-10-plan003-u14 -[spawned-from]-> 2026-07-10-plan003

## 2026-07-10-plan003-u15
title: P3-U15: Public surface and consumer compatibility
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan003-u14 -[hard-blocker]-> 2026-07-10-plan003-u15
edge: 2026-07-10-plan003-u15 -[hard-blocker]-> 2026-07-10-plan003-u16
edge: 2026-07-10-plan003-u15 -[spawned-from]-> 2026-07-10-plan003

## 2026-07-10-plan003-u16
title: P3-U16: Import contracts, documentation, and final deletion gate
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan003-u15 -[hard-blocker]-> 2026-07-10-plan003-u16
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan003-u16
edge: 2026-07-10-plan009 -[soft-ordering]-> 2026-07-10-plan003-u16
edge: 2026-07-10-plan003-u16 -[spawned-from]-> 2026-07-10-plan003

## 2026-07-10-plan003-u2
title: P3-U2: Step-0 cleanup of primary structural files
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan003-u1 -[hard-blocker]-> 2026-07-10-plan003-u2
edge: 2026-07-10-plan003-u2 -[hard-blocker]-> 2026-07-10-plan003-u3
edge: 2026-07-10-plan003-u2 -[spawned-from]-> 2026-07-10-plan003

## 2026-07-10-plan003-u3
title: P3-U3: Step-0 cleanup of remaining large structural files
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan003-u2 -[hard-blocker]-> 2026-07-10-plan003-u3
edge: 2026-07-10-plan003-u3 -[hard-blocker]-> 2026-07-10-plan003-u4
edge: 2026-07-10-plan003-u3 -[spawned-from]-> 2026-07-10-plan003

## 2026-07-10-plan003-u4
title: P3-U4: Step-0 cleanup of composition and restore files
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan003-u3 -[hard-blocker]-> 2026-07-10-plan003-u4
edge: 2026-07-10-plan003-u4 -[hard-blocker]-> 2026-07-10-plan003-u5
edge: 2026-07-10-plan003-u4 -[spawned-from]-> 2026-07-10-plan003

## 2026-07-10-plan003-u5
title: P3-U5: Canonical state, immutable view, and fresh fold
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan003-u4 -[hard-blocker]-> 2026-07-10-plan003-u5
edge: 2026-07-10-plan003-u5 -[hard-blocker]-> 2026-07-10-plan003-u6
edge: 2026-07-10-plan003-u5 -[spawned-from]-> 2026-07-10-plan003

## 2026-07-10-plan003-u6
title: P3-U6: Candle and raw-pivot transition reducer
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan003-u5 -[hard-blocker]-> 2026-07-10-plan003-u6
edge: 2026-07-10-plan003-u6 -[hard-blocker]-> 2026-07-10-plan003-u7
edge: 2026-07-10-plan003-u6 -[spawned-from]-> 2026-07-10-plan003

## 2026-07-10-plan003-u7
title: P3-U7: Confirmation and refinement transition reducer
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan003-u6 -[hard-blocker]-> 2026-07-10-plan003-u7
edge: 2026-07-10-plan003-u7 -[hard-blocker]-> 2026-07-10-plan003-u8
edge: 2026-07-10-plan003-u7 -[spawned-from]-> 2026-07-10-plan003

## 2026-07-10-plan003-u8
title: P3-U8: Derived roles, trends, transitions, and orderflow
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan003-u7 -[hard-blocker]-> 2026-07-10-plan003-u8
edge: 2026-07-10-plan003-u8 -[hard-blocker]-> 2026-07-10-plan003-u9
edge: 2026-07-10-plan003-u8 -[spawned-from]-> 2026-07-10-plan003

## 2026-07-10-plan003-u9
title: P3-U9: Unified BOS, SFP, and quality transitions
state: merged (epoch 0)
events: 9
edge: 2026-07-10-plan003-u8 -[hard-blocker]-> 2026-07-10-plan003-u9
edge: 2026-07-10-plan003-u9 -[hard-blocker]-> 2026-07-10-plan003-u10
edge: 2026-07-10-plan003-u9 -[hard-blocker]-> 2026-07-10-plan005-u7
edge: 2026-07-10-plan003-u9 -[spawned-from]-> 2026-07-10-plan003

## 2026-07-10-plan004
title: Plan 004: Range State and View Redesign
state: in-stage (epoch 0)
events: 16
edge: 2026-07-10-plan004 -[soft-ordering]-> 2026-07-10-plan005
edge: 2026-07-10-plan004 -[soft-ordering]-> 2026-07-10-plan006-u10
edge: 2026-07-10-plan004 -[soft-ordering]-> 2026-07-10-plan007
edge: 2026-07-10-plan004 -[soft-ordering]-> 2026-07-10-plan007-u13
edge: 2026-07-10-plan004 -[soft-ordering]-> 2026-07-10-plan007-u15
edge: 2026-07-10-plan004 -[soft-ordering]-> 2026-07-10-plan008
edge: 2026-07-10-plan004 -[spawned-from]-> 2026-07-10-plan000
edge: 2026-07-10-plan004-u1 -[spawned-from]-> 2026-07-10-plan004
edge: 2026-07-10-plan004-u10 -[spawned-from]-> 2026-07-10-plan004
edge: 2026-07-10-plan004-u11 -[spawned-from]-> 2026-07-10-plan004
edge: 2026-07-10-plan004-u12 -[spawned-from]-> 2026-07-10-plan004
edge: 2026-07-10-plan004-u13 -[spawned-from]-> 2026-07-10-plan004
edge: 2026-07-10-plan004-u14 -[spawned-from]-> 2026-07-10-plan004
edge: 2026-07-10-plan004-u15 -[spawned-from]-> 2026-07-10-plan004
edge: 2026-07-10-plan004-u16 -[spawned-from]-> 2026-07-10-plan004
edge: 2026-07-10-plan004-u17 -[spawned-from]-> 2026-07-10-plan004
edge: 2026-07-10-plan004-u18 -[spawned-from]-> 2026-07-10-plan004
edge: 2026-07-10-plan004-u2 -[spawned-from]-> 2026-07-10-plan004
edge: 2026-07-10-plan004-u3 -[spawned-from]-> 2026-07-10-plan004
edge: 2026-07-10-plan004-u4 -[spawned-from]-> 2026-07-10-plan004
edge: 2026-07-10-plan004-u5 -[spawned-from]-> 2026-07-10-plan004
edge: 2026-07-10-plan004-u6 -[spawned-from]-> 2026-07-10-plan004
edge: 2026-07-10-plan004-u7 -[spawned-from]-> 2026-07-10-plan004
edge: 2026-07-10-plan004-u8 -[spawned-from]-> 2026-07-10-plan004
edge: 2026-07-10-plan004-u9 -[spawned-from]-> 2026-07-10-plan004

## 2026-07-10-plan004-u1
title: P4-U1: Behavioral characterization matrix
state: merged (epoch 0)
events: 11
edge: 2026-07-10-plan004-u1 -[hard-blocker]-> 2026-07-10-plan004-u2
edge: 2026-07-10-plan004-u1 -[hard-blocker]-> 2026-07-10-plan004-u3
edge: 2026-07-10-plan004-u1 -[hard-blocker]-> 2026-07-10-plan004-u4
edge: 2026-07-10-plan004-u1 -[hard-blocker]-> 2026-07-10-plan004-u5
edge: 2026-07-10-plan004-u1 -[spawned-from]-> 2026-07-10-plan004

## 2026-07-10-plan004-u10
title: P4-U10: Quality, post-expansion, and bounded ports
state: merged (epoch 0)
events: 9
edge: 2026-07-10-plan004-u10 -[hard-blocker]-> 2026-07-10-plan004-u11
edge: 2026-07-10-plan004-u10 -[hard-blocker]-> 2026-07-10-plan008-u9
edge: 2026-07-10-plan004-u9 -[hard-blocker]-> 2026-07-10-plan004-u10
edge: 2026-07-10-plan004-u10 -[spawned-from]-> 2026-07-10-plan004

## 2026-07-10-plan004-u11
title: P4-U11: Event-driven Tap3/BOS windows
state: merged (epoch 0)
events: 16
edge: 2026-07-10-plan004-u10 -[hard-blocker]-> 2026-07-10-plan004-u11
edge: 2026-07-10-plan004-u11 -[hard-blocker]-> 2026-07-10-plan004-u12
edge: 2026-07-10-plan004-u11 -[hard-blocker]-> 2026-07-10-plan008-u9
edge: 2026-07-10-plan004-u11 -[spawned-from]-> 2026-07-10-plan004

## 2026-07-10-plan004-u12
title: P4-U12: Created-edge and geometry facts
state: merged (epoch 0)
events: 24
edge: 2026-07-10-plan004-u11 -[hard-blocker]-> 2026-07-10-plan004-u12
edge: 2026-07-10-plan004-u12 -[hard-blocker]-> 2026-07-10-plan004-u13
edge: 2026-07-10-plan004-u12 -[hard-blocker]-> 2026-07-10-plan005-u7
edge: 2026-07-10-plan004-u12 -[hard-blocker]-> 2026-07-10-plan005-u9
edge: 2026-07-10-plan004-u12 -[hard-blocker]-> 2026-07-10-plan006-u8
edge: 2026-07-10-plan004-u12 -[hard-blocker]-> 2026-07-10-plan007-u9
edge: 2026-07-10-plan004-u12 -[hard-blocker]-> 2026-07-10-plan008-u9
edge: 2026-07-10-plan004-u12 -[spawned-from]-> 2026-07-10-plan004

## 2026-07-10-plan004-u13
title: P4-U13: Entry-opportunity ownership correction (Shared M1/Extended ownership correction)
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan004-u12 -[hard-blocker]-> 2026-07-10-plan004-u13
edge: 2026-07-10-plan004-u13 -[hard-blocker]-> 2026-07-10-plan004-u14
edge: 2026-07-10-plan005-u23 -[hard-blocker]-> 2026-07-10-plan004-u13
edge: 2026-07-10-plan005-u9 -[hard-blocker]-> 2026-07-10-plan004-u13
edge: 2026-07-10-plan004-u13 -[spawned-from]-> 2026-07-10-plan004

## 2026-07-10-plan004-u14
title: P4-U14: Publish waiting-extension and created-geometry range facts
state: merged (epoch 0)
events: 9
edge: 2026-07-10-plan004-u13 -[hard-blocker]-> 2026-07-10-plan004-u14
edge: 2026-07-10-plan004-u14 -[hard-blocker]-> 2026-07-10-plan004-u15
edge: 2026-07-10-plan004-u14 -[hard-blocker]-> 2026-07-10-plan005-u10
edge: 2026-07-10-plan004-u14 -[spawned-from]-> 2026-07-10-plan004

## 2026-07-10-plan004-u15
title: P4-U15: Publish the range prepared-transition participant (Range prepared transition and seed fold)
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan004-u14 -[hard-blocker]-> 2026-07-10-plan004-u15
edge: 2026-07-10-plan004-u15 -[hard-blocker]-> 2026-07-10-plan004-u16
edge: 2026-07-10-plan004-u15 -[hard-blocker]-> 2026-07-10-plan006-u14
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan004-u15
edge: 2026-07-10-plan004-u15 -[spawned-from]-> 2026-07-10-plan004

## 2026-07-10-plan004-u16
title: P4-U16: Range recovery-seed contract and conditional codec retirement
state: merged (epoch 0)
events: 14
edge: 2026-07-10-plan004-u15 -[hard-blocker]-> 2026-07-10-plan004-u16
edge: 2026-07-10-plan004-u16 -[hard-blocker]-> 2026-07-10-plan004-u17
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan004-u16
edge: 2026-07-10-plan004-u16 -[spawned-from]-> 2026-07-10-plan004

## 2026-07-10-plan004-u17
title: P4-U17: Public API and consumer compatibility
state: merged (epoch 0)
events: 12
edge: 2026-07-10-plan004-u16 -[hard-blocker]-> 2026-07-10-plan004-u17
edge: 2026-07-10-plan004-u17 -[hard-blocker]-> 2026-07-10-plan004-u18
edge: 2026-07-10-plan004-u17 -[spawned-from]-> 2026-07-10-plan004

## 2026-07-10-plan004-u18
title: P4-U18: Stage-H final deletion and program handoff (Import contracts, documentation, and final deletion gate)
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan004-u17 -[hard-blocker]-> 2026-07-10-plan004-u18
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan004-u18
edge: 2026-07-10-plan009 -[soft-ordering]-> 2026-07-10-plan004-u18
edge: 2026-07-10-plan004-u18 -[spawned-from]-> 2026-07-10-plan004

## 2026-07-10-plan004-u2
title: P4-U2: Step-0 cleanup of core range files
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan004-u1 -[hard-blocker]-> 2026-07-10-plan004-u2
edge: 2026-07-10-plan004-u2 -[hard-blocker]-> 2026-07-10-plan004-u6
edge: 2026-07-10-plan004-u2 -[spawned-from]-> 2026-07-10-plan004

## 2026-07-10-plan004-u3
title: P4-U3: Step-0 cleanup of large fact/opportunity files
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan004-u1 -[hard-blocker]-> 2026-07-10-plan004-u3
edge: 2026-07-10-plan004-u3 -[hard-blocker]-> 2026-07-10-plan004-u6
edge: 2026-07-10-plan004-u3 -[spawned-from]-> 2026-07-10-plan004

## 2026-07-10-plan004-u4
title: P4-U4: Step-0 cleanup of composition files
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan004-u1 -[hard-blocker]-> 2026-07-10-plan004-u4
edge: 2026-07-10-plan004-u4 -[hard-blocker]-> 2026-07-10-plan004-u6
edge: 2026-07-10-plan004-u4 -[spawned-from]-> 2026-07-10-plan004

## 2026-07-10-plan004-u5
title: P4-U5: Step-0 cleanup of entry/config registries
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan004-u1 -[hard-blocker]-> 2026-07-10-plan004-u5
edge: 2026-07-10-plan004-u5 -[hard-blocker]-> 2026-07-10-plan004-u6
edge: 2026-07-10-plan004-u5 -[spawned-from]-> 2026-07-10-plan004

## 2026-07-10-plan004-u6
title: P4-U6: Canonical state, immutable view, delta, and fresh fold
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan004-u2 -[hard-blocker]-> 2026-07-10-plan004-u6
edge: 2026-07-10-plan004-u3 -[hard-blocker]-> 2026-07-10-plan004-u6
edge: 2026-07-10-plan004-u4 -[hard-blocker]-> 2026-07-10-plan004-u6
edge: 2026-07-10-plan004-u5 -[hard-blocker]-> 2026-07-10-plan004-u6
edge: 2026-07-10-plan004-u6 -[hard-blocker]-> 2026-07-10-plan004-u7
edge: 2026-07-10-plan004-u6 -[hard-blocker]-> 2026-07-10-plan006-u7
edge: 2026-07-10-plan004-u6 -[hard-blocker]-> 2026-07-10-plan008-u9
edge: 2026-07-10-plan009-u3 -[hard-blocker]-> 2026-07-10-plan004-u6
edge: 2026-07-10-plan004-u6 -[spawned-from]-> 2026-07-10-plan004

## 2026-07-10-plan004-u7
title: P4-U7: Anchor and deviation transition reducer
state: merged (epoch 0)
events: 9
edge: 2026-07-10-plan004-u6 -[hard-blocker]-> 2026-07-10-plan004-u7
edge: 2026-07-10-plan004-u7 -[hard-blocker]-> 2026-07-10-plan004-u8
edge: 2026-07-10-plan004-u7 -[hard-blocker]-> 2026-07-10-plan008-u9
edge: 2026-07-10-plan004-u7 -[spawned-from]-> 2026-07-10-plan004

## 2026-07-10-plan004-u8
title: P4-U8: Classification and historic lifecycle
state: merged (epoch 0)
events: 9
edge: 2026-07-10-plan004-u7 -[hard-blocker]-> 2026-07-10-plan004-u8
edge: 2026-07-10-plan004-u8 -[hard-blocker]-> 2026-07-10-plan004-u9
edge: 2026-07-10-plan004-u8 -[hard-blocker]-> 2026-07-10-plan008-u9
edge: 2026-07-10-plan004-u8 -[spawned-from]-> 2026-07-10-plan004

## 2026-07-10-plan004-u9
title: P4-U9: Cross-timeframe validity and facts
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan004-u8 -[hard-blocker]-> 2026-07-10-plan004-u9
edge: 2026-07-10-plan004-u9 -[hard-blocker]-> 2026-07-10-plan004-u10
edge: 2026-07-10-plan004-u9 -[hard-blocker]-> 2026-07-10-plan007-u9
edge: 2026-07-10-plan004-u9 -[hard-blocker]-> 2026-07-10-plan008-u9
edge: 2026-07-10-plan004-u9 -[spawned-from]-> 2026-07-10-plan004

## 2026-07-10-plan005
title: Plan 005: Entry Opportunity State and Lifecycle Redesign - Plan
state: backlog (epoch 0)
events: 14
edge: 2026-07-10-plan001 -[soft-ordering]-> 2026-07-10-plan005
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan005
edge: 2026-07-10-plan003 -[soft-ordering]-> 2026-07-10-plan005
edge: 2026-07-10-plan004 -[soft-ordering]-> 2026-07-10-plan005
edge: 2026-07-10-plan005 -[soft-ordering]-> 2026-07-10-plan006-u10
edge: 2026-07-10-plan005 -[soft-ordering]-> 2026-07-10-plan006-u18f
edge: 2026-07-10-plan005 -[soft-ordering]-> 2026-07-10-plan006-u18g
edge: 2026-07-10-plan005 -[soft-ordering]-> 2026-07-10-plan006-u19
edge: 2026-07-10-plan005 -[soft-ordering]-> 2026-07-10-plan008
edge: 2026-07-10-plan005 -[spawned-from]-> 2026-07-10-plan000
edge: 2026-07-10-plan005-u1 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u10 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u11 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u12 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u13 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u14 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u15 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u16 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u17 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u18 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u19 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u2 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u20 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u21 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u22 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u23 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u3 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u4 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u5 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u6 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u7 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u8 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u9 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u1
title: P5-U1: Behavioral characterization matrix
state: merged (epoch 0)
events: 11
edge: 2026-07-10-plan005-u1 -[hard-blocker]-> 2026-07-10-plan005-u2
edge: 2026-07-10-plan005-u1 -[hard-blocker]-> 2026-07-10-plan005-u20
edge: 2026-07-10-plan005-u1 -[hard-blocker]-> 2026-07-10-plan005-u3
edge: 2026-07-10-plan005-u1 -[hard-blocker]-> 2026-07-10-plan005-u4
edge: 2026-07-10-plan005-u1 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u10
title: P5-U10: Waiting-Tap3 and created geometry handoff
state: merged (epoch 0)
events: 9
edge: 2026-07-10-plan004-u14 -[hard-blocker]-> 2026-07-10-plan005-u10
edge: 2026-07-10-plan005-u10 -[hard-blocker]-> 2026-07-10-plan005-u11
edge: 2026-07-10-plan005-u9 -[hard-blocker]-> 2026-07-10-plan005-u10
edge: 2026-07-10-plan005-u10 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u11
title: P5-U11: Re-entry and rung opportunities
state: merged (epoch 0)
events: 11
edge: 2026-07-10-plan005-u10 -[hard-blocker]-> 2026-07-10-plan005-u11
edge: 2026-07-10-plan005-u11 -[hard-blocker]-> 2026-07-10-plan005-u12
edge: 2026-07-10-plan005-u11 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u12
title: P5-U12: Continuation-proof opportunities
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan005-u11 -[hard-blocker]-> 2026-07-10-plan005-u12
edge: 2026-07-10-plan005-u12 -[hard-blocker]-> 2026-07-10-plan005-u13
edge: 2026-07-10-plan005-u12 -[hard-blocker]-> 2026-07-10-plan006-u13
edge: 2026-07-10-plan005-u12 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u13
title: P5-U13: Selection decision boundary
state: merged (epoch 0)
events: 12
edge: 2026-07-10-plan005-u12 -[hard-blocker]-> 2026-07-10-plan005-u13
edge: 2026-07-10-plan005-u13 -[hard-blocker]-> 2026-07-10-plan005-u14
edge: 2026-07-10-plan005-u13 -[hard-blocker]-> 2026-07-10-plan006-u13
edge: 2026-07-10-plan005-u13 -[hard-blocker]-> 2026-07-10-plan007-u24
edge: 2026-07-10-plan006-u12 -[hard-blocker]-> 2026-07-10-plan005-u13
edge: 2026-07-10-plan005-u13 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u14
title: P5-U14: Publish the causal entry transition participant
state: merged (epoch 0)
events: 13
edge: 2026-07-10-plan005-u13 -[hard-blocker]-> 2026-07-10-plan005-u14
edge: 2026-07-10-plan005-u14 -[hard-blocker]-> 2026-07-10-plan005-u15
edge: 2026-07-10-plan005-u14 -[hard-blocker]-> 2026-07-10-plan006-u14
edge: 2026-07-10-plan005-u14 -[hard-blocker]-> 2026-07-10-plan007-u16
edge: 2026-07-10-plan005-u14 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u15
title: P5-U15: Restore and registry convergence
state: merged (epoch 0)
events: 16
edge: 2026-07-10-plan005-u14 -[hard-blocker]-> 2026-07-10-plan005-u15
edge: 2026-07-10-plan005-u15 -[hard-blocker]-> 2026-07-10-plan005-u16
edge: 2026-07-10-plan005-u15 -[hard-blocker]-> 2026-07-10-plan005-u22
edge: 2026-07-10-plan006-u14 -[hard-blocker]-> 2026-07-10-plan005-u15
edge: 2026-07-10-plan008-u16 -[hard-blocker]-> 2026-07-10-plan005-u15
edge: 2026-07-10-plan005-u15 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u16
title: P5-U16: Direct-call convergence and scanner handoff
state: merged (epoch 0)
events: 12
edge: 2026-07-10-plan005-u15 -[hard-blocker]-> 2026-07-10-plan005-u16
edge: 2026-07-10-plan005-u16 -[hard-blocker]-> 2026-07-10-plan005-u17
edge: 2026-07-10-plan005-u16 -[hard-blocker]-> 2026-07-10-plan005-u22
edge: 2026-07-10-plan005-u16 -[hard-blocker]-> 2026-07-10-plan006-u17
edge: 2026-07-10-plan008-u17 -[hard-blocker]-> 2026-07-10-plan005-u16
edge: 2026-07-10-plan005-u16 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u17
title: P5-U17: Replay and evidence consumers
state: merged (epoch 0)
events: 15
edge: 2026-07-10-plan005-u16 -[hard-blocker]-> 2026-07-10-plan005-u17
edge: 2026-07-10-plan005-u17 -[hard-blocker]-> 2026-07-10-plan005-u18
edge: 2026-07-10-plan005-u20 -[hard-blocker]-> 2026-07-10-plan005-u17
edge: 2026-07-10-plan005-u17 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u18
title: P5-U18: Live, persistence, and public adapters
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan005-u17 -[hard-blocker]-> 2026-07-10-plan005-u18
edge: 2026-07-10-plan005-u18 -[hard-blocker]-> 2026-07-10-plan005-u21
edge: 2026-07-10-plan005-u18 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u19
title: P5-U19: Import contracts, concepts, and final deletion gate
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan005-u21 -[hard-blocker]-> 2026-07-10-plan005-u19
edge: 2026-07-10-plan005-u19 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u2
title: P5-U2: Step-0 cleanup of entry files
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan005-u1 -[hard-blocker]-> 2026-07-10-plan005-u2
edge: 2026-07-10-plan005-u2 -[hard-blocker]-> 2026-07-10-plan005-u5
edge: 2026-07-10-plan005-u2 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u20
title: P5-U20: Step-0 cleanup of large downstream consumers
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan005-u1 -[hard-blocker]-> 2026-07-10-plan005-u20
edge: 2026-07-10-plan005-u20 -[hard-blocker]-> 2026-07-10-plan005-u17
edge: 2026-07-10-plan005-u20 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u21
title: P5-U21: Delete superseded entry implementation
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan005-u18 -[hard-blocker]-> 2026-07-10-plan005-u21
edge: 2026-07-10-plan005-u21 -[hard-blocker]-> 2026-07-10-plan005-u19
edge: 2026-07-10-plan005-u21 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u22
title: P5-U22: Batch entry-state convergence
state: superseded (epoch 0)
events: 5
edge: 2026-07-10-plan005-u15 -[hard-blocker]-> 2026-07-10-plan005-u22
edge: 2026-07-10-plan005-u16 -[hard-blocker]-> 2026-07-10-plan005-u22
edge: 2026-07-10-plan006-u15 -[hard-blocker]-> 2026-07-10-plan005-u22
edge: 2026-07-10-plan005-u22 -[spawned-from]-> 2026-07-10-plan005
edge: 2026-07-10-plan005-u22 -[superseded-by]-> 2026-07-10-plan008-u16

## 2026-07-10-plan005-u23
title: P5-U23: Step-0 cleanup of the newly grown entry core
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan005-u23 -[hard-blocker]-> 2026-07-10-plan004-u13
edge: 2026-07-10-plan005-u23 -[hard-blocker]-> 2026-07-10-plan005-u9
edge: 2026-07-10-plan005-u8 -[hard-blocker]-> 2026-07-10-plan005-u23
edge: 2026-07-10-plan005-u23 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u3
title: P5-U3: Step-0 cleanup of composition and selection files
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan005-u1 -[hard-blocker]-> 2026-07-10-plan005-u3
edge: 2026-07-10-plan005-u3 -[hard-blocker]-> 2026-07-10-plan005-u5
edge: 2026-07-10-plan005-u3 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u4
title: P5-U4: Step-0 cleanup of inbound and driver files
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan005-u1 -[hard-blocker]-> 2026-07-10-plan005-u4
edge: 2026-07-10-plan005-u4 -[hard-blocker]-> 2026-07-10-plan005-u5
edge: 2026-07-10-plan005-u4 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u5
title: P5-U5: Canonical state, immutable view, and delta
state: merged (epoch 0)
events: 9
edge: 2026-07-10-plan005-u2 -[hard-blocker]-> 2026-07-10-plan005-u5
edge: 2026-07-10-plan005-u3 -[hard-blocker]-> 2026-07-10-plan005-u5
edge: 2026-07-10-plan005-u4 -[hard-blocker]-> 2026-07-10-plan005-u5
edge: 2026-07-10-plan005-u5 -[hard-blocker]-> 2026-07-10-plan005-u6
edge: 2026-07-10-plan005-u5 -[hard-blocker]-> 2026-07-10-plan006-u7
edge: 2026-07-10-plan005-u5 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u6
title: P5-U6: Unified lifecycle reducer
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan005-u5 -[hard-blocker]-> 2026-07-10-plan005-u6
edge: 2026-07-10-plan005-u6 -[hard-blocker]-> 2026-07-10-plan005-u7
edge: 2026-07-10-plan005-u6 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u7
title: P5-U7: BOS opportunity construction
state: merged (epoch 0)
events: 9
edge: 2026-07-10-plan003-u9 -[hard-blocker]-> 2026-07-10-plan005-u7
edge: 2026-07-10-plan004-u12 -[hard-blocker]-> 2026-07-10-plan005-u7
edge: 2026-07-10-plan005-u6 -[hard-blocker]-> 2026-07-10-plan005-u7
edge: 2026-07-10-plan005-u7 -[hard-blocker]-> 2026-07-10-plan005-u8
edge: 2026-07-10-plan005-u7 -[hard-blocker]-> 2026-07-10-plan007-u14
edge: 2026-07-10-plan005-u7 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u8
title: P5-U8: S/D-backed and created-POI opportunities
state: merged (epoch 0)
events: 9
edge: 2026-07-10-plan002-u8 -[hard-blocker]-> 2026-07-10-plan005-u8
edge: 2026-07-10-plan005-u7 -[hard-blocker]-> 2026-07-10-plan005-u8
edge: 2026-07-10-plan005-u8 -[hard-blocker]-> 2026-07-10-plan005-u23
edge: 2026-07-10-plan005-u8 -[hard-blocker]-> 2026-07-10-plan006-u8
edge: 2026-07-10-plan005-u8 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan005-u9
title: P5-U9: M1 and Extended ownership correction
state: merged (epoch 0)
events: 9
edge: 2026-07-10-plan004-u12 -[hard-blocker]-> 2026-07-10-plan005-u9
edge: 2026-07-10-plan005-u23 -[hard-blocker]-> 2026-07-10-plan005-u9
edge: 2026-07-10-plan005-u9 -[hard-blocker]-> 2026-07-10-plan004-u13
edge: 2026-07-10-plan005-u9 -[hard-blocker]-> 2026-07-10-plan005-u10
edge: 2026-07-10-plan005-u9 -[spawned-from]-> 2026-07-10-plan005

## 2026-07-10-plan006
title: Plan 006: Selection Decision Engine Major Simplification
state: backlog (epoch 0)
events: 42
edge: 2026-07-10-plan001 -[soft-ordering]-> 2026-07-10-plan006
edge: 2026-07-10-plan006 -[soft-ordering]-> 2026-07-10-plan001-u11
edge: 2026-07-10-plan006 -[soft-ordering]-> 2026-07-10-plan002-u11
edge: 2026-07-10-plan006 -[soft-ordering]-> 2026-07-10-plan008
edge: 2026-07-10-plan006 -[soft-ordering]-> 2026-07-10-plan009-u13
edge: 2026-07-10-plan006 -[soft-ordering]-> 2026-07-10-plan009-u15
edge: 2026-07-10-plan006 -[spawned-from]-> 2026-07-10-plan000
edge: 2026-07-10-plan006-u1 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u10 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u10c -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u11 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u12 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u13 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u14 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u15 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u16 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u17 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u18 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u18a -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u18b -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u18c -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u18d -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u18e -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u18f -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u18g -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u18h -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u19 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u2 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u20 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u21 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u3 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u4 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u5 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u5a -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u5b -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u5c -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u6 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u7 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u8 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u9 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u1
title: P6-U1: Characterize Decisions Before Structure Changes
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan006-u1 -[hard-blocker]-> 2026-07-10-plan006-u2
edge: 2026-07-10-plan006-u1 -[hard-blocker]-> 2026-07-10-plan006-u5
edge: 2026-07-10-plan006-u1 -[hard-blocker]-> 2026-07-10-plan006-u6
edge: 2026-07-10-plan006-u1 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u10
title: P6-U10: Persist Evidence/Decisions and Apply Entity Deltas
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan002-u11 -[hard-blocker]-> 2026-07-10-plan006-u10
edge: 2026-07-10-plan006-u10 -[hard-blocker]-> 2026-07-10-plan006-u10c
edge: 2026-07-10-plan006-u9 -[hard-blocker]-> 2026-07-10-plan006-u10
edge: 2026-07-10-plan001 -[soft-ordering]-> 2026-07-10-plan006-u10
edge: 2026-07-10-plan003 -[soft-ordering]-> 2026-07-10-plan006-u10
edge: 2026-07-10-plan004 -[soft-ordering]-> 2026-07-10-plan006-u10
edge: 2026-07-10-plan005 -[soft-ordering]-> 2026-07-10-plan006-u10
edge: 2026-07-10-plan006-u10 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u10c
title: P6-U10C: Step-0 Cleanup of the Newly Grown Selection Core
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan006-u10 -[hard-blocker]-> 2026-07-10-plan006-u10c
edge: 2026-07-10-plan006-u10c -[hard-blocker]-> 2026-07-10-plan006-u11
edge: 2026-07-10-plan006-u10c -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u11
title: P6-U11: Consolidate Path, WOFF, Context, and Sizing Evidence
state: merged (epoch 0)
events: 9
edge: 2026-07-10-plan006-u10c -[hard-blocker]-> 2026-07-10-plan006-u11
edge: 2026-07-10-plan006-u11 -[hard-blocker]-> 2026-07-10-plan006-u12
edge: 2026-07-10-plan006-u11 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u12
title: P6-U12: Fresh Fold, Corrections, Sequence Gaps, and Recovery
state: in-stage (epoch 0)
events: 9
edge: 2026-07-10-plan006-u11 -[hard-blocker]-> 2026-07-10-plan006-u12
edge: 2026-07-10-plan006-u12 -[hard-blocker]-> 2026-07-10-plan005-u13
edge: 2026-07-10-plan006-u12 -[hard-blocker]-> 2026-07-10-plan006-u13
edge: 2026-07-10-plan006-u12 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u13
title: P6-U13: Establish the Shared Entry-to-Selection Decision Boundary
state: in-stage (epoch 0)
events: 7
edge: 2026-07-10-plan005-u12 -[hard-blocker]-> 2026-07-10-plan006-u13
edge: 2026-07-10-plan005-u13 -[hard-blocker]-> 2026-07-10-plan006-u13
edge: 2026-07-10-plan006-u12 -[hard-blocker]-> 2026-07-10-plan006-u13
edge: 2026-07-10-plan006-u13 -[hard-blocker]-> 2026-07-10-plan006-u14
edge: 2026-07-10-plan006-u13 -[hard-blocker]-> 2026-07-10-plan007-u24
edge: 2026-07-10-plan006-u13 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u14
title: P6-U14: Publish the causal selection transition participant
state: merged (epoch 0)
events: 17
edge: 2026-07-10-plan002-u10 -[hard-blocker]-> 2026-07-10-plan006-u14
edge: 2026-07-10-plan003-u12 -[hard-blocker]-> 2026-07-10-plan006-u14
edge: 2026-07-10-plan004-u15 -[hard-blocker]-> 2026-07-10-plan006-u14
edge: 2026-07-10-plan005-u14 -[hard-blocker]-> 2026-07-10-plan006-u14
edge: 2026-07-10-plan006-u13 -[hard-blocker]-> 2026-07-10-plan006-u14
edge: 2026-07-10-plan006-u14 -[hard-blocker]-> 2026-07-10-plan005-u15
edge: 2026-07-10-plan006-u14 -[hard-blocker]-> 2026-07-10-plan006-u15
edge: 2026-07-10-plan006-u14 -[hard-blocker]-> 2026-07-10-plan007-u16
edge: 2026-07-10-plan008-u12 -[hard-blocker]-> 2026-07-10-plan006-u14
edge: 2026-07-10-plan001 -[soft-ordering]-> 2026-07-10-plan006-u14
edge: 2026-07-10-plan006-u14 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u15
title: P6-U15: Converge Restore and Registries
state: merged (epoch 0)
events: 20
edge: 2026-07-10-plan006-u14 -[hard-blocker]-> 2026-07-10-plan006-u15
edge: 2026-07-10-plan006-u15 -[hard-blocker]-> 2026-07-10-plan005-u22
edge: 2026-07-10-plan006-u15 -[hard-blocker]-> 2026-07-10-plan006-u16
edge: 2026-07-10-plan006-u15 -[hard-blocker]-> 2026-07-10-plan006-u17
edge: 2026-07-10-plan006-u15 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u16
title: P6-U16: Converge Batch Composition — superseded
state: superseded (epoch 0)
events: 5
edge: 2026-07-10-plan006-u15 -[hard-blocker]-> 2026-07-10-plan006-u16
edge: 2026-07-10-plan008-u16 -[hard-blocker]-> 2026-07-10-plan006-u16
edge: 2026-07-10-plan006-u16 -[spawned-from]-> 2026-07-10-plan006
edge: 2026-07-10-plan006-u16 -[superseded-by]-> 2026-07-10-plan008-u16

## 2026-07-10-plan006-u17
title: P6-U17: Converge Direct Evaluation and Hand Off Scanner Composition
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan001-u11 -[hard-blocker]-> 2026-07-10-plan006-u17
edge: 2026-07-10-plan005-u16 -[hard-blocker]-> 2026-07-10-plan006-u17
edge: 2026-07-10-plan006-u15 -[hard-blocker]-> 2026-07-10-plan006-u17
edge: 2026-07-10-plan006-u17 -[hard-blocker]-> 2026-07-10-plan006-u18
edge: 2026-07-10-plan008-u17 -[hard-blocker]-> 2026-07-10-plan006-u17
edge: 2026-07-10-plan008-u35 -[hard-blocker]-> 2026-07-10-plan006-u17
edge: 2026-07-10-plan006-u17 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u18
title: P6-U18: Migrate Replay, Evidence, Concept, and Config Boundaries
state: merged (epoch 0)
events: 17
edge: 2026-07-10-plan006-u17 -[hard-blocker]-> 2026-07-10-plan006-u18
edge: 2026-07-10-plan006-u18 -[hard-blocker]-> 2026-07-10-plan006-u18a
edge: 2026-07-10-plan006-u18 -[hard-blocker]-> 2026-07-10-plan006-u18b
edge: 2026-07-10-plan006-u18 -[hard-blocker]-> 2026-07-10-plan006-u18c
edge: 2026-07-10-plan006-u18 -[hard-blocker]-> 2026-07-10-plan006-u18d
edge: 2026-07-10-plan006-u18 -[hard-blocker]-> 2026-07-10-plan006-u18e
edge: 2026-07-10-plan006-u18 -[hard-blocker]-> 2026-07-10-plan006-u18f
edge: 2026-07-10-plan006-u18 -[hard-blocker]-> 2026-07-10-plan006-u18g
edge: 2026-07-10-plan006-u18 -[hard-blocker]-> 2026-07-10-plan006-u18h
edge: 2026-07-10-plan006-u18 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u18a
title: P6-U18A: Migrate/Retire Private Selection Test Consumers (ordered pure-policy outcomes)
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan006-u18 -[hard-blocker]-> 2026-07-10-plan006-u18a
edge: 2026-07-10-plan006-u18a -[hard-blocker]-> 2026-07-10-plan006-u20
edge: 2026-07-10-plan006-u18a -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u18b
title: P6-U18B: Migrate/Retire Private Selection Test Consumers (typed evidence, path, ranking, sizing)
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan006-u18 -[hard-blocker]-> 2026-07-10-plan006-u18b
edge: 2026-07-10-plan006-u18b -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u18c
title: P6-U18C: Migrate/Retire Private Selection Test Consumers (diagnostics; retire memo/workset metrics)
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan006-u18 -[hard-blocker]-> 2026-07-10-plan006-u18c
edge: 2026-07-10-plan006-u18c -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u18d
title: P6-U18D: Migrate/Retire Private Selection Test Consumers (engine state/delta, S/D invalidation, config wiring)
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan006-u18 -[hard-blocker]-> 2026-07-10-plan006-u18d
edge: 2026-07-10-plan006-u18d -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u18e
title: P6-U18E: Migrate/Retire Private Selection Test Consumers (entry boundary, group arbitration, restore, phase-order)
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan006-u18 -[hard-blocker]-> 2026-07-10-plan006-u18e
edge: 2026-07-10-plan006-u18e -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u18f
title: P6-U18F: Migrate/Retire Private Selection Test Consumers (shared entry-plan opportunity construction + decision boundary)
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan006-u18 -[hard-blocker]-> 2026-07-10-plan006-u18f
edge: 2026-07-10-plan005 -[soft-ordering]-> 2026-07-10-plan006-u18f
edge: 2026-07-10-plan006-u18f -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u18g
title: P6-U18G: Migrate/Retire Private Selection Test Consumers (range/entry facts, live/backtest parity, context evidence, scanner proj
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan006-u18 -[hard-blocker]-> 2026-07-10-plan006-u18g
edge: 2026-07-10-plan005 -[soft-ordering]-> 2026-07-10-plan006-u18g
edge: 2026-07-10-plan006-u18g -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u18h
title: P6-U18H: Migrate/Retire Private Selection Test Consumers (replace whole-selector/private factory harness)
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan006-u18 -[hard-blocker]-> 2026-07-10-plan006-u18h
edge: 2026-07-10-plan006-u18h -[hard-blocker]-> 2026-07-10-plan006-u19
edge: 2026-07-10-plan006-u18h -[hard-blocker]-> 2026-07-10-plan006-u20
edge: 2026-07-10-plan006-u18h -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u19
title: P6-U19: Delete the Superseded Selector Architecture
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan006-u18h -[hard-blocker]-> 2026-07-10-plan006-u19
edge: 2026-07-10-plan006-u19 -[hard-blocker]-> 2026-07-10-plan006-u20
edge: 2026-07-10-plan005 -[soft-ordering]-> 2026-07-10-plan006-u19
edge: 2026-07-10-plan006-u19 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u2
title: P6-U2: Step-0 Dead-Code Cleanup of Primary Selection Files
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan006-u1 -[hard-blocker]-> 2026-07-10-plan006-u2
edge: 2026-07-10-plan006-u2 -[hard-blocker]-> 2026-07-10-plan006-u3
edge: 2026-07-10-plan006-u2 -[hard-blocker]-> 2026-07-10-plan006-u4
edge: 2026-07-10-plan006-u2 -[hard-blocker]-> 2026-07-10-plan006-u6
edge: 2026-07-10-plan006-u2 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u20
title: P6-U20: Finish Kernel Consolidation and Public API
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan006-u18a -[hard-blocker]-> 2026-07-10-plan006-u20
edge: 2026-07-10-plan006-u18h -[hard-blocker]-> 2026-07-10-plan006-u20
edge: 2026-07-10-plan006-u19 -[hard-blocker]-> 2026-07-10-plan006-u20
edge: 2026-07-10-plan006-u20 -[hard-blocker]-> 2026-07-10-plan006-u21
edge: 2026-07-10-plan006-u20 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u21
title: P6-U21: Final Proof, Rules, and Ownership Closure
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan006-u20 -[hard-blocker]-> 2026-07-10-plan006-u21
edge: 2026-07-10-plan006-u21 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u3
title: P6-U3: Step-0 Cleanup of Pipeline and Result-State Seams
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan006-u2 -[hard-blocker]-> 2026-07-10-plan006-u3
edge: 2026-07-10-plan006-u3 -[hard-blocker]-> 2026-07-10-plan006-u6
edge: 2026-07-10-plan006-u3 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u4
title: P6-U4: Step-0 Cleanup of Driver and Direct Consumers
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan006-u2 -[hard-blocker]-> 2026-07-10-plan006-u4
edge: 2026-07-10-plan006-u4 -[hard-blocker]-> 2026-07-10-plan006-u6
edge: 2026-07-10-plan006-u4 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u5
title: P6-U5: Step-0 Cleanup of Replay and Large Private-Coupled Tests
state: merged (epoch 0)
events: 11
edge: 2026-07-10-plan006-u1 -[hard-blocker]-> 2026-07-10-plan006-u5
edge: 2026-07-10-plan006-u5 -[hard-blocker]-> 2026-07-10-plan006-u5a
edge: 2026-07-10-plan006-u5 -[hard-blocker]-> 2026-07-10-plan006-u5b
edge: 2026-07-10-plan006-u5 -[hard-blocker]-> 2026-07-10-plan006-u5c
edge: 2026-07-10-plan006-u5 -[hard-blocker]-> 2026-07-10-plan006-u6
edge: 2026-07-10-plan006-u5 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u5a
title: P6-U5A: Step-0 Cleanup of Large Selection Policy Tests
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan006-u5 -[hard-blocker]-> 2026-07-10-plan006-u5a
edge: 2026-07-10-plan006-u5a -[hard-blocker]-> 2026-07-10-plan006-u6
edge: 2026-07-10-plan006-u5a -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u5b
title: P6-U5B: Step-0 Cleanup of Large Cross-Path Tests
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan006-u5 -[hard-blocker]-> 2026-07-10-plan006-u5b
edge: 2026-07-10-plan006-u5b -[hard-blocker]-> 2026-07-10-plan006-u6
edge: 2026-07-10-plan006-u5b -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u5c
title: P6-U5C: Step-0 Cleanup of Large Helper, Driver, and Kernel Tests
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan006-u5 -[hard-blocker]-> 2026-07-10-plan006-u5c
edge: 2026-07-10-plan006-u5c -[hard-blocker]-> 2026-07-10-plan006-u6
edge: 2026-07-10-plan006-u5c -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u6
title: P6-U6: Define Canonical Selection Types, View, and Delta
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan006-u1 -[hard-blocker]-> 2026-07-10-plan006-u6
edge: 2026-07-10-plan006-u2 -[hard-blocker]-> 2026-07-10-plan006-u6
edge: 2026-07-10-plan006-u3 -[hard-blocker]-> 2026-07-10-plan006-u6
edge: 2026-07-10-plan006-u4 -[hard-blocker]-> 2026-07-10-plan006-u6
edge: 2026-07-10-plan006-u5 -[hard-blocker]-> 2026-07-10-plan006-u6
edge: 2026-07-10-plan006-u5a -[hard-blocker]-> 2026-07-10-plan006-u6
edge: 2026-07-10-plan006-u5b -[hard-blocker]-> 2026-07-10-plan006-u6
edge: 2026-07-10-plan006-u5c -[hard-blocker]-> 2026-07-10-plan006-u6
edge: 2026-07-10-plan006-u6 -[hard-blocker]-> 2026-07-10-plan006-u7
edge: 2026-07-10-plan006-u6 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u7
title: P6-U7: Stable Opportunity/Setup Identity and Incremental Grouping
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan004-u6 -[hard-blocker]-> 2026-07-10-plan006-u7
edge: 2026-07-10-plan005-u5 -[hard-blocker]-> 2026-07-10-plan006-u7
edge: 2026-07-10-plan006-u6 -[hard-blocker]-> 2026-07-10-plan006-u7
edge: 2026-07-10-plan006-u7 -[hard-blocker]-> 2026-07-10-plan006-u8
edge: 2026-07-10-plan006-u7 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u8
title: P6-U8: Assemble One Typed Evidence Record
state: merged (epoch 0)
events: 14
edge: 2026-07-10-plan001-u5 -[hard-blocker]-> 2026-07-10-plan006-u8
edge: 2026-07-10-plan002-u9 -[hard-blocker]-> 2026-07-10-plan006-u8
edge: 2026-07-10-plan003-u11 -[hard-blocker]-> 2026-07-10-plan006-u8
edge: 2026-07-10-plan004-u12 -[hard-blocker]-> 2026-07-10-plan006-u8
edge: 2026-07-10-plan005-u8 -[hard-blocker]-> 2026-07-10-plan006-u8
edge: 2026-07-10-plan006-u7 -[hard-blocker]-> 2026-07-10-plan006-u8
edge: 2026-07-10-plan006-u8 -[hard-blocker]-> 2026-07-10-plan006-u9
edge: 2026-07-10-plan006-u8 -[hard-blocker]-> 2026-07-10-plan007-u14
edge: 2026-07-10-plan006-u8 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan006-u9
title: P6-U9: Consolidate One Ordered Pure Policy
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan006-u8 -[hard-blocker]-> 2026-07-10-plan006-u9
edge: 2026-07-10-plan006-u9 -[hard-blocker]-> 2026-07-10-plan006-u10
edge: 2026-07-10-plan006-u9 -[spawned-from]-> 2026-07-10-plan006

## 2026-07-10-plan007
title: Plan 007: Context State and Resolved Evidence Redesign
state: backlog (epoch 0)
events: 9
edge: 2026-07-10-plan001 -[soft-ordering]-> 2026-07-10-plan007
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan007
edge: 2026-07-10-plan003 -[soft-ordering]-> 2026-07-10-plan007
edge: 2026-07-10-plan004 -[soft-ordering]-> 2026-07-10-plan007
edge: 2026-07-10-plan007 -[soft-ordering]-> 2026-07-10-plan008
edge: 2026-07-10-plan007 -[spawned-from]-> 2026-07-10-plan000
edge: 2026-07-10-plan007-u1 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u10 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u11 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u12 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u13 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u14 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u15 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u16 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u17 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u18 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u19 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u2 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u20 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u21 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u22 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u24 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u3 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u4 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u5 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u6 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u7 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u8 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u9 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u1
title: P7-U1: Behavioral characterization matrix
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan007-u1 -[hard-blocker]-> 2026-07-10-plan007-u3
edge: 2026-07-10-plan007-u1 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u10
title: P7-U10: Optional context evidence consolidation
state: merged (epoch 0)
events: 7
edge: 2026-07-10-plan007-u9 -[hard-blocker]-> 2026-07-10-plan007-u10
edge: 2026-07-10-plan007-u10 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u11
title: P7-U11: Causal reference-context and metadata boundary
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan007-u11 -[hard-blocker]-> 2026-07-10-plan007-u12
edge: 2026-07-10-plan007-u11 -[hard-blocker]-> 2026-07-10-plan007-u15
edge: 2026-07-10-plan007-u9 -[hard-blocker]-> 2026-07-10-plan007-u11
edge: 2026-07-10-plan007-u11 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u12
title: P7-U12: Step-0 cleanup of the newly grown context core
state: merged (epoch 0)
events: 9
edge: 2026-07-10-plan007-u11 -[hard-blocker]-> 2026-07-10-plan007-u12
edge: 2026-07-10-plan007-u12 -[hard-blocker]-> 2026-07-10-plan007-u13
edge: 2026-07-10-plan007-u12 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u13
title: P7-U13: Entity-delta invalidation, re-orientation, and recovery
state: merged (epoch 0)
events: 13
edge: 2026-07-10-plan007-u12 -[hard-blocker]-> 2026-07-10-plan007-u13
edge: 2026-07-10-plan007-u13 -[hard-blocker]-> 2026-07-10-plan007-u14
edge: 2026-07-10-plan001 -[soft-ordering]-> 2026-07-10-plan007-u13
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan007-u13
edge: 2026-07-10-plan003 -[soft-ordering]-> 2026-07-10-plan007-u13
edge: 2026-07-10-plan004 -[soft-ordering]-> 2026-07-10-plan007-u13
edge: 2026-07-10-plan007-u13 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u14
title: P7-U14: Entry-to-context-to-selection evidence boundary
state: merged (epoch 0)
events: 12
edge: 2026-07-10-plan005-u7 -[hard-blocker]-> 2026-07-10-plan007-u14
edge: 2026-07-10-plan006-u8 -[hard-blocker]-> 2026-07-10-plan007-u14
edge: 2026-07-10-plan007-u13 -[hard-blocker]-> 2026-07-10-plan007-u14
edge: 2026-07-10-plan007-u14 -[hard-blocker]-> 2026-07-10-plan007-u4
edge: 2026-07-10-plan007-u14 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u15
title: P7-U15: Causal pipeline context ownership
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan007-u11 -[hard-blocker]-> 2026-07-10-plan007-u15
edge: 2026-07-10-plan007-u15 -[hard-blocker]-> 2026-07-10-plan007-u24
edge: 2026-07-10-plan007-u15 -[hard-blocker]-> 2026-07-10-plan007-u5
edge: 2026-07-10-plan007-u4 -[hard-blocker]-> 2026-07-10-plan007-u15
edge: 2026-07-10-plan008-u11 -[hard-blocker]-> 2026-07-10-plan007-u15
edge: 2026-07-10-plan008-u16 -[hard-blocker]-> 2026-07-10-plan007-u15
edge: 2026-07-10-plan001 -[soft-ordering]-> 2026-07-10-plan007-u15
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan007-u15
edge: 2026-07-10-plan003 -[soft-ordering]-> 2026-07-10-plan007-u15
edge: 2026-07-10-plan004 -[soft-ordering]-> 2026-07-10-plan007-u15
edge: 2026-07-10-plan007-u15 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u16
title: P7-U16: Restore and registry convergence
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan005-u14 -[hard-blocker]-> 2026-07-10-plan007-u16
edge: 2026-07-10-plan006-u14 -[hard-blocker]-> 2026-07-10-plan007-u16
edge: 2026-07-10-plan007-u16 -[hard-blocker]-> 2026-07-10-plan007-u17
edge: 2026-07-10-plan007-u16 -[hard-blocker]-> 2026-07-10-plan007-u6
edge: 2026-07-10-plan007-u24 -[hard-blocker]-> 2026-07-10-plan007-u16
edge: 2026-07-10-plan007-u16 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u17
title: P7-U17: Batch context convergence — superseded
state: superseded (epoch 0)
events: 5
edge: 2026-07-10-plan007-u16 -[hard-blocker]-> 2026-07-10-plan007-u17
edge: 2026-07-10-plan007-u17 -[spawned-from]-> 2026-07-10-plan007
edge: 2026-07-10-plan007-u17 -[superseded-by]-> 2026-07-10-plan008-u16

## 2026-07-10-plan007-u18
title: P7-U18: Direct-call convergence and scanner handoff
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan007-u18 -[hard-blocker]-> 2026-07-10-plan007-u19
edge: 2026-07-10-plan007-u6 -[hard-blocker]-> 2026-07-10-plan007-u18
edge: 2026-07-10-plan007-u18 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u19
title: P7-U19: Public read, chart, CLI, and projection adapters
state: merged (epoch 0)
events: 9
edge: 2026-07-10-plan007-u18 -[hard-blocker]-> 2026-07-10-plan007-u19
edge: 2026-07-10-plan007-u19 -[hard-blocker]-> 2026-07-10-plan007-u20
edge: 2026-07-10-plan007-u19 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u2
title: P7-U2: Step-0 cleanup of context production files
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan007-u2 -[hard-blocker]-> 2026-07-10-plan007-u7
edge: 2026-07-10-plan007-u3 -[hard-blocker]-> 2026-07-10-plan007-u2
edge: 2026-07-10-plan007-u2 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u20
title: P7-U20: Generic orderflow projection ownership correction
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan007-u19 -[hard-blocker]-> 2026-07-10-plan007-u20
edge: 2026-07-10-plan007-u20 -[hard-blocker]-> 2026-07-10-plan007-u21
edge: 2026-07-10-plan007-u20 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u21
title: P7-U21: Delete superseded context implementation
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan007-u20 -[hard-blocker]-> 2026-07-10-plan007-u21
edge: 2026-07-10-plan007-u21 -[hard-blocker]-> 2026-07-10-plan007-u22
edge: 2026-07-10-plan007-u21 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u22
title: P7-U22: Import contracts, docs, concepts, and final gate
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan007-u21 -[hard-blocker]-> 2026-07-10-plan007-u22
edge: 2026-07-10-plan007-u22 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u24
title: P7-U24: Retire selection-owned context cache and fallback
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan005-u13 -[hard-blocker]-> 2026-07-10-plan007-u24
edge: 2026-07-10-plan006-u13 -[hard-blocker]-> 2026-07-10-plan007-u24
edge: 2026-07-10-plan007-u15 -[hard-blocker]-> 2026-07-10-plan007-u24
edge: 2026-07-10-plan007-u24 -[hard-blocker]-> 2026-07-10-plan007-u16
edge: 2026-07-10-plan007-u5 -[hard-blocker]-> 2026-07-10-plan007-u24
edge: 2026-07-10-plan007-u24 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u3
title: P7-U3: Step-0 cleanup of large context tests
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan007-u1 -[hard-blocker]-> 2026-07-10-plan007-u3
edge: 2026-07-10-plan007-u3 -[hard-blocker]-> 2026-07-10-plan007-u2
edge: 2026-07-10-plan007-u3 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u4
title: P7-U4: Just-in-time Step-0 cleanup of composition files
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan007-u14 -[hard-blocker]-> 2026-07-10-plan007-u4
edge: 2026-07-10-plan007-u4 -[hard-blocker]-> 2026-07-10-plan007-u15
edge: 2026-07-10-plan007-u4 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u5
title: P7-U5: Just-in-time Step-0 cleanup of cutover files
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan007-u15 -[hard-blocker]-> 2026-07-10-plan007-u5
edge: 2026-07-10-plan007-u5 -[hard-blocker]-> 2026-07-10-plan007-u24
edge: 2026-07-10-plan007-u5 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u6
title: P7-U6: Just-in-time Step-0 cleanup of driver consumers
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan007-u16 -[hard-blocker]-> 2026-07-10-plan007-u6
edge: 2026-07-10-plan007-u6 -[hard-blocker]-> 2026-07-10-plan007-u18
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan007-u6
edge: 2026-07-10-plan007-u6 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u7
title: P7-U7: Canonical state, values, view, and delta
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan007-u2 -[hard-blocker]-> 2026-07-10-plan007-u7
edge: 2026-07-10-plan007-u7 -[hard-blocker]-> 2026-07-10-plan007-u8
edge: 2026-07-10-plan007-u7 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u8
title: P7-U8: Band and structural orientation reducer
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan003-u11 -[hard-blocker]-> 2026-07-10-plan007-u8
edge: 2026-07-10-plan007-u7 -[hard-blocker]-> 2026-07-10-plan007-u8
edge: 2026-07-10-plan007-u8 -[hard-blocker]-> 2026-07-10-plan007-u9
edge: 2026-07-10-plan007-u8 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan007-u9
title: P7-U9: Range focus, draw, environment, and hypothesis
state: merged (epoch 0)
events: 11
edge: 2026-07-10-plan001-u5 -[hard-blocker]-> 2026-07-10-plan007-u9
edge: 2026-07-10-plan002-u9 -[hard-blocker]-> 2026-07-10-plan007-u9
edge: 2026-07-10-plan004-u12 -[hard-blocker]-> 2026-07-10-plan007-u9
edge: 2026-07-10-plan004-u9 -[hard-blocker]-> 2026-07-10-plan007-u9
edge: 2026-07-10-plan007-u8 -[hard-blocker]-> 2026-07-10-plan007-u9
edge: 2026-07-10-plan007-u9 -[hard-blocker]-> 2026-07-10-plan007-u10
edge: 2026-07-10-plan007-u9 -[hard-blocker]-> 2026-07-10-plan007-u11
edge: 2026-07-10-plan007-u9 -[spawned-from]-> 2026-07-10-plan007

## 2026-07-10-plan008
title: Plan 008: Final Pipeline and Multi-TF Composition Collapse
state: backlog (epoch 0)
events: 78
edge: 2026-07-10-plan001 -[soft-ordering]-> 2026-07-10-plan008
edge: 2026-07-10-plan002 -[soft-ordering]-> 2026-07-10-plan008
edge: 2026-07-10-plan003 -[soft-ordering]-> 2026-07-10-plan008
edge: 2026-07-10-plan004 -[soft-ordering]-> 2026-07-10-plan008
edge: 2026-07-10-plan005 -[soft-ordering]-> 2026-07-10-plan008
edge: 2026-07-10-plan006 -[soft-ordering]-> 2026-07-10-plan008
edge: 2026-07-10-plan007 -[soft-ordering]-> 2026-07-10-plan008
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan001-u10
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan001-u11
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan001-u9
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan002-u10
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan002-u11
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan002-u13
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan003-u12
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan003-u13
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan003-u14
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan003-u16
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan004-u15
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan004-u16
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan004-u18
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan007-u6
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan009
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan009-u13
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan009-u20
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan009-u33
edge: cu8-cow-rereview -[soft-ordering]-> 2026-07-10-plan008
edge: cu8-cow4 -[soft-ordering]-> 2026-07-10-plan008
edge: 2026-07-10-plan008 -[spawned-from]-> 2026-07-10-plan000
edge: 2026-07-10-plan008-u1 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u10 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u11 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u12 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u13 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u14 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u15 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u16 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u17 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u18 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u19 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u2 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u20 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u21 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u22 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u23 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u24 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u25 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u26 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u27 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u28 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u29 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u3 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u30 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u31 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u32 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u33 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u34 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u35 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u36 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u37 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u38 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u4 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u40 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u41 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u42 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u5 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u6 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u7 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u8 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan008-u9 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u1
title: P8-U1: Pin the public causal-root golden master
state: merged (epoch 0)
events: 11
edge: 2026-07-10-plan008-u1 -[hard-blocker]-> 2026-07-10-plan008-u2
edge: 2026-07-10-plan008-u1 -[hard-blocker]-> 2026-07-10-plan008-u3
edge: 2026-07-10-plan008-u1 -[hard-blocker]-> 2026-07-10-plan008-u4
edge: 2026-07-10-plan008-u1 -[hard-blocker]-> 2026-07-10-plan008-u41
edge: 2026-07-10-plan008-u40 -[hard-blocker]-> 2026-07-10-plan008-u1
edge: 2026-07-10-plan008-u1 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u10
title: P8-U10: Cut supply/demand and liquidity into the root transaction
state: merged (epoch 0)
events: 24
edge: 2026-07-10-plan008-u10 -[hard-blocker]-> 2026-07-10-plan008-u11
edge: 2026-07-10-plan008-u9 -[hard-blocker]-> 2026-07-10-plan008-u10
edge: 2026-07-10-plan008-u10 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u11
title: P8-U11: Cut context into the root transaction
state: merged (epoch 0)
events: 13
edge: 2026-07-10-plan008-u10 -[hard-blocker]-> 2026-07-10-plan008-u11
edge: 2026-07-10-plan008-u11 -[hard-blocker]-> 2026-07-10-plan007-u15
edge: 2026-07-10-plan008-u11 -[hard-blocker]-> 2026-07-10-plan008-u12
edge: 2026-07-10-plan008-u11 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u12
title: P8-U12: Establish the one-pass entry-to-selection boundary
state: merged (epoch 0)
events: 21
edge: 2026-07-10-plan008-u11 -[hard-blocker]-> 2026-07-10-plan008-u12
edge: 2026-07-10-plan008-u12 -[hard-blocker]-> 2026-07-10-plan006-u14
edge: 2026-07-10-plan008-u12 -[hard-blocker]-> 2026-07-10-plan008-u13
edge: 2026-07-10-plan008-u12 -[hard-blocker]-> 2026-07-10-plan008-u14
edge: 2026-07-10-plan008-u12 -[hard-blocker]-> 2026-07-10-plan008-u24
edge: 2026-07-10-plan008-u12 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u13
title: P8-U13: Publish complete domain deltas and remove graph completion
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan008-u12 -[hard-blocker]-> 2026-07-10-plan008-u13
edge: 2026-07-10-plan008-u13 -[hard-blocker]-> 2026-07-10-plan003-u12
edge: 2026-07-10-plan008-u13 -[hard-blocker]-> 2026-07-10-plan008-u33
edge: 2026-07-10-plan008-u13 -[hard-blocker]-> 2026-07-10-plan008-u34
edge: 2026-07-10-plan008-u24 -[hard-blocker]-> 2026-07-10-plan008-u13
edge: 2026-07-10-plan008-u13 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u14
title: P8-U14: Define the versioned root recovery manifest
state: merged (epoch 0)
events: 15
edge: 2026-07-10-plan008-u12 -[hard-blocker]-> 2026-07-10-plan008-u14
edge: 2026-07-10-plan008-u14 -[hard-blocker]-> 2026-07-10-plan003-u13
edge: 2026-07-10-plan008-u14 -[hard-blocker]-> 2026-07-10-plan008-u15
edge: 2026-07-10-plan008-u14 -[hard-blocker]-> 2026-07-10-plan008-u25
edge: 2026-07-10-plan008-u14 -[hard-blocker]-> 2026-07-10-plan008-u33
edge: 2026-07-10-plan008-u14 -[hard-blocker]-> 2026-07-10-plan009-u16
edge: 2026-07-10-plan008-u14 -[hard-blocker]-> 2026-07-10-plan009-u27
edge: 2026-07-10-plan008-u14 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u15
title: P8-U15: Converge full, lean, correction, and chunk recovery
state: merged (epoch 0)
events: 13
edge: 2026-07-10-plan008-u14 -[hard-blocker]-> 2026-07-10-plan008-u15
edge: 2026-07-10-plan008-u15 -[hard-blocker]-> 2026-07-10-plan003-u13
edge: 2026-07-10-plan008-u15 -[hard-blocker]-> 2026-07-10-plan008-u16
edge: 2026-07-10-plan008-u15 -[hard-blocker]-> 2026-07-10-plan008-u18
edge: 2026-07-10-plan008-u15 -[hard-blocker]-> 2026-07-10-plan009-u16
edge: 2026-07-10-plan008-u15 -[hard-blocker]-> 2026-07-10-plan009-u27
edge: 2026-07-10-plan008-u25 -[hard-blocker]-> 2026-07-10-plan008-u15
edge: 2026-07-10-plan008-u15 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u16
title: P8-U16: Demote batch to deterministic settled seed
state: in-stage (epoch 0)
events: 14
edge: 2026-07-10-plan008-u15 -[hard-blocker]-> 2026-07-10-plan008-u16
edge: 2026-07-10-plan008-u16 -[hard-blocker]-> 2026-07-10-plan005-u15
edge: 2026-07-10-plan008-u16 -[hard-blocker]-> 2026-07-10-plan006-u16
edge: 2026-07-10-plan008-u16 -[hard-blocker]-> 2026-07-10-plan007-u15
edge: 2026-07-10-plan008-u16 -[hard-blocker]-> 2026-07-10-plan008-u17
edge: 2026-07-10-plan008-u16 -[hard-blocker]-> 2026-07-10-plan008-u26
edge: 2026-07-10-plan008-u16 -[hard-blocker]-> 2026-07-10-plan009-u16
edge: 2026-07-10-plan008-u16 -[hard-blocker]-> 2026-07-10-plan009-u21
edge: 2026-07-10-plan008-u16 -[hard-blocker]-> 2026-07-10-plan009-u40
edge: 2026-07-10-plan008-u25 -[hard-blocker]-> 2026-07-10-plan008-u16
edge: 2026-07-10-plan008-u16 -[spawned-from]-> 2026-07-10-plan008
edge: 2026-07-10-plan005-u22 -[superseded-by]-> 2026-07-10-plan008-u16
edge: 2026-07-10-plan006-u16 -[superseded-by]-> 2026-07-10-plan008-u16
edge: 2026-07-10-plan007-u17 -[superseded-by]-> 2026-07-10-plan008-u16

## 2026-07-10-plan008-u17
title: P8-U17: Make replay and direct calls thin causal adapters
state: backlog (epoch 0)
events: 11
edge: 2026-07-10-plan008-u16 -[hard-blocker]-> 2026-07-10-plan008-u17
edge: 2026-07-10-plan008-u17 -[hard-blocker]-> 2026-07-10-plan005-u16
edge: 2026-07-10-plan008-u17 -[hard-blocker]-> 2026-07-10-plan006-u17
edge: 2026-07-10-plan008-u17 -[hard-blocker]-> 2026-07-10-plan008-u18
edge: 2026-07-10-plan008-u17 -[hard-blocker]-> 2026-07-10-plan008-u27
edge: 2026-07-10-plan008-u17 -[hard-blocker]-> 2026-07-10-plan008-u35
edge: 2026-07-10-plan008-u17 -[hard-blocker]-> 2026-07-10-plan009-u17
edge: 2026-07-10-plan008-u17 -[hard-blocker]-> 2026-07-10-plan009-u21
edge: 2026-07-10-plan008-u17 -[hard-blocker]-> 2026-07-10-plan009-u40
edge: 2026-07-10-plan008-u26 -[hard-blocker]-> 2026-07-10-plan008-u17
edge: 2026-07-10-plan008-u17 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u18
title: P8-U18: Converge live causal-step assembly and restore
state: backlog (epoch 0)
events: 12
edge: 2026-07-10-plan008-u15 -[hard-blocker]-> 2026-07-10-plan008-u18
edge: 2026-07-10-plan008-u17 -[hard-blocker]-> 2026-07-10-plan008-u18
edge: 2026-07-10-plan008-u18 -[hard-blocker]-> 2026-07-10-plan008-u19
edge: 2026-07-10-plan008-u18 -[hard-blocker]-> 2026-07-10-plan008-u28
edge: 2026-07-10-plan008-u18 -[hard-blocker]-> 2026-07-10-plan008-u31
edge: 2026-07-10-plan008-u18 -[hard-blocker]-> 2026-07-10-plan008-u37
edge: 2026-07-10-plan008-u18 -[hard-blocker]-> 2026-07-10-plan008-u38
edge: 2026-07-10-plan008-u18 -[hard-blocker]-> 2026-07-10-plan009-u21
edge: 2026-07-10-plan008-u18 -[hard-blocker]-> 2026-07-10-plan009-u25
edge: 2026-07-10-plan008-u18 -[hard-blocker]-> 2026-07-10-plan009-u26
edge: 2026-07-10-plan008-u18 -[hard-blocker]-> 2026-07-10-plan009-u40
edge: 2026-07-10-plan008-u27 -[hard-blocker]-> 2026-07-10-plan008-u18
edge: 2026-07-10-plan008-u18 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u19
title: P8-U19: Re-base backtest, corpus, and profitability consumers
state: backlog (epoch 0)
events: 7
edge: 2026-07-10-plan008-u18 -[hard-blocker]-> 2026-07-10-plan008-u19
edge: 2026-07-10-plan008-u19 -[hard-blocker]-> 2026-07-10-plan008-u20
edge: 2026-07-10-plan008-u19 -[hard-blocker]-> 2026-07-10-plan008-u35
edge: 2026-07-10-plan008-u19 -[hard-blocker]-> 2026-07-10-plan009-u21
edge: 2026-07-10-plan008-u19 -[hard-blocker]-> 2026-07-10-plan009-u40
edge: 2026-07-10-plan008-u28 -[hard-blocker]-> 2026-07-10-plan008-u19
edge: 2026-07-10-plan008-u19 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u2
title: P8-U2: Characterize input ordering and current settlement behavior
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan008-u1 -[hard-blocker]-> 2026-07-10-plan008-u2
edge: 2026-07-10-plan008-u2 -[hard-blocker]-> 2026-07-10-plan008-u3
edge: 2026-07-10-plan008-u2 -[hard-blocker]-> 2026-07-10-plan008-u4
edge: 2026-07-10-plan008-u2 -[hard-blocker]-> 2026-07-10-plan008-u41
edge: 2026-07-10-plan008-u2 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u20
title: P8-U20: Retire routing finalization and legacy result surfaces
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan008-u19 -[hard-blocker]-> 2026-07-10-plan008-u20
edge: 2026-07-10-plan008-u20 -[hard-blocker]-> 2026-07-10-plan008-u21
edge: 2026-07-10-plan008-u20 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u21
title: P8-U21: Retire mutable multi-TF ownership
state: backlog (epoch 0)
events: 6
edge: 2026-07-10-plan008-u20 -[hard-blocker]-> 2026-07-10-plan008-u21
edge: 2026-07-10-plan008-u21 -[hard-blocker]-> 2026-07-10-plan008-u29
edge: 2026-07-10-plan008-u21 -[hard-blocker]-> 2026-07-10-plan008-u36
edge: 2026-07-10-plan008-u21 -[hard-blocker]-> 2026-07-10-plan008-u42
edge: 2026-07-10-plan008-u21 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u22
title: P8-U22: Migrate residual consumers and delete the old architecture
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan008-u22 -[hard-blocker]-> 2026-07-10-plan008-u23
edge: 2026-07-10-plan008-u22 -[hard-blocker]-> 2026-07-10-plan008-u30
edge: 2026-07-10-plan008-u29 -[hard-blocker]-> 2026-07-10-plan008-u22
edge: 2026-07-10-plan008-u34 -[hard-blocker]-> 2026-07-10-plan008-u22
edge: 2026-07-10-plan008-u35 -[hard-blocker]-> 2026-07-10-plan008-u22
edge: 2026-07-10-plan008-u36 -[hard-blocker]-> 2026-07-10-plan008-u22
edge: 2026-07-10-plan008-u38 -[hard-blocker]-> 2026-07-10-plan008-u22
edge: 2026-07-10-plan008-u22 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u23
title: P8-U23: Enforce architecture, performance, recall, and deletion gates
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan008-u22 -[hard-blocker]-> 2026-07-10-plan008-u23
edge: 2026-07-10-plan008-u30 -[hard-blocker]-> 2026-07-10-plan008-u23
edge: 2026-07-10-plan008-u34 -[hard-blocker]-> 2026-07-10-plan008-u23
edge: 2026-07-10-plan008-u35 -[hard-blocker]-> 2026-07-10-plan008-u23
edge: 2026-07-10-plan008-u36 -[hard-blocker]-> 2026-07-10-plan008-u23
edge: 2026-07-10-plan008-u38 -[hard-blocker]-> 2026-07-10-plan008-u23
edge: 2026-07-10-plan008-u41 -[hard-blocker]-> 2026-07-10-plan008-u23
edge: 2026-07-10-plan008-u42 -[hard-blocker]-> 2026-07-10-plan008-u23
edge: 2026-07-10-plan008-u23 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u24
title: P8-U24: Step-0 cleanup of the persistence consumer
state: backlog (epoch 0)
events: 6
edge: 2026-07-10-plan008-u12 -[hard-blocker]-> 2026-07-10-plan008-u24
edge: 2026-07-10-plan008-u24 -[hard-blocker]-> 2026-07-10-plan008-u13
edge: 2026-07-10-plan008-u24 -[hard-blocker]-> 2026-07-10-plan008-u33
edge: 2026-07-10-plan008-u24 -[hard-blocker]-> 2026-07-10-plan008-u34
edge: 2026-07-10-plan008-u24 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u25
title: P8-U25: Step-0 cleanup of causal seed composition
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan008-u14 -[hard-blocker]-> 2026-07-10-plan008-u25
edge: 2026-07-10-plan008-u25 -[hard-blocker]-> 2026-07-10-plan008-u15
edge: 2026-07-10-plan008-u25 -[hard-blocker]-> 2026-07-10-plan008-u16
edge: 2026-07-10-plan008-u25 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u26
title: P8-U26: Step-0 cleanup of causal parity replay
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan008-u16 -[hard-blocker]-> 2026-07-10-plan008-u26
edge: 2026-07-10-plan008-u26 -[hard-blocker]-> 2026-07-10-plan008-u17
edge: 2026-07-10-plan008-u26 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u27
title: P8-U27: Step-0 cleanup of large live composition consumers
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan008-u17 -[hard-blocker]-> 2026-07-10-plan008-u27
edge: 2026-07-10-plan008-u27 -[hard-blocker]-> 2026-07-10-plan008-u18
edge: 2026-07-10-plan008-u27 -[hard-blocker]-> 2026-07-10-plan008-u31
edge: 2026-07-10-plan008-u27 -[hard-blocker]-> 2026-07-10-plan008-u37
edge: 2026-07-10-plan008-u27 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u28
title: P8-U28: Step-0 cleanup of large backtest consumers
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan008-u18 -[hard-blocker]-> 2026-07-10-plan008-u28
edge: 2026-07-10-plan008-u28 -[hard-blocker]-> 2026-07-10-plan008-u19
edge: 2026-07-10-plan008-u28 -[hard-blocker]-> 2026-07-10-plan008-u35
edge: 2026-07-10-plan008-u28 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u29
title: P8-U29: Step-0 cleanup of large private-phase tests
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan008-u21 -[hard-blocker]-> 2026-07-10-plan008-u29
edge: 2026-07-10-plan008-u29 -[hard-blocker]-> 2026-07-10-plan008-u22
edge: 2026-07-10-plan008-u29 -[hard-blocker]-> 2026-07-10-plan008-u38
edge: 2026-07-10-plan008-u29 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u3
title: P8-U3: Pin restore, seed, worker, and chunk-seam contracts
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan008-u1 -[hard-blocker]-> 2026-07-10-plan008-u3
edge: 2026-07-10-plan008-u2 -[hard-blocker]-> 2026-07-10-plan008-u3
edge: 2026-07-10-plan008-u3 -[hard-blocker]-> 2026-07-10-plan008-u4
edge: 2026-07-10-plan008-u3 -[hard-blocker]-> 2026-07-10-plan008-u41
edge: 2026-07-10-plan008-u3 -[hard-blocker]-> 2026-07-10-plan008-u8
edge: 2026-07-10-plan008-u3 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u30
title: P8-U30: Step-0 cleanup of import-contract configuration
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan008-u22 -[hard-blocker]-> 2026-07-10-plan008-u30
edge: 2026-07-10-plan008-u30 -[hard-blocker]-> 2026-07-10-plan008-u23
edge: 2026-07-10-plan008-u34 -[hard-blocker]-> 2026-07-10-plan008-u30
edge: 2026-07-10-plan008-u35 -[hard-blocker]-> 2026-07-10-plan008-u30
edge: 2026-07-10-plan008-u36 -[hard-blocker]-> 2026-07-10-plan008-u30
edge: 2026-07-10-plan008-u38 -[hard-blocker]-> 2026-07-10-plan008-u30
edge: 2026-07-10-plan008-u30 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u31
title: P8-U31: Converge committed-delta buffering and checkpoint durability
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan008-u18 -[hard-blocker]-> 2026-07-10-plan008-u31
edge: 2026-07-10-plan008-u27 -[hard-blocker]-> 2026-07-10-plan008-u31
edge: 2026-07-10-plan008-u31 -[hard-blocker]-> 2026-07-10-plan008-u32
edge: 2026-07-10-plan008-u31 -[hard-blocker]-> 2026-07-10-plan008-u37
edge: 2026-07-10-plan008-u33 -[hard-blocker]-> 2026-07-10-plan008-u31
edge: 2026-07-10-plan008-u31 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u32
title: P8-U32: Converge broker delivery and correction reconciliation
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan008-u31 -[hard-blocker]-> 2026-07-10-plan008-u32
edge: 2026-07-10-plan008-u32 -[hard-blocker]-> 2026-07-10-plan008-u37
edge: 2026-07-10-plan008-u32 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u33
title: P8-U33: Converge the existing durable ordered delivery ledger
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan008-u13 -[hard-blocker]-> 2026-07-10-plan008-u33
edge: 2026-07-10-plan008-u14 -[hard-blocker]-> 2026-07-10-plan008-u33
edge: 2026-07-10-plan008-u24 -[hard-blocker]-> 2026-07-10-plan008-u33
edge: 2026-07-10-plan008-u33 -[hard-blocker]-> 2026-07-10-plan008-u31
edge: 2026-07-10-plan008-u33 -[hard-blocker]-> 2026-07-10-plan009-u29
edge: 2026-07-10-plan009-u28 -[hard-blocker]-> 2026-07-10-plan008-u33
edge: 2026-07-10-plan008-u33 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u34
title: P8-U34: Migrate audit and persistence projection consumers
state: backlog (epoch 0)
events: 7
edge: 2026-07-10-plan008-u13 -[hard-blocker]-> 2026-07-10-plan008-u34
edge: 2026-07-10-plan008-u24 -[hard-blocker]-> 2026-07-10-plan008-u34
edge: 2026-07-10-plan008-u34 -[hard-blocker]-> 2026-07-10-plan008-u22
edge: 2026-07-10-plan008-u34 -[hard-blocker]-> 2026-07-10-plan008-u23
edge: 2026-07-10-plan008-u34 -[hard-blocker]-> 2026-07-10-plan008-u30
edge: 2026-07-10-plan008-u34 -[hard-blocker]-> 2026-07-10-plan008-u38
edge: 2026-07-10-plan008-u34 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u35
title: P8-U35: Migrate driver, CLI, and script consumers
state: backlog (epoch 0)
events: 8
edge: 2026-07-10-plan008-u17 -[hard-blocker]-> 2026-07-10-plan008-u35
edge: 2026-07-10-plan008-u19 -[hard-blocker]-> 2026-07-10-plan008-u35
edge: 2026-07-10-plan008-u28 -[hard-blocker]-> 2026-07-10-plan008-u35
edge: 2026-07-10-plan008-u35 -[hard-blocker]-> 2026-07-10-plan006-u17
edge: 2026-07-10-plan008-u35 -[hard-blocker]-> 2026-07-10-plan008-u22
edge: 2026-07-10-plan008-u35 -[hard-blocker]-> 2026-07-10-plan008-u23
edge: 2026-07-10-plan008-u35 -[hard-blocker]-> 2026-07-10-plan008-u30
edge: 2026-07-10-plan008-u35 -[hard-blocker]-> 2026-07-10-plan008-u38
edge: 2026-07-10-plan008-u35 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u36
title: P8-U36: Migrate concept, model, and port consumers
state: backlog (epoch 0)
events: 7
edge: 2026-07-10-plan008-u21 -[hard-blocker]-> 2026-07-10-plan008-u36
edge: 2026-07-10-plan008-u36 -[hard-blocker]-> 2026-07-10-plan008-u22
edge: 2026-07-10-plan008-u36 -[hard-blocker]-> 2026-07-10-plan008-u23
edge: 2026-07-10-plan008-u36 -[hard-blocker]-> 2026-07-10-plan008-u30
edge: 2026-07-10-plan008-u36 -[hard-blocker]-> 2026-07-10-plan008-u38
edge: 2026-07-10-plan008-u42 -[hard-blocker]-> 2026-07-10-plan008-u36
edge: 2026-07-10-plan008-u36 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u37
title: P8-U37: Migrate residual live projection consumers
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan008-u18 -[hard-blocker]-> 2026-07-10-plan008-u37
edge: 2026-07-10-plan008-u27 -[hard-blocker]-> 2026-07-10-plan008-u37
edge: 2026-07-10-plan008-u31 -[hard-blocker]-> 2026-07-10-plan008-u37
edge: 2026-07-10-plan008-u32 -[hard-blocker]-> 2026-07-10-plan008-u37
edge: 2026-07-10-plan008-u37 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u38
title: P8-U38: Migrate or retire private pipeline test consumers
state: backlog (epoch 0)
events: 6
edge: 2026-07-10-plan008-u18 -[hard-blocker]-> 2026-07-10-plan008-u38
edge: 2026-07-10-plan008-u29 -[hard-blocker]-> 2026-07-10-plan008-u38
edge: 2026-07-10-plan008-u34 -[hard-blocker]-> 2026-07-10-plan008-u38
edge: 2026-07-10-plan008-u35 -[hard-blocker]-> 2026-07-10-plan008-u38
edge: 2026-07-10-plan008-u36 -[hard-blocker]-> 2026-07-10-plan008-u38
edge: 2026-07-10-plan008-u38 -[hard-blocker]-> 2026-07-10-plan008-u22
edge: 2026-07-10-plan008-u38 -[hard-blocker]-> 2026-07-10-plan008-u23
edge: 2026-07-10-plan008-u38 -[hard-blocker]-> 2026-07-10-plan008-u30
edge: 2026-07-10-plan008-u38 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u4
title: P8-U4: Step-0 cleanup of pipeline production files
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan008-u1 -[hard-blocker]-> 2026-07-10-plan008-u4
edge: 2026-07-10-plan008-u2 -[hard-blocker]-> 2026-07-10-plan008-u4
edge: 2026-07-10-plan008-u3 -[hard-blocker]-> 2026-07-10-plan008-u4
edge: 2026-07-10-plan008-u4 -[hard-blocker]-> 2026-07-10-plan008-u5
edge: 2026-07-10-plan008-u40 -[hard-blocker]-> 2026-07-10-plan008-u4
edge: 2026-07-10-plan008-u41 -[hard-blocker]-> 2026-07-10-plan008-u4
edge: 2026-07-10-plan008-u4 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u40
title: P8-U40: Establish the cross-plan concept and reachability ledger
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan008-u40 -[hard-blocker]-> 2026-07-10-plan008-u1
edge: 2026-07-10-plan008-u40 -[hard-blocker]-> 2026-07-10-plan008-u4
edge: 2026-07-10-plan008-u40 -[hard-blocker]-> 2026-07-10-plan008-u41
edge: 2026-07-10-plan008-u40 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u41
title: P8-U41: Freeze the quantitative complexity and memory envelope
state: backlog (epoch 0)
events: 12
edge: 2026-07-10-plan008-u1 -[hard-blocker]-> 2026-07-10-plan008-u41
edge: 2026-07-10-plan008-u2 -[hard-blocker]-> 2026-07-10-plan008-u41
edge: 2026-07-10-plan008-u3 -[hard-blocker]-> 2026-07-10-plan008-u41
edge: 2026-07-10-plan008-u40 -[hard-blocker]-> 2026-07-10-plan008-u41
edge: 2026-07-10-plan008-u41 -[hard-blocker]-> 2026-07-10-plan008-u23
edge: 2026-07-10-plan008-u41 -[hard-blocker]-> 2026-07-10-plan008-u4
edge: 2026-07-10-plan008-u41 -[hard-blocker]-> 2026-07-10-plan008-u8
edge: 2026-07-10-plan008-u41 -[hard-blocker]-> 2026-07-10-plan009-u41
edge: 2026-07-10-plan008-u41 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u42
title: P8-U42: Step-0 cleanup of concept and model consumers
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan008-u21 -[hard-blocker]-> 2026-07-10-plan008-u42
edge: 2026-07-10-plan008-u42 -[hard-blocker]-> 2026-07-10-plan008-u23
edge: 2026-07-10-plan008-u42 -[hard-blocker]-> 2026-07-10-plan008-u36
edge: 2026-07-10-plan008-u42 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u5
title: P8-U5: Step-0 cleanup of multi-TF and remaining pipeline files
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan008-u4 -[hard-blocker]-> 2026-07-10-plan008-u5
edge: 2026-07-10-plan008-u5 -[hard-blocker]-> 2026-07-10-plan008-u6
edge: 2026-07-10-plan008-u5 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u6
title: P8-U6: Define immutable topology, step, root, and revision contracts
state: merged (epoch 0)
events: 9
edge: 2026-07-10-plan008-u5 -[hard-blocker]-> 2026-07-10-plan008-u6
edge: 2026-07-10-plan008-u6 -[hard-blocker]-> 2026-07-10-plan008-u7
edge: 2026-07-10-plan008-u6 -[hard-blocker]-> 2026-07-10-plan008-u8
edge: 2026-07-10-plan008-u6 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u7
title: P8-U7: Converge frame and stream tick assembly
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan008-u6 -[hard-blocker]-> 2026-07-10-plan008-u7
edge: 2026-07-10-plan008-u7 -[hard-blocker]-> 2026-07-10-plan008-u8
edge: 2026-07-10-plan008-u7 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u8
title: P8-U8: Establish the atomic root transaction shell
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan008-u3 -[hard-blocker]-> 2026-07-10-plan008-u8
edge: 2026-07-10-plan008-u41 -[hard-blocker]-> 2026-07-10-plan008-u8
edge: 2026-07-10-plan008-u6 -[hard-blocker]-> 2026-07-10-plan008-u8
edge: 2026-07-10-plan008-u7 -[hard-blocker]-> 2026-07-10-plan008-u8
edge: 2026-07-10-plan008-u8 -[hard-blocker]-> 2026-07-10-plan008-u9
edge: 2026-07-10-plan008-u8 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan008-u9
title: P8-U9: Cut market structure and ranges into the root transaction
state: merged (epoch 0)
events: 15
edge: 2026-07-10-plan003-u11 -[hard-blocker]-> 2026-07-10-plan008-u9
edge: 2026-07-10-plan004-u10 -[hard-blocker]-> 2026-07-10-plan008-u9
edge: 2026-07-10-plan004-u11 -[hard-blocker]-> 2026-07-10-plan008-u9
edge: 2026-07-10-plan004-u12 -[hard-blocker]-> 2026-07-10-plan008-u9
edge: 2026-07-10-plan004-u6 -[hard-blocker]-> 2026-07-10-plan008-u9
edge: 2026-07-10-plan004-u7 -[hard-blocker]-> 2026-07-10-plan008-u9
edge: 2026-07-10-plan004-u8 -[hard-blocker]-> 2026-07-10-plan008-u9
edge: 2026-07-10-plan004-u9 -[hard-blocker]-> 2026-07-10-plan008-u9
edge: 2026-07-10-plan008-u8 -[hard-blocker]-> 2026-07-10-plan008-u9
edge: 2026-07-10-plan008-u9 -[hard-blocker]-> 2026-07-10-plan003-u12
edge: 2026-07-10-plan008-u9 -[hard-blocker]-> 2026-07-10-plan008-u10
edge: 2026-07-10-plan008-u9 -[spawned-from]-> 2026-07-10-plan008

## 2026-07-10-plan009
title: Plan 009: Repository Runtime Surface and Identity Collapse
state: backlog (epoch 0)
events: 30
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan009
edge: 2026-07-10-plan009 -[soft-ordering]-> 2026-07-10-plan001-u10
edge: 2026-07-10-plan009 -[soft-ordering]-> 2026-07-10-plan002-u13
edge: 2026-07-10-plan009 -[soft-ordering]-> 2026-07-10-plan003-u16
edge: 2026-07-10-plan009 -[soft-ordering]-> 2026-07-10-plan004-u18
edge: 2026-07-10-plan009 -[spawned-from]-> 2026-07-10-plan000
edge: 2026-07-10-plan009-u1 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u10 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u11 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u12 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u13 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u14 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u15 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u16 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u17 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u18 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u19 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u2 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u20 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u21 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u22 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u23 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u24 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u25 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u26 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u27 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u28 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u29 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u3 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u30 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u31 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u32a -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u32b -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u33 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u34 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u35 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u36 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u37 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u38 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u39 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u4 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u40 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u41 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u42a -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u42b -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u42m -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u43a -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u43b -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u44 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u45 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u45c -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u46 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u46h -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u5 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u6 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u7 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u8 -[spawned-from]-> 2026-07-10-plan009
edge: 2026-07-10-plan009-u9 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u1
title: P9-U1: Residual reachability and identity characterization
state: merged (epoch 0)
events: 17
edge: 2026-07-10-plan009-u1 -[hard-blocker]-> 2026-07-10-plan009-u10
edge: 2026-07-10-plan009-u1 -[hard-blocker]-> 2026-07-10-plan009-u12
edge: 2026-07-10-plan009-u1 -[hard-blocker]-> 2026-07-10-plan009-u14
edge: 2026-07-10-plan009-u1 -[hard-blocker]-> 2026-07-10-plan009-u18
edge: 2026-07-10-plan009-u1 -[hard-blocker]-> 2026-07-10-plan009-u2
edge: 2026-07-10-plan009-u1 -[hard-blocker]-> 2026-07-10-plan009-u20
edge: 2026-07-10-plan009-u1 -[hard-blocker]-> 2026-07-10-plan009-u25
edge: 2026-07-10-plan009-u1 -[hard-blocker]-> 2026-07-10-plan009-u5
edge: 2026-07-10-plan009-u1 -[hard-blocker]-> 2026-07-10-plan009-u7
edge: 2026-07-10-plan009-u1 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u10
title: P9-U10: Management evidence adjudication and cleanup
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan009-u1 -[hard-blocker]-> 2026-07-10-plan009-u10
edge: 2026-07-10-plan009-u10 -[hard-blocker]-> 2026-07-10-plan009-u11
edge: 2026-07-10-plan009-u10 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u11
title: P9-U11: Management tooling migration
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan009-u10 -[hard-blocker]-> 2026-07-10-plan009-u11
edge: 2026-07-10-plan009-u11 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u12
title: P9-U12: Step-0 cleanup of dedup
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan009-u1 -[hard-blocker]-> 2026-07-10-plan009-u12
edge: 2026-07-10-plan009-u12 -[hard-blocker]-> 2026-07-10-plan009-u13
edge: 2026-07-10-plan009-u12 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u13
title: P9-U13: One grouping and emission-collapse owner
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan009-u12 -[hard-blocker]-> 2026-07-10-plan009-u13
edge: 2026-07-10-plan009-u13 -[hard-blocker]-> 2026-07-10-plan009-u22
edge: 2026-07-10-plan006 -[soft-ordering]-> 2026-07-10-plan009-u13
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan009-u13
edge: 2026-07-10-plan009-u13 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u14
title: P9-U14: Step-0 cleanup of volume profile
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan009-u1 -[hard-blocker]-> 2026-07-10-plan009-u14
edge: 2026-07-10-plan009-u14 -[hard-blocker]-> 2026-07-10-plan009-u15
edge: 2026-07-10-plan009-u14 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u15
title: P9-U15: Bounded volume-profile evidence
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan009-u14 -[hard-blocker]-> 2026-07-10-plan009-u15
edge: 2026-07-10-plan006 -[soft-ordering]-> 2026-07-10-plan009-u15
edge: 2026-07-10-plan009-u15 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u16
title: P9-U16: Causal seed build and refresh convergence
state: merged (epoch 0)
events: 9
edge: 2026-07-10-plan008-u14 -[hard-blocker]-> 2026-07-10-plan009-u16
edge: 2026-07-10-plan008-u15 -[hard-blocker]-> 2026-07-10-plan009-u16
edge: 2026-07-10-plan008-u16 -[hard-blocker]-> 2026-07-10-plan009-u16
edge: 2026-07-10-plan009-u16 -[hard-blocker]-> 2026-07-10-plan009-u27
edge: 2026-07-10-plan009-u16 -[hard-blocker]-> 2026-07-10-plan009-u40
edge: 2026-07-10-plan009-u3 -[hard-blocker]-> 2026-07-10-plan009-u16
edge: 2026-07-10-plan009-u33 -[hard-blocker]-> 2026-07-10-plan009-u16
edge: 2026-07-10-plan009-u16 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u17
title: P9-U17: Event inspection replay convergence
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan008-u17 -[hard-blocker]-> 2026-07-10-plan009-u17
edge: 2026-07-10-plan009-u4 -[hard-blocker]-> 2026-07-10-plan009-u17
edge: 2026-07-10-plan009-u17 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u18
title: P9-U18: Step-0 cleanup of strategy configuration
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan009-u1 -[hard-blocker]-> 2026-07-10-plan009-u18
edge: 2026-07-10-plan009-u18 -[hard-blocker]-> 2026-07-10-plan009-u19
edge: 2026-07-10-plan009-u18 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u19
title: P9-U19: One strategy parse and config projection
state: backlog (epoch 0)
events: 6
edge: 2026-07-10-plan009-u18 -[hard-blocker]-> 2026-07-10-plan009-u19
edge: 2026-07-10-plan009-u19 -[hard-blocker]-> 2026-07-10-plan009-u23
edge: 2026-07-10-plan009-u19 -[hard-blocker]-> 2026-07-10-plan009-u40
edge: 2026-07-10-plan009-u19 -[hard-blocker]-> 2026-07-10-plan009-u42m
edge: 2026-07-10-plan009-u8 -[hard-blocker]-> 2026-07-10-plan009-u19
edge: 2026-07-10-plan009-u19 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u2
title: P9-U2: Step-0 cleanup of shared identity and state carriers
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan009-u1 -[hard-blocker]-> 2026-07-10-plan009-u2
edge: 2026-07-10-plan009-u2 -[hard-blocker]-> 2026-07-10-plan009-u28
edge: 2026-07-10-plan009-u2 -[hard-blocker]-> 2026-07-10-plan009-u3
edge: 2026-07-10-plan009-u2 -[hard-blocker]-> 2026-07-10-plan009-u33
edge: 2026-07-10-plan009-u2 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u20
title: P9-U20: Step-0 cleanup of large backtest drivers
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan009-u1 -[hard-blocker]-> 2026-07-10-plan009-u20
edge: 2026-07-10-plan009-u20 -[hard-blocker]-> 2026-07-10-plan009-u34
edge: 2026-07-10-plan009-u20 -[hard-blocker]-> 2026-07-10-plan009-u39
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan009-u20
edge: 2026-07-10-plan009-u20 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u21
title: P9-U21: Shared causal execution and corpus services
state: backlog (epoch 0)
events: 6
edge: 2026-07-10-plan008-u16 -[hard-blocker]-> 2026-07-10-plan009-u21
edge: 2026-07-10-plan008-u17 -[hard-blocker]-> 2026-07-10-plan009-u21
edge: 2026-07-10-plan008-u18 -[hard-blocker]-> 2026-07-10-plan009-u21
edge: 2026-07-10-plan008-u19 -[hard-blocker]-> 2026-07-10-plan009-u21
edge: 2026-07-10-plan009-u21 -[hard-blocker]-> 2026-07-10-plan009-u22
edge: 2026-07-10-plan009-u21 -[hard-blocker]-> 2026-07-10-plan009-u23
edge: 2026-07-10-plan009-u21 -[hard-blocker]-> 2026-07-10-plan009-u24
edge: 2026-07-10-plan009-u40 -[hard-blocker]-> 2026-07-10-plan009-u21
edge: 2026-07-10-plan009-u21 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u22
title: P9-U22: Shared parity and projection services
state: backlog (epoch 0)
events: 9
edge: 2026-07-10-plan009-u13 -[hard-blocker]-> 2026-07-10-plan009-u22
edge: 2026-07-10-plan009-u21 -[hard-blocker]-> 2026-07-10-plan009-u22
edge: 2026-07-10-plan009-u22 -[hard-blocker]-> 2026-07-10-plan009-u23
edge: 2026-07-10-plan009-u22 -[hard-blocker]-> 2026-07-10-plan009-u24
edge: 2026-07-10-plan009-u22 -[hard-blocker]-> 2026-07-10-plan009-u30
edge: 2026-07-10-plan009-u22 -[hard-blocker]-> 2026-07-10-plan009-u35
edge: 2026-07-10-plan009-u22 -[hard-blocker]-> 2026-07-10-plan009-u38
edge: 2026-07-10-plan009-u22 -[hard-blocker]-> 2026-07-10-plan009-u41
edge: 2026-07-10-plan009-u34 -[hard-blocker]-> 2026-07-10-plan009-u22
edge: 2026-07-10-plan009-u22 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u23
title: P9-U23: Thin backtest and dispatcher CLI adapters
state: backlog (epoch 0)
events: 7
edge: 2026-07-10-plan009-u19 -[hard-blocker]-> 2026-07-10-plan009-u23
edge: 2026-07-10-plan009-u21 -[hard-blocker]-> 2026-07-10-plan009-u23
edge: 2026-07-10-plan009-u22 -[hard-blocker]-> 2026-07-10-plan009-u23
edge: 2026-07-10-plan009-u23 -[hard-blocker]-> 2026-07-10-plan009-u24
edge: 2026-07-10-plan009-u23 -[hard-blocker]-> 2026-07-10-plan009-u31
edge: 2026-07-10-plan009-u23 -[hard-blocker]-> 2026-07-10-plan009-u36
edge: 2026-07-10-plan009-u23 -[hard-blocker]-> 2026-07-10-plan009-u45c
edge: 2026-07-10-plan009-u34 -[hard-blocker]-> 2026-07-10-plan009-u23
edge: 2026-07-10-plan009-u41 -[hard-blocker]-> 2026-07-10-plan009-u23
edge: 2026-07-10-plan009-u23 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u24
title: P9-U24: Driver and diagnostic deletion gate
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan009-u21 -[hard-blocker]-> 2026-07-10-plan009-u24
edge: 2026-07-10-plan009-u22 -[hard-blocker]-> 2026-07-10-plan009-u24
edge: 2026-07-10-plan009-u23 -[hard-blocker]-> 2026-07-10-plan009-u24
edge: 2026-07-10-plan009-u41 -[hard-blocker]-> 2026-07-10-plan009-u24
edge: 2026-07-10-plan009-u24 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u25
title: P9-U25: Step-0 cleanup of live daemon and prewarm
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan008-u18 -[hard-blocker]-> 2026-07-10-plan009-u25
edge: 2026-07-10-plan009-u1 -[hard-blocker]-> 2026-07-10-plan009-u25
edge: 2026-07-10-plan009-u25 -[hard-blocker]-> 2026-07-10-plan009-u26
edge: 2026-07-10-plan009-u25 -[hard-blocker]-> 2026-07-10-plan009-u27
edge: 2026-07-10-plan009-u25 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u26
title: P9-U26: Thin live runtime composition
state: backlog (epoch 0)
events: 6
edge: 2026-07-10-plan008-u18 -[hard-blocker]-> 2026-07-10-plan009-u26
edge: 2026-07-10-plan009-u25 -[hard-blocker]-> 2026-07-10-plan009-u26
edge: 2026-07-10-plan009-u26 -[hard-blocker]-> 2026-07-10-plan009-u28
edge: 2026-07-10-plan009-u26 -[hard-blocker]-> 2026-07-10-plan009-u42m
edge: 2026-07-10-plan009-u26 -[hard-blocker]-> 2026-07-10-plan009-u43a
edge: 2026-07-10-plan009-u26 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u27
title: P9-U27: One checkpoint and prewarm service
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan008-u14 -[hard-blocker]-> 2026-07-10-plan009-u27
edge: 2026-07-10-plan008-u15 -[hard-blocker]-> 2026-07-10-plan009-u27
edge: 2026-07-10-plan009-u16 -[hard-blocker]-> 2026-07-10-plan009-u27
edge: 2026-07-10-plan009-u25 -[hard-blocker]-> 2026-07-10-plan009-u27
edge: 2026-07-10-plan009-u27 -[hard-blocker]-> 2026-07-10-plan009-u35
edge: 2026-07-10-plan009-u27 -[hard-blocker]-> 2026-07-10-plan009-u37
edge: 2026-07-10-plan009-u27 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u28
title: P9-U28: Step-0 cleanup of delivery persistence
state: backlog (epoch 0)
events: 6
edge: 2026-07-10-plan009-u2 -[hard-blocker]-> 2026-07-10-plan009-u28
edge: 2026-07-10-plan009-u26 -[hard-blocker]-> 2026-07-10-plan009-u28
edge: 2026-07-10-plan009-u28 -[hard-blocker]-> 2026-07-10-plan008-u33
edge: 2026-07-10-plan009-u28 -[hard-blocker]-> 2026-07-10-plan009-u29
edge: 2026-07-10-plan009-u28 -[hard-blocker]-> 2026-07-10-plan009-u35
edge: 2026-07-10-plan009-u28 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u29
title: P9-U29: Signal-router and reconciliation acceptance
state: backlog (epoch 0)
events: 7
edge: 2026-07-10-plan008-u33 -[hard-blocker]-> 2026-07-10-plan009-u29
edge: 2026-07-10-plan009-u28 -[hard-blocker]-> 2026-07-10-plan009-u29
edge: 2026-07-10-plan009-u29 -[hard-blocker]-> 2026-07-10-plan009-u35
edge: 2026-07-10-plan009-u29 -[hard-blocker]-> 2026-07-10-plan009-u37
edge: 2026-07-10-plan009-u29 -[hard-blocker]-> 2026-07-10-plan009-u38
edge: 2026-07-10-plan009-u29 -[hard-blocker]-> 2026-07-10-plan009-u44
edge: 2026-07-10-plan009-u33 -[hard-blocker]-> 2026-07-10-plan009-u29
edge: 2026-07-10-plan009-u29 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u3
title: P9-U3: Canonical identity foundation
state: merged (epoch 0)
events: 14
edge: 2026-07-10-plan009-u2 -[hard-blocker]-> 2026-07-10-plan009-u3
edge: 2026-07-10-plan009-u3 -[hard-blocker]-> 2026-07-10-plan002-u5
edge: 2026-07-10-plan009-u3 -[hard-blocker]-> 2026-07-10-plan003-u11
edge: 2026-07-10-plan009-u3 -[hard-blocker]-> 2026-07-10-plan004-u6
edge: 2026-07-10-plan009-u3 -[hard-blocker]-> 2026-07-10-plan009-u16
edge: 2026-07-10-plan009-u3 -[hard-blocker]-> 2026-07-10-plan009-u30
edge: 2026-07-10-plan009-u3 -[hard-blocker]-> 2026-07-10-plan009-u4
edge: 2026-07-10-plan009-u3 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u30
title: P9-U30: Persistence identity-boundary convergence
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan009-u22 -[hard-blocker]-> 2026-07-10-plan009-u30
edge: 2026-07-10-plan009-u3 -[hard-blocker]-> 2026-07-10-plan009-u30
edge: 2026-07-10-plan009-u30 -[hard-blocker]-> 2026-07-10-plan009-u31
edge: 2026-07-10-plan009-u30 -[hard-blocker]-> 2026-07-10-plan009-u36
edge: 2026-07-10-plan009-u35 -[hard-blocker]-> 2026-07-10-plan009-u30
edge: 2026-07-10-plan009-u4 -[hard-blocker]-> 2026-07-10-plan009-u30
edge: 2026-07-10-plan009-u30 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u31
title: P9-U31: Frontend, script, tool, and CLI consumer migration
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan009-u23 -[hard-blocker]-> 2026-07-10-plan009-u31
edge: 2026-07-10-plan009-u30 -[hard-blocker]-> 2026-07-10-plan009-u31
edge: 2026-07-10-plan009-u36 -[hard-blocker]-> 2026-07-10-plan009-u31
edge: 2026-07-10-plan009-u31 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u32a
title: P9-U32A: Final structural deletion and release-candidate freeze
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan009-u32a -[hard-blocker]-> 2026-07-10-plan009-u42b
edge: 2026-07-10-plan009-u46h -[hard-blocker]-> 2026-07-10-plan009-u32a
edge: 2026-07-10-plan009-u32a -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u32b
title: P9-U32B: Final read-only program proof and exact-final-SHA rerun
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan009-u46 -[hard-blocker]-> 2026-07-10-plan009-u32b
edge: 2026-07-10-plan009-u32b -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u33
title: P9-U33: Just-in-time seed and hybrid-producer cleanup
state: merged (epoch 0)
events: 10
edge: 2026-07-10-plan009-u2 -[hard-blocker]-> 2026-07-10-plan009-u33
edge: 2026-07-10-plan009-u33 -[hard-blocker]-> 2026-07-10-plan009-u16
edge: 2026-07-10-plan009-u33 -[hard-blocker]-> 2026-07-10-plan009-u29
edge: 2026-07-10-plan008 -[soft-ordering]-> 2026-07-10-plan009-u33
edge: 2026-07-10-plan009-u33 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u34
title: P9-U34: Step-0 cleanup of driver and CLI services
state: merged (epoch 0)
events: 12
edge: 2026-07-10-plan009-u20 -[hard-blocker]-> 2026-07-10-plan009-u34
edge: 2026-07-10-plan009-u34 -[hard-blocker]-> 2026-07-10-plan009-u22
edge: 2026-07-10-plan009-u34 -[hard-blocker]-> 2026-07-10-plan009-u23
edge: 2026-07-10-plan009-u34 -[hard-blocker]-> 2026-07-10-plan009-u37
edge: 2026-07-10-plan009-u34 -[hard-blocker]-> 2026-07-10-plan009-u39
edge: 2026-07-10-plan009-u34 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u35
title: P9-U35: Step-0 cleanup of persistence, audit, and data
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan009-u22 -[hard-blocker]-> 2026-07-10-plan009-u35
edge: 2026-07-10-plan009-u27 -[hard-blocker]-> 2026-07-10-plan009-u35
edge: 2026-07-10-plan009-u28 -[hard-blocker]-> 2026-07-10-plan009-u35
edge: 2026-07-10-plan009-u29 -[hard-blocker]-> 2026-07-10-plan009-u35
edge: 2026-07-10-plan009-u35 -[hard-blocker]-> 2026-07-10-plan009-u30
edge: 2026-07-10-plan009-u35 -[hard-blocker]-> 2026-07-10-plan009-u38
edge: 2026-07-10-plan009-u35 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u36
title: P9-U36: Step-0 cleanup of external consumers
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan009-u23 -[hard-blocker]-> 2026-07-10-plan009-u36
edge: 2026-07-10-plan009-u30 -[hard-blocker]-> 2026-07-10-plan009-u36
edge: 2026-07-10-plan009-u36 -[hard-blocker]-> 2026-07-10-plan009-u31
edge: 2026-07-10-plan009-u36 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u37
title: P9-U37: Live operational CLI adapters
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan009-u27 -[hard-blocker]-> 2026-07-10-plan009-u37
edge: 2026-07-10-plan009-u29 -[hard-blocker]-> 2026-07-10-plan009-u37
edge: 2026-07-10-plan009-u34 -[hard-blocker]-> 2026-07-10-plan009-u37
edge: 2026-07-10-plan009-u37 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u38
title: P9-U38: Audit projection convergence
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan009-u22 -[hard-blocker]-> 2026-07-10-plan009-u38
edge: 2026-07-10-plan009-u29 -[hard-blocker]-> 2026-07-10-plan009-u38
edge: 2026-07-10-plan009-u35 -[hard-blocker]-> 2026-07-10-plan009-u38
edge: 2026-07-10-plan009-u38 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u39
title: P9-U39: Just-in-time cleanup of outcome and scaling drivers
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan009-u20 -[hard-blocker]-> 2026-07-10-plan009-u39
edge: 2026-07-10-plan009-u34 -[hard-blocker]-> 2026-07-10-plan009-u39
edge: 2026-07-10-plan009-u39 -[hard-blocker]-> 2026-07-10-plan009-u40
edge: 2026-07-10-plan009-u39 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u4
title: P9-U4: Event, trade, and replay identity cutover
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan009-u3 -[hard-blocker]-> 2026-07-10-plan009-u4
edge: 2026-07-10-plan009-u4 -[hard-blocker]-> 2026-07-10-plan009-u17
edge: 2026-07-10-plan009-u4 -[hard-blocker]-> 2026-07-10-plan009-u30
edge: 2026-07-10-plan009-u4 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u40
title: P9-U40: Indexed historical outcome resolution
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan008-u16 -[hard-blocker]-> 2026-07-10-plan009-u40
edge: 2026-07-10-plan008-u17 -[hard-blocker]-> 2026-07-10-plan009-u40
edge: 2026-07-10-plan008-u18 -[hard-blocker]-> 2026-07-10-plan009-u40
edge: 2026-07-10-plan008-u19 -[hard-blocker]-> 2026-07-10-plan009-u40
edge: 2026-07-10-plan009-u16 -[hard-blocker]-> 2026-07-10-plan009-u40
edge: 2026-07-10-plan009-u19 -[hard-blocker]-> 2026-07-10-plan009-u40
edge: 2026-07-10-plan009-u39 -[hard-blocker]-> 2026-07-10-plan009-u40
edge: 2026-07-10-plan009-u40 -[hard-blocker]-> 2026-07-10-plan009-u21
edge: 2026-07-10-plan009-u40 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u41
title: P9-U41: End-to-end backtest scaling certificate
state: backlog (epoch 0)
events: 9
edge: 2026-07-10-plan008-u41 -[hard-blocker]-> 2026-07-10-plan009-u41
edge: 2026-07-10-plan009-u22 -[hard-blocker]-> 2026-07-10-plan009-u41
edge: 2026-07-10-plan009-u41 -[hard-blocker]-> 2026-07-10-plan009-u23
edge: 2026-07-10-plan009-u41 -[hard-blocker]-> 2026-07-10-plan009-u24
edge: 2026-07-10-plan009-u41 -[hard-blocker]-> 2026-07-10-plan009-u42a
edge: 2026-07-10-plan009-u41 -[hard-blocker]-> 2026-07-10-plan009-u42m
edge: 2026-07-10-plan009-u41 -[hard-blocker]-> 2026-07-10-plan009-u45c
edge: 2026-07-10-plan009-u41 -[hard-blocker]-> 2026-07-10-plan009-u46
edge: 2026-07-10-plan009-u41 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u42a
title: P9-U42A: Freeze provisional capacity and LOC budgets
state: backlog (epoch 0)
events: 6
edge: 2026-07-10-plan009-u41 -[hard-blocker]-> 2026-07-10-plan009-u42a
edge: 2026-07-10-plan009-u42a -[hard-blocker]-> 2026-07-10-plan009-u43b
edge: 2026-07-10-plan009-u42a -[hard-blocker]-> 2026-07-10-plan009-u44
edge: 2026-07-10-plan009-u42a -[hard-blocker]-> 2026-07-10-plan009-u45c
edge: 2026-07-10-plan009-u42m -[hard-blocker]-> 2026-07-10-plan009-u42a
edge: 2026-07-10-plan009-u42a -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u42b
title: P9-U42B: Measure and admit the implemented final architecture
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan009-u32a -[hard-blocker]-> 2026-07-10-plan009-u42b
edge: 2026-07-10-plan009-u42b -[hard-blocker]-> 2026-07-10-plan009-u46
edge: 2026-07-10-plan009-u42b -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u42m
title: P9-U42M: Commit the canonical fleet and data-coverage manifest
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan009-u19 -[hard-blocker]-> 2026-07-10-plan009-u42m
edge: 2026-07-10-plan009-u26 -[hard-blocker]-> 2026-07-10-plan009-u42m
edge: 2026-07-10-plan009-u41 -[hard-blocker]-> 2026-07-10-plan009-u42m
edge: 2026-07-10-plan009-u42m -[hard-blocker]-> 2026-07-10-plan009-u42a
edge: 2026-07-10-plan009-u42m -[hard-blocker]-> 2026-07-10-plan009-u43a
edge: 2026-07-10-plan009-u42m -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u43a
title: P9-U43A: Publish replayable venue-source continuity
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan009-u26 -[hard-blocker]-> 2026-07-10-plan009-u43a
edge: 2026-07-10-plan009-u42m -[hard-blocker]-> 2026-07-10-plan009-u43a
edge: 2026-07-10-plan009-u43a -[hard-blocker]-> 2026-07-10-plan009-u43b
edge: 2026-07-10-plan009-u43a -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u43b
title: P9-U43B: Implement authenticated sequence-safe feed IPC
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan009-u42a -[hard-blocker]-> 2026-07-10-plan009-u43b
edge: 2026-07-10-plan009-u43a -[hard-blocker]-> 2026-07-10-plan009-u43b
edge: 2026-07-10-plan009-u43b -[hard-blocker]-> 2026-07-10-plan009-u44
edge: 2026-07-10-plan009-u43b -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u44
title: P9-U44: Fleet supervisor and persistence admission
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan009-u29 -[hard-blocker]-> 2026-07-10-plan009-u44
edge: 2026-07-10-plan009-u42a -[hard-blocker]-> 2026-07-10-plan009-u44
edge: 2026-07-10-plan009-u43b -[hard-blocker]-> 2026-07-10-plan009-u44
edge: 2026-07-10-plan009-u44 -[hard-blocker]-> 2026-07-10-plan009-u46h
edge: 2026-07-10-plan009-u44 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u45
title: P9-U45: Global instrument-year scheduler
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan009-u45 -[hard-blocker]-> 2026-07-10-plan009-u46h
edge: 2026-07-10-plan009-u45c -[hard-blocker]-> 2026-07-10-plan009-u45
edge: 2026-07-10-plan009-u45 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u45c
title: P9-U45C: Step-0 cleanup of existing chunked-year commands
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan009-u23 -[hard-blocker]-> 2026-07-10-plan009-u45c
edge: 2026-07-10-plan009-u41 -[hard-blocker]-> 2026-07-10-plan009-u45c
edge: 2026-07-10-plan009-u42a -[hard-blocker]-> 2026-07-10-plan009-u45c
edge: 2026-07-10-plan009-u45c -[hard-blocker]-> 2026-07-10-plan009-u45
edge: 2026-07-10-plan009-u45c -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u46
title: P9-U46: Hundred-instrument live and backtest certificate
state: backlog (epoch 0)
events: 4
edge: 2026-07-10-plan009-u41 -[hard-blocker]-> 2026-07-10-plan009-u46
edge: 2026-07-10-plan009-u42b -[hard-blocker]-> 2026-07-10-plan009-u46
edge: 2026-07-10-plan009-u46 -[hard-blocker]-> 2026-07-10-plan009-u32b
edge: 2026-07-10-plan009-u46h -[hard-blocker]-> 2026-07-10-plan009-u46
edge: 2026-07-10-plan009-u46 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u46h
title: P9-U46H: Add the paper-only certificate harness
state: backlog (epoch 0)
events: 5
edge: 2026-07-10-plan009-u44 -[hard-blocker]-> 2026-07-10-plan009-u46h
edge: 2026-07-10-plan009-u45 -[hard-blocker]-> 2026-07-10-plan009-u46h
edge: 2026-07-10-plan009-u46h -[hard-blocker]-> 2026-07-10-plan009-u32a
edge: 2026-07-10-plan009-u46h -[hard-blocker]-> 2026-07-10-plan009-u46
edge: 2026-07-10-plan009-u46h -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u5
title: P9-U5: Step-0 cleanup of concept routing
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan009-u1 -[hard-blocker]-> 2026-07-10-plan009-u5
edge: 2026-07-10-plan009-u5 -[hard-blocker]-> 2026-07-10-plan009-u6
edge: 2026-07-10-plan009-u5 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u6
title: P9-U6: Static concept catalog
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan009-u5 -[hard-blocker]-> 2026-07-10-plan009-u6
edge: 2026-07-10-plan009-u6 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u7
title: P9-U7: Step-0 cleanup of model registry and relations
state: merged (epoch 0)
events: 8
edge: 2026-07-10-plan009-u1 -[hard-blocker]-> 2026-07-10-plan009-u7
edge: 2026-07-10-plan009-u7 -[hard-blocker]-> 2026-07-10-plan009-u8
edge: 2026-07-10-plan009-u7 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u8
title: P9-U8: Model catalog and protocol collapse
state: merged (epoch 0)
events: 12
edge: 2026-07-10-plan009-u7 -[hard-blocker]-> 2026-07-10-plan009-u8
edge: 2026-07-10-plan009-u8 -[hard-blocker]-> 2026-07-10-plan009-u19
edge: 2026-07-10-plan009-u8 -[hard-blocker]-> 2026-07-10-plan009-u9
edge: 2026-07-10-plan009-u8 -[spawned-from]-> 2026-07-10-plan009

## 2026-07-10-plan009-u9
title: P9-U9: Relation and qualifier ownership correction
state: backlog (epoch 0)
events: 3
edge: 2026-07-10-plan009-u8 -[hard-blocker]-> 2026-07-10-plan009-u9
edge: 2026-07-10-plan009-u9 -[spawned-from]-> 2026-07-10-plan009

## canon-pin-escalation
title: USER escalation: canon 184.358s vs 180s pin overage (conditional: fires if COW4 pinned=FAIL at-or-below canon parity)
state: backlog (epoch 0)
events: 1
edge: cu8-cow4 -[hard-blocker]-> canon-pin-escalation

## cu8-cow-rereview
title: COW re-review by lane 243 (scope via range-diff at dispatch; old anchor cdc832c5c stale after rebase)
state: dispatchable (epoch 0)
events: 3
edge: cu8-cow4 -[hard-blocker]-> cu8-cow-rereview
edge: cu8-cow-rereview -[soft-ordering]-> 2026-07-10-plan008

## cu8-cow4
title: CU8 COW round 4: share unchanged structural publications by reference (restore_validation.py:83), pinned=PASS bar
state: in-stage (epoch 0)
events: 11
edge: cu8-cow4 -[hard-blocker]-> canon-pin-escalation
edge: cu8-cow4 -[hard-blocker]-> cu8-cow-rereview
edge: cu8-cow4 -[hard-blocker]-> phase3-queue
edge: cu8-cow4 -[soft-ordering]-> 2026-07-10-plan008

## phase3-queue
title: Phase 3 reserve queue (lanes 242/303/279/299/300), gated on CU8 G1
state: backlog (epoch 0)
events: 1
edge: cu8-cow4 -[hard-blocker]-> phase3-queue

## findings
none
