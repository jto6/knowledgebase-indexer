# Knowledge Base System — Design Principles and Decisions

Status: Draft / in active design. Started 2026-06-07.

This document captures the architecture, the principles behind it, and the key
decisions (with rationale) for a personal knowledge base system that is useful
both to a human (Jon) and to Claude Code.

It sits *above* `kbi_PRD.md`. The PRD specifies the indexer engine (the thing
that reads many files and emits navigation views); this document specifies the
larger system the indexer serves, and therefore drives future PRD extensions
(see "Implications for kbi").

BSFL (`/home/jon/dev/BSFL`) is the **first instance / proving ground**, not the
target. The system is intended to generalize across spiritual, personal-
development, financial, technical, and any other research domains.

## 1. Problem and Goals

The knowledge lives as large collections of source material (PDFs, docs, notes)
scattered across many directories. Two consumers need fast, high-signal access
to its essence:

- **Human review (purpose #1).** The mind holds a limited working set. Jon wants
  a periodically-reviewable *index* of what he has: the key concepts of each
  source at a glance, with a link back to the full material to dig deeper. What
  he reviews is the generated index, not the individual cards that feed it.
- **Claude / agent retrieval (purpose #2).** Claude Code — especially the
  advisory council members (e.g. Rev. Samuel Grace, the pastor, over BSFL) —
  needs to find and pull relevant knowledge for the current context, with low
  token cost and fast search.

Both purposes are about *finding* knowledge and knowing it exists. Neither makes
a card the place to read or study a source: a summary meant for reading is an
ordinary document outside `.kb/` (see §2.1 and D24).

## 2. Core Architecture — Three Layers

The recurring "centralized vs. distributed" tension dissolves once three layers
that were being conflated are separated:

| Layer          | Artifact                                             | Lives where                     | Maintained how                 |
|----------------|------------------------------------------------------|---------------------------------|--------------------------------|
| **1. Card**    | One distillate per source item (lesson, paper, note) | Distributed — beside its source | Authored (via distill tooling) |
| **2. Shelf**   | Per-consumer index of cards (per area, per domain)   | Anywhere it is consumed         | Generated (a view)             |
| **3. Catalog** | Cross-domain navigational map + tag/term indexes     | Centralized (in kbi)            | Generated (by kbi)             |

The unifying rule: **the source of truth is always distributed and co-located;
everything centralized is *generated* from it.** A hand-maintained central
database is the thing to avoid — it duplicates content and goes stale silently.
A *derived* central index can never be wrong for long, because it is rebuilt.

### 2.1 Two Systems: Indexing and Cards

Two separate concerns work together here:

- **The indexer (`kbi`) indexes knowledge.** It finds files across the file
  system and generates navigational indexes from them, through a handler per
  supported format. It does not need cards: it can index markdown and mind maps
  directly.
- **The card system (`/kb-card`) summarizes knowledge for indexing.** It writes
  short distillations, at a configurable granularity, into `.kb/` directories
  beside their sources. Cards are plain markdown and can be searched without an
  index.

They meet in three places:

- **Card handler.** `kbi` recognizes `*.kb.md` as its own type and can build an
  index from cards alone, which is a more effective index than one built from
  raw content (D12).
- **Card refresh.** `kbi --update-cards` detects new, changed, and deleted
  sources and runs `/kb-card` on the affected directories. `/kb-card` still
  writes the cards.
- **Bookkeeping helpers.** `/kb-card` calls `kbi hash` and `kbi manifest-sync`
  so that hashing has one owner (D23).

Writing a summary for someone to read is a third concern, and belongs to neither
system (D24).

## 3. Design Principles

These are the load-bearing rules. Decisions below are applications of them.

- **P1 — Distributed truth, centralized derived views.** Authored content (cards)
  is co-located with its source. Anything central is generated and rebuildable,
  never a second source of truth.
- **P2 — Generated artifacts are free to live anywhere, in any number.** A shelf
  is a *view* (a query result), so it may be materialized wherever a consumer
  wants it, in multiple copies, without duplication risk.
- **P3 — Synthesis before retrieval.** A card is a lossy, judgment-laden
  *distillation* (core principles + best quotes), not raw text. This is the one
  thing no search engine provides, and it is what makes the index worth
  reviewing (purpose #1).
  Retrieval (search) is recall; it sits on top of synthesis, never replaces it.
- **P4 — Bottom-up vocabularies, groomed not authored.** Tags and terms are born
  on cards, reconciled against what already exists at authoring time, and
  periodically consolidated by tooling that *proposes* merges for approval.
  Curation effort scales with vocabulary *drift*, not corpus *size*.
- **P5 — Plain-text durability.** Cards and indexes are markdown: greppable,
  diffable, git-versioned, portable, and they survive tooling changes. Opaque
  infrastructure (e.g. a vector store) is added only when measured, and never as
  the foundation.
- **P6 — Earn your place (anti-clutter).** Every schema field and every artifact
  must be consumed by a renderer, a tool, or a human follow-link. Unused
  structure is removed.
- **P7 — Consumers pull; the KB never pushes.** A consumer (council member,
  project, ad-hoc session) subscribes by *referencing* a domain's index. This is
  one uniform mechanism for all consumers.
- **P8 — Readable surface over a stable anchor.** Identity is a stable opaque
  anchor; humans interact through readable aliases and surface text. Renames are
  a tooling operation, not a manual hazard.
- **P9 — One model, many renderers.** The indexer computes one index model and
  renders it multiple ways (human mind map, Claude markdown, per-domain slices).

## 4. Key Decisions

Each decision records the choice and why; supersessions are noted in the addenda.

- **D1 — Three-layer model (card / shelf / catalog).** See §2. Resolves the
  centralized-vs-distributed question by layer rather than globally. (P1, P2)
- **D2 — Cards live in a per-directory `.kb/` folder.** Each source directory
  gets its own hidden `.kb/` holding that item's card(s). Chosen over both a
  visible co-located file (clutter) and a single top-level mirrored tree (a
  parallel structure to keep in sync). The card never separates from its source,
  the link-back is a relative path, and there is no second tree to maintain;
  when a folder moves, its `.kb/` rides along. (P1, P6)
- **D3 — Card identity is a stable UUID, with an optional human slug alias.**
  `id` is an immortal UUID (never changes, never reused) that everything resolves
  to. `slug` is a mutable, readable alias for the places UUIDs hurt readability
  (frontmatter cross-refs). Inline links carry surface text — `[[target|surface
  text]]` — so prose stays readable regardless of the target form. A `rename`
  tool updates references; stale slugs may remain as redirects. (P8)
- **D4 — Two link tiers.** `builds_on` (frontmatter, card → card) expresses coarse
  prerequisite/foundation structure. Inline `[[term]]` links express fine-grained
  Wikipedia-style "defined over there" references, resolved via a term index
  (term → canonical defining card). Deep sub-anchor links (`[[id#term]]`) are
  deferred. (P4, P8)
- **D5 — Tags and terms are bottom-up and groomed.** No top-down master
  vocabulary is authored. Authoring reconciles against existing tags/terms
  (reuse > invent); a `consolidate` tool aggregates across all cards and proposes
  synonym/near-duplicate merges for approval. Each domain is *seeded* with ~10–15
  anchor tags so early cards have something to reconcile against. (P4)
- **D6 — Profiles separate "what to distill" from "how."** A profile = distill
  level + quotes on/off (+ which seed vocabulary). Many domains map to one
  profile (e.g. `spiritual` and `personal-dev` both use the quotes profile;
  `technical` uses no quotes). (P6)
- **D7 — Domains are declared per-area, not decreed centrally.** Each area
  declares its `domain` in its `.kb/kb.yml`; the union of declarations *is* the
  domain vocabulary. Domains are few and slow-changing, so bottom-up declaration
  suffices. `domain → profile` is many-to-one; `domain → consumer` is
  many-to-many. (P4, P7)
- **D8 — Two config tiers.** The **central kbi config** declares *which roots are
  in the catalog* (the registry of knowledge bases / index scope). The
  **per-area `.kb/kb.yml`** declares that area's `domain`, `profile`, `seed_tags`,
  and `draws_on`. (P1, P7)
- **D9 — Uniform subscription model.** Consumers pull from a domain's index slice
  published at a predictable path (e.g. `~/dev/kb/index/<domain>.md`). Modes:
  persistent (a project's `CLAUDE.md` references the slice + a retrieval
  protocol), declared (an area's `kb.yml` `draws_on:` lists upstream domains, and
  tooling generates the `CLAUDE.md` stanza), and ad-hoc (an in-session pointer,
  or a future `/kb-use <domain>` command). Council members are just one kind of
  consumer. (P7)
- **D10 — Retrieval default is native grep/read over curated cards + slices.**
  Over a distilled, well-tagged card set, Claude Code's native lexical retrieval
  is high-signal enough to be the default. No vector store unless a recall gap is
  measured; if added, it embeds the *cards* (and optionally sources), runs
  locally, and sits on top of the card layer. (P3, P5) — see Addendum A.
- **D11 — `/kb-import` is retired.** Built around old Claude Code limits, it was
  superseded by cards + native source reading; its one residual role (archiving
  volatile remote URLs) is now fulfilled by `/distill -save` (D15). The
  command has been removed. (P6) — see Addenda D and G.
- **D12 — Catalog scope is the set of enabled built-in *types*; a card is a
  type.** Handlers are built into kbi (they are not config); the config only
  selects which built-in types to index via `types: {include|exclude: [...]}`
  over the names `card` (`.kb.md`), `markdown` (`.md`/`.markdown`), `freeplane`
  (`.mm`). Each file is classified by its **most-specific** type, then indexed
  iff that type is enabled — so `*.kb.md` is always a `card`, never a stray
  `markdown`. One engine serves two profiles by configuration alone: a
  **card-only catalog** (`types: {include: [card]}` → distilled, cross-repo) and
  a **deep within-repo index** (`types: {exclude: [card]}` → raw content without
  the summaries; or omit `types` for everything). (P9, D2) — superseded the
  `file_types` map of Addendum F; see D17. *(Implemented in increment A; refined
  by the `file_types`→`types` refactor, D17.)*
- **D13 — Central catalog home is `~/dev/kb/`; slices live at
  `~/dev/kb/index/<domain>.md`.** kbi's markdown renderer writes per-domain slices
  to this predictable path so any consumer can subscribe. The retrieval protocol
  is defined once in the council `CLAUDE.md`; each council member's `CLAUDE.md`
  declares only which slice(s) it subscribes to — the protocol is generic, the
  subscription is per-member. Because Claude Code loads `CLAUDE.md` up the
  directory tree, a member-only session still inherits the shared protocol.
  (P2, P7, D9) *(Implemented when wiring the pastor; resolves the §8 slice-home
  question.)*
- **D14 — Card granularity is adaptive-first with declarative override, and the
  boundary decisions are persisted per directory in `segmentation.yml`.** A card
  should be one cohesive, self-contained, bounded topic — the unit at which
  distillation stays faithful and retrieval stays precise. Granularity is a
  *cut* across the source hierarchy (repo → directory → file → section);
  `/kb-card` *proposes* the cut by content analysis, and the optional
  `card_unit` / `card_split` / `card_density` keys in `kb.yml` (inherited per
  subtree) override the proposal where the author wants control, including how
  *deep* to partition (a `-cards N` ceiling never invents topics to fill a
  quota), with non-uniform per-section depth recorded in `segmentation.yml`.
  Reviewed boundaries are recorded in a per-directory `.kb/segmentation.yml`
  manifest (the realized record, not a forward plan); re-runs **reconcile**
  against it — refreshing drifted content, escalating boundaries that no longer
  resolve, and flagging orphans — so decisions are refined, never redone. The
  manifest is named for what it carries (segmentation state — `scope.signature`,
  `locked`, `source_hash`, `density`, `density_overrides`); it is *not* a card
  index (the cards themselves and `ls *.kb.md` already provide that).
  (P3, P4) — see §6.4. Renamed from `cards.yml` by D21.
- **D15 — `/kb-card` works on local files only; `/distill -save` brings remote
  sources in.** A card cannot be co-located with a remote source (a YouTube URL
  has no local home). `/distill -save <url>` therefore saves a visible local
  original first (a video's **transcript**, a web page's text, or the PDF itself),
  writes a readable `<stem>.summary.md` beside it (D24), and then runs `/kb-card`
  on the original. From there the original is an ordinary document in an ordinary
  directory. The card is distilled from the original, never from the summary,
  which would make it a summary of a summary. The summary gets no card of its own
  (`*.summary.md` is a built-in source exclude), because two cards for one item
  would compete in the index; the card links to it through its `summary` field.
  The card's `source` still lists the **URL first** (canonical "dig deeper") and
  the local original second. Two tiers of truth: the local original is the
  *operational* source of truth (what every automated step reads); the URL is the
  *canonical* one (human/Claude fallback). `meta.capture` records fidelity
  (`transcript` or `transcript+visual`). *(Amended 2026-12-27: `/kb-card <url>`
  used to do the capture itself, which left the card holding the only summary and
  made the card system responsible for acquiring content.)* (P1, P3, P5, D24) —
  see Addendum G.
- **D16 — `output.format` selects only serialization; the model is one superset,
  partitioned by domain.** Handlers populate a single render-independent model
  (the superset of what they can encode); a renderer emits *every* non-empty,
  non-suppressed view in its format. This realigns the code with P9 — the prior
  build wrongly let the *format* pick the model (freeplane→four views,
  markdown→card records). **Domain** partitions the model, conditionally: a `none`
  bucket holds domainless files when some files have a domain, and the partition
  layer is absent when no file does. Partitioning is overridable via
  `output.partition_by_domain` (`auto|on|off`) — `off` forces a single flat index
  (e.g. a deep index incidentally spanning a domained tree). A non-card file's
  domain is the nearest
  `kb.yml` domain (kbi reads `kb.yml` only for that one field). Every view is a
  **key → file-location** mapping — no content duplication; the content lives in
  the linked file, read on open. Views: File System, Keyword, Word (generic), Tag
  (freeplane node-tags or card frontmatter), and the card-only Dependencies
  (`builds_on`) and Glossary (`defines`). Emission is governed by
  `output.views.<view>: auto|on|off` (default include-if-data, except the word
  index — verbose and redundant for agents that can grep — which defaults on for
  freeplane, off for markdown). Freeplane serializes views as branches (domains at
  the top); markdown writes `INDEX.md` plus one `<domain>.md` per domain (or views
  inlined into `INDEX.md` when unpartitioned), each led by a file-type-agnostic
  how-to header. (P9) — see §7.
- **D17 — Handlers are built in; `types` selects them by name (replaces
  `file_types`).** The earlier `file_types` map exposed handler internals
  (`extensions`, `handler` class) in user config and required brittle
  replace-vs-merge semantics (Addendum F). It is removed. kbi ships a fixed set
  of built-in types — `card` (`.kb.md`), `markdown` (`.md`/`.markdown`),
  `freeplane` (`.mm`) — and the config only **selects** them by name via
  `types: {include: [...]}` (whitelist) or `types: {exclude: [...]}` (blacklist);
  omit `types` to index all. Each file is classified by its **most-specific**
  built-in type (longest matching extension), then indexed iff that type is
  enabled. This makes `types: {exclude: [card]}` actually drop `.kb.md` files
  rather than letting them fall through to the `markdown` handler — the precise
  behavior the deep-index-without-summaries use needs. (P9, D2) — supersedes the
  `file_types` mechanism of D12/Addendum F.
- **D18 — kbi stamps its output with an invisible provenance marker and skips any
  file carrying it.** A generated index that lives inside a scanned tree would
  otherwise be re-ingested as source on the next run — self-recursion that
  inflates the index without adding information (a generated `.mm` is mostly a
  word index of *other* files' words). Every output kbi writes (`.mm` and `.md`)
  now carries the marker `<!-- kbi:generated v=N at=<UTC> -->`, and
  `discover_files` skips any file whose head contains the `kbi:generated` token.
  The marker is an XML/HTML **comment**: invisible in Freeplane and in rendered
  markdown, and tolerated by Freeplane's loader — it is placed just inside `<map>`
  (before the root node), the same position where Freeplane writes its own
  comment, so a round-trip through Freeplane is known-safe. The token never
  contains `--` (illegal inside an XML comment). Detection is by **content, not
  filename or structure**, so it is robust to renames, relocation, and *which*
  config produced the file (the configured `output.file` is still excluded
  separately as a cheap belt-and-suspenders). Transition: pre-marker outputs are
  not recognised until regenerated once with marker-writing code. (P9)
- **D19 — The config path is a required positional argument; no default-config
  fallback.** In practice every real run supplies a config, and the old optional
  `--config` plus a built-in default that silently indexed the current directory
  (`src/`, `docs/`, `.`) was a footgun — a bare `kbi.py` did something unexpected.
  The config is now a positional (`kbi.py <config.yml>`), and `load_config` raises
  rather than returning defaults when nothing is provided or discovered. The
  utility modes `--sample-config`/`--sample-keywords` (write a template and exit)
  still need no config, so the positional is `nargs='?'` with a post-parse "config
  required" check that runs only for an actual indexing run. `_get_default_config`
  is retained — it is the merge base for `_merge_with_defaults`, not a standalone
  fallback. Config auto-discovery (`./configs/kbi.yml`, `~/.config/kbi/…`) remains
  for library use. (P-usability)
- **D20 — The word index is opt-in (default off, not computed when off); ad-hoc
  search is a built-in `kbi search` over the indexed files.** The word index was
  always a workaround for "search within just the indexed files," and it is
  heavyweight — it tokenises every node of every file (the run that motivated this
  produced ~1.5M leaf entries and a 407 MB `.mm`). It now defaults **off for both
  renderers** (revising D16's freeplane-on default) and, crucially, is **not built
  at all** unless `output.views.word: on` — the modeler skips
  `extract_significant_words`, so disabling it saves the build time, not merely the
  output bytes. (This does not violate D16: format still does not pick the model; an
  explicitly-suppressed expensive view simply is not computed.) Replacing it,
  `kbi search <config> PATTERN [args]` resolves the exact indexed file set (same
  `types`, excludes, and the D18 generated-file skip) and runs **ripgrep**, falling
  back to **grep** — passing extra args through to the backend and mirroring its
  exit status. Search is on-demand and current, with nothing pre-materialised.
  The word-index code is retained for the rare opt-in case. (P9, P-usability)
- **D21 — File-level summary is an opt-in card role (`kind: file_summary`); the
  segmentation manifest is renamed to `segmentation.yml` and stays out of kbi's
  read surface.** When a single source produces multiple topic cards, the source
  as a whole still has an essence the section cards do not individually carry.
  That essence is captured as a card with frontmatter `kind: file_summary` —
  same `.kb.md` shape, same handler, same `.kb/` directory — rather than as a
  manifest entry, sidecar, or a new file type. The renderer recognizes the role
  from the frontmatter and treats the card as the FS-view file-node annotation
  (and not as a leaf). Topic cards are the default; file-summary cards are
  authored only when `kb.yml file_summary` (or `/kb-card -file-summary`)
  enables it *and* the source produces ≥2 topic cards (a lone topic card's own
  essence already serves as the file's summary, so no second card is written).
  Filename: the bare-stem slot `<stem>.kb.md` is reserved for the file-summary
  card; topic cards alongside one always take `<stem>.<section-slug>.kb.md`.
  At most one file-summary card per source.

  The companion rename — `cards.yml` → `segmentation.yml` — separates *what the
  file is* from *what it superficially looked like*. The manifest is not a card
  index (the cards themselves provide that, plus `ls *.kb.md`); it is the
  persistent record of segmentation state that has no other home: `scope.signature`,
  `locked`, `source_hash`, `density`, `density_overrides`. That is also why kbi
  must not read it: it is `/kb-card`'s process state, not consumed content.

  This decision protects two invariants that earlier drafts threatened to break:
  **all content kbi consumes lives in `*.kb.md`** (one handler, one file type;
  no out-of-band lookups into `segmentation.yml`/sidecars/`sources.yml`), and
  **the manifest stays single-purpose** (segmentation state, never a renderable
  artifact). Considered and rejected: (a) put a per-source `summary` field in
  `segmentation.yml` and have kbi read it — violates the handler-only read
  surface and mixes process state with consumed content; (b) a separate
  `sources.yml` or `*.summary.md` sidecar — same handler-surface violation and
  introduces a new file type for one field; (c) auto-generate a file-summary
  for every multi-card file by default — risks redundant TOC-style cards that
  add nothing the topic cards don't already say. (P6, P9, D2, D12, D14)

- **D22 — Segmentation decisions are durable manifest state, keyed to content
  hashes; a decision re-opens exactly when its input changes.** The manifest
  records not just positive outcomes (cards) but *negative and relational*
  ones: `excluded:` entries (evaluated, deliberately not carded — including
  silent exclusions) and hashed `supersedes`/`exported_as` entries, each
  carrying the decided file's `source_hash` plus `decided: user|auto` and
  `decided_on`. While the hash matches, the decision is **settled** — never
  re-read, re-compared, or re-asked; when the bytes drift, the file
  re-surfaces as new and only that decision is re-decided; deletion prunes
  the entry with nothing to re-ask. Headless (`auto`) decisions are
  auditable via `kbi decisions`, the run report's `Decisions made` section,
  and the auto-commit body; ratifying flips them to `user`. Motivated by the
  2026-07-17 `--update` run, which re-litigated the same supersession and
  exclusion questions on every pass (see `UPDATE_TOKEN_EFFICIENCY.md`).
  (P6; PRD R-UPD-STALE-002..004, R-UPD-HELP-003)

- **D23 — Deterministic work never spends tokens: kbi computes, the agent
  consumes.** Everything derivable by code is owned by code — staleness
  detection (two-level: stat fingerprint, then content hashes), the
  per-directory content delta handed to `/kb-card --delta` (changed / new /
  deleted / reopened / pending, with best-effort ≤200-line diffs when git
  HEAD matches the recorded hash), canonical hashing (`kbi hash`, always raw
  bytes), manifest bookkeeping (`kbi manifest-sync`, sole owner of the
  `dir_hash` formula), and the pathspec-confined `.kb/` auto-commit. The
  agent's context scales with the size of the change, never the size of the
  directory; interrupted runs resume from the `status: pending` checkpoint
  instead of re-deriving analysis. Considered and rejected: having the agent
  re-derive the delta each run (the pre-2026-07 behavior — burned a full
  analysis per directory even when nothing changed) and hand-computed hash
  serializations (produced divergent `dir_hash` formulas across manifests).
  (P5, P6; PRD §6 R-UPD-*)

- **D24 — Cards are human-readable, but they are not the human's summary.** A card
  summarizes its source *for indexing*: enough to show what the source holds and
  to judge whether it is relevant. It stays plain, readable markdown by choice
  (P5), so a person can inspect, correct, and grep it. Being readable does not
  make it reading material. When Jon wants a summary to read or study, it is
  generated as an ordinary visible document outside `.kb/`, by tooling other than
  `/kb-card`. The test is who the text is for: if it helps something find the
  source, it belongs in the card; if someone would sit down and read it, it
  belongs in a visible file. Consequence: a card must never hold the only copy of
  content someone relies on for reading. Deleting every `.kb/` directory should
  cost only index analysis and curation, both of which can be redone. (P1, P5)

## 5. Card Schema (current)

Frontmatter:

- `id` (required) — stable UUID; the immortal handle everything resolves to.
- `slug` (optional, recommended) — readable alias for cross-refs and links.
- `kind` (optional) — card role. Absent (default) = topic card; `file_summary`
  = file-level summary card (see D21).
- `title` (required) — human label.
- `source` (required) — file, directory, URL, or a list of these; defaults to
  `..` (the directory the `.kb/` sits in) when the card summarizes the whole
  folder. The "dig deeper" follow-link. For a remote source, list the URL first
  (canonical) and the local capture second (the analyzable basis) — see D15.
- `domain` (required) — routes to a consumer slice and selects the profile.
- `tags` (required) — bottom-up, reconciled content taxonomy.
- `builds_on` (optional) — list of card ids/slugs (prerequisite links).
- `defines` (optional) — terms this card is the canonical home for (feeds the
  term index / glossary).
- `related` (optional, deferred) — lateral links; omitted until a real need.
- `created` / `updated` (optional) — `updated` vs source date flags staleness.
- `source_hash` (optional) — change detection for regeneration (manifest hash for
  directory sources).
- `meta` (optional) — open map for domain-specific keys (e.g. `scripture`,
  `ticker`, `cve`; and `capture` for remote sources — the capture method/fidelity,
  see D15) so the core schema stays universal.

Body:

- `# Title` (H1) — headers matter because the indexer builds hierarchy from them.
- `> essence` — a one-sentence blockquote; the mandatory hook hoisted into shelves
  and map nodes.
- `## Core Concepts` — distilled nested bullets; inline `[[term]]` links allowed.
- `## Key Quotes` — present only for quote-enabled profiles (spiritual,
  personal-dev); absent for technical.

A **glossary card** is not a special type — it is simply a card whose `defines`
is populated and whose body defines that one concept.

## 6. Area Configuration (`kb.yml`)

One `kb.yml` lives at each knowledge-base area root, at `<area>/.kb/kb.yml`. It
applies to the **whole subtree** beneath it; the effective config for any card is
the nearest `kb.yml` found walking up from the card. Normally there is exactly
one per area (e.g. `/home/jon/dev/BSFL/.kb/kb.yml`), but a sub-level may override
if ever needed. It is deliberately minimal (P6): only `domain` is required, and
everything else is defaulted or omitted.

It need not be authored by hand. On first run in an area with no `kb.yml`,
`/kb-card` auto-creates the `.kb/` directory and **bootstraps** a default `kb.yml`
— using `-domain` if given, otherwise asking a few short questions (domain, quotes
on/off, optional seed tags) and confirming where to root the area. First use is
therefore zero-setup; the persisted `kb.yml` means later runs don't re-ask.

### 6.1 Fields

- `domain` (required, string) — the area's domain. Also serves as the area's key
  in the catalog and the target name for subscriptions, so it must be unique
  across the catalog (one area per domain for now). May be broad (`technical`) or
  granular (`sdv-research`) — granularity is the author's choice (P4, D7).
- `title` (optional, string) — friendly area name for the catalog node and the
  per-domain slice header. Defaults to the directory name.
- `description` (optional, string) — one-line area summary for the slice header.
- `profile` (optional, string) — named distill profile. Defaults from `domain`
  (see 6.2). Specify only to override the domain's default.
- `distill_level` (optional, 1–3) — advanced override of the resolved profile's
  level. Rarely needed.
- `quotes` (optional, bool) — advanced override of the resolved profile's quotes
  setting. Rarely needed.
- `seed_tags` (optional, list) — ~10–15 anchor tags that early cards reconcile
  against, so the bottom-up vocabulary converges instead of sprawling (P4, D5).
- `meta_fields` (optional, list) — domain-specific frontmatter keys cards in this
  area should carry (e.g. `scripture`), so the authoring step knows to extract
  them into the card's `meta` map.
- `draws_on` (optional, list of domains) — upstream domains this area subscribes
  to. Drives the subscription wiring (D9): tooling can generate this area's
  `CLAUDE.md` KB-access stanza, and the catalog renders the dependency as a
  cross-domain edge.
- `card_unit` (optional: `repo` | `directory` | `file` | `section`) — overrides
  the adaptive card-granularity choice for this subtree (see §6.4). Omit to let
  `/kb-card` choose adaptively.
- `card_split` (optional: `auto` | `never`) — whether `/kb-card` may split an
  over-dense unit into finer section cards (see §6.4). Omit to let `/kb-card`
  decide adaptively.
- `card_density` (optional: `coarse` | `normal` | `fine` | `exhaustive`, default
  `normal`) — how *deep* a split goes: how far down the source's section/subsection
  hierarchy the cuts fall (see §6.4).
- `file_summary` (optional: `auto` | `on` | `off`, default `auto`) — whether
  `/kb-card` may author a `kind: file_summary` card for sources that produce
  ≥2 topic cards. `auto` currently resolves to `on` (the more common case is
  to want a file-level summary); the resolved default may flip later without
  a breaking config change. The N=1 short-circuit always applies — a source
  with a single topic card never gets a separate summary card. See D21.

### 6.2 Profiles and resolution

A profile is "how to distill" = a distill level + quotes on/off (D6). Profiles
are engine knowledge (a small, slow-changing table), not a hand-maintained
content vocabulary, so their definitions live centrally in kbi. Built-in defaults:

| Profile      | distill_level | quotes | Typical domains         |
|--------------|---------------|--------|-------------------------|
| `standard`   | 2             | false  | technical, finance, sdv |
| `reflective` | 2             | true   | spiritual, personal-dev |
| `deep`       | 3             | true   | high-value material     |

Domain → default profile: `spiritual` and `personal-dev` → `reflective`; all
other / unknown domains → `standard`. Resolution precedence for the effective
distill behavior:

1. explicit `distill_level` / `quotes` in `kb.yml` (advanced override), else
2. the named `profile` in `kb.yml`, else
3. the domain's default profile, else
4. `standard`.

### 6.3 Examples

BSFL (the spiritual proving ground), at `/home/jon/dev/BSFL/.kb/kb.yml`:

```yaml
domain: spiritual
title: Bible Studies for Life
# profile: reflective        # default for spiritual; shown for clarity only
seed_tags:
  - discipleship
  - grace
  - faith
  - prayer
  - forgiveness
  - identity-in-christ
  - the-holy-spirit
  - surrender
  - obedience
  - suffering
  - community
  - witness
meta_fields:
  - scripture
```

A technical area that builds on another, at
`/home/jon/dev/SDV-SRD/.kb/kb.yml`:

```yaml
domain: sdv-srd
title: SDV System Requirements
draws_on:
  - sdv-research
seed_tags:
  - requirements
  - architecture
  - safety
  - autosar
  - middleware
```

The upstream area it subscribes to, at
`/home/jon/dev/research/SDV-research/.kb/kb.yml`:

```yaml
domain: sdv-research
title: SDV Research
seed_tags:
  - architecture
  - middleware
  - safety
  - virtualization
  - standards
```

Note that per-domain slice *output* paths (e.g. `~/dev/kb/index/<domain>.md`) are
a catalog/engine concern declared in the central kbi config, not in `kb.yml`,
keeping the area config focused on what the area *is* rather than where the
catalog writes.

### 6.4 Card Granularity and the `segmentation.yml` Manifest

**Sizing principle.** One card = one cohesive, self-contained, bounded topic — the
unit at which distillation stays faithful (acceptable information loss) and
retrieval stays precise. Too coarse loses detail (one card for a directory of
distinct reports); too fine fragments.

**Granularity is a cut across the source hierarchy** (`repo → directory → file →
section`). How big a card is = how deep the cut goes, and the cut may go deeper
where content is denser. Two controls set it:

- *Adaptive proposal (default).* `/kb-card` content-analyzes the sources and
  proposes the cut — detecting natural seams (sections, distinct files) and the
  "one thing vs. many things" distinction (a BSFL lesson folder is variants of one
  lesson → one card; a `reports/` folder is many distinct documents → one card
  each, splitting a dense report into per-section cards).
- *Declarative override.* `card_unit` / `card_split` in `kb.yml` (inherited per
  subtree, nearest-ancestor-wins) override the adaptive choice. This expresses
  heterogeneity directly: e.g. `sdv-research/.kb/kb.yml` → `card_unit: file`, with
  `sdv-research/reports/.kb/kb.yml` → `card_split: auto`.
- *Depth (density).* `card_density` (`coarse|normal|fine|exhaustive`) controls how
  far down the hierarchy the cuts go — for one report, the difference between ~2,
  ~4, ~8, or ~16 cards (themes → section groups → sections → subsections). Set it
  as a `kb.yml` default, per-run via `/kb-card -density fine`, or cap the count
  with `/kb-card -cards N`. **`-cards N` is a ceiling, not a quota**: partitioning
  stops at the finest *meaningful* boundaries and never invents or fragments topics
  to reach N (if a depth would exceed N, the least-distinct boundaries are merged).
  Density expresses willingness to spend cards; cohesion is still the floor — it
  cannot manufacture distinctions the content lacks.

Depth can be **non-uniform**: a `density_overrides` entry in `segmentation.yml`
raises (or lowers) the density for one `(source, section)` scope while the rest
of the directory keeps the global `density`. The override is a durable *directive* (intent),
distinct from the realized card list (result): on re-run the proposer applies the
override to existing *and new* content in that scope, and the global density
everywhere else — so "go deeper here" survives and propagates correctly.

Adaptive is strong at finding seams but weak at marginal cohesion calls and at
cross-run consistency, so it *proposes*; the human *reviews* (initially); and the
decision is *persisted* — which is what neutralizes the consistency weakness.

**The `segmentation.yml` manifest.** Each directory's `.kb/segmentation.yml`
records the reviewed result — how that directory's sources are divided into
cards. It is the record of boundary *decisions*, not the card content (which is
regenerated), and not a card index (the cards themselves are the index — what
`segmentation.yml` carries is the segmentation state that lives nowhere else:
`scope.signature`, `locked`, `source_hash`, `density`, `density_overrides`).
One manifest per directory, covering every source in it, including multiple
cards carved from a single file:

```yaml
# .kb/segmentation.yml — reviewed segmentation manifest for this directory.
version: 1
updated: 2026-06-07
density: normal                  # effective depth for this directory (from kb.yml/-run)
density_overrides:               # optional: non-uniform depth, by (source, section)
  - source: ../reports/foo.pdf
    section: "Architecture"
    density: fine
cards:
  - slug: sdv-arch-overview
    id: 7f3a...                  # stable card id
    file: foo.architecture.kb.md
    source: ../reports/foo.pdf   # relative to this .kb/
    scope:                       # omit for whole-file / whole-directory cards
      section: "Architecture"
      signature: "<short topic fingerprint>"   # semantic anchor, not page numbers
    title: SDV Architecture Overview
    locked: true                 # human-ratified boundary
    source_hash: sha256:...
```

`kb.yml` holds area *policy* (inherited); `segmentation.yml` holds the
*realized* boundaries for one directory (local, concrete).

**Boundaries vs. content.** Boundaries are sticky (in `segmentation.yml`,
human-controlled); content is regenerated from source. Updating a source
refreshes the card's content but preserves the boundary.

**Reconcile on re-run (refine, don't redo).** `/kb-card -r` re-analyzes, diffs
against `segmentation.yml`, and surfaces only the delta:

- source unchanged (hash match) → keep the card as-is;
- source changed, boundary still resolves (validated *semantically* against the
  card's section/signature, not by page number) → refresh content, keep boundary;
- source changed, boundary no longer resolves → break the lock and escalate that
  source to re-segmentation review (`locked` protects against *silent* change, not
  against escalation when content drift invalidates the boundary);
- source gone → flag the card as an orphan for retire/delete.

A manual `/kb-card -resegment <source>` forces a fresh segmentation of one source
when the author already knows the content changed dramatically. The invariant:
decisions are honored while they remain meaningful; when the ground shifts under a
specific source, only that source is re-decided — never the whole tree, never
silently. The `scope` anchor is therefore semantic (section identity + a topic
signature) with page ranges as a derived hint, so "is this boundary still valid?"
is reliably answerable.

`segmentation.yml` is author-side; kbi indexes only `*.kb.md` cards and ignores
it.

## 7. Implications for kbi (future PRD extensions)

The decisions lean harder on the indexer than today's implementation. All are
*additive* to the existing one-model architecture (P9).

Done (increment A):

- Discover cards inside `.kb/` — kbi already uses `os.walk`, which descends into
  hidden directories, so the feared dot-directory glob change was unnecessary.
- Parse **YAML frontmatter `tags`** — already supported by the markdown handler;
  the `CardHandler` now labels them by the card **title** instead of the filename.
- `CardHandler` + card scoping via the enabled `types` (see D12, D17).

Done (increment B):

- **Markdown renderer** — per-domain slices at `~/dev/kb/index/<domain>.md`, each
  listing per-card title/essence/tags/source, with `builds_on` resolved to
  titles, a content-clustered tag index, and a glossary (defined term → card).
- Consumer subscription wired (the pastor) via the shared protocol (D13).

Pending (increment C and beyond):

- Add a **`consolidate`** mode: aggregate tags/terms, propose synonym merges.
- Build a **term index** (term → canonical defining card) for `[[term]]` linking.
- Render **`builds_on` / `draws_on`** as cross-area/cross-domain edges in the map.
- Provide a **`rename`** operation (id/slug rename + reference update).

## 8. Open Questions

- Details of the `rename` tooling and slug-redirect handling.
- When (if) to introduce deep sub-anchor links `[[id#term]]`.

## Addenda — Considerations

These capture the deeper deliberations behind the decisions, for future readers
who want the "why" and the roads not taken.

### Addendum A — Structured metadata vs. general semantic search

Question: instead of explicit cards/metadata, should effort go into a general
LLM/vector search capability (e.g. Vectara) over all the raw content?

Conclusion: **they are complementary, not a fork** — the card layer is the ideal
*substrate* for semantic search, not an alternative to it. Reasoning:

- A card performs **synthesis** (distillation to core principles + best quotes).
  A vector index performs **none** — it returns raw chunks. Purpose #1 (periodic
  human review) needs an index a person can read, and that index is generated from
  cards; you cannot review a vector store.
- The corpus has heavy duplication (multiple versions per lesson) and boilerplate.
  Raw RAG has no notion of *canonical*; it returns near-duplicate, low-signal
  chunks and burns the context window. The card is the one curated representation.
- Vectors give **similarity**, never **relationship**. `builds_on`, definitions,
  and the navigational map are graph queries semantic search cannot answer.
- Vectors uniquely win on **recall** (the untagged long tail) and **zero authoring
  cost**, which is real and valuable.

Recommended sequencing: (1) build the card layer; (2) for Claude retrieval, start
with native grep/read over curated cards + generated slices — likely sufficient,
zero infra; (3) add semantic search only on a *measured* recall gap, embedding the
*cards* (and optionally sources), running **locally** (pgvector / LanceDB /
sqlite-vec) rather than a third-party SaaS, given the sensitivity of personal
spiritual and financial content. Heuristic: *cards answer "what do I know and
what's the essence?"; vectors answer "where, in everything, is this mentioned?"* —
synthesis is needed first and cannot be outsourced to an embedding model.

### Addendum B — Centralized vs. distributed storage

Resolved by the three-layer model (D1): distributed authored cards, centralized
*generated* catalog. The shelf, being generated, is location-free (P2) and is
materialized per consumer — which is the same thing as the per-domain slice in
the subscription model (D9).

### Addendum C — UUID vs. readable-slug identity

Initial position favored readable slugs (to preserve `[[wiki-link]]` ergonomics).
Superseded by D3: because `[[target|surface text]]` separates the link *target*
from the displayed *text*, and a term index resolves surface → card regardless,
the target may be an opaque UUID without harming prose readability. UUID gives
mechanical stability and collision-freedom; the optional `slug` restores
readability for frontmatter cross-refs. Best of both: UUID anchor + slug surface.

### Addendum D — `/kb-import` relevance

`/kb-import` (and its `.kbmap`) was built around earlier Claude Code limitations
(no native PDF/DOCX reading, weaker WebFetch). Cards + native source reading now
cover almost all of its use. It should be removed or reduced to a single narrow
job — archiving volatile remote URLs that may change or disappear (the one thing a
`source:` link cannot guarantee). The only salvageable idea is `source_hash` for
staleness detection, now folded into the card schema. Now **retired**: that
residual archiving role is fulfilled by `/distill -save` (D15,
Addendum G), so the command and its `.kbmap` have been removed (D11, P6).

### Addendum E — Per-directory `.kb/` vs. top-level mirror

A single top-level `.kb/` mirroring the whole tree was rejected: it is a second
structure that must be kept consistent with the real tree on every move/rename. A
per-directory `.kb/` inherits the real tree's structure for free and travels with
its source. Hidden dotfiles are slightly easier to forget, but routine
regeneration (kbi / roll-up) surfaces them, so the risk is low.

### Addendum F — Scope as enabled file types; `file_types` replace semantics

> **Superseded by D17.** The `file_types` map (and its replace-vs-merge
> semantics) has been removed in favor of built-in types selected by name via
> `types: {include|exclude: [...]}`. The history below is retained for context.

Increment A wiring surfaced two things. First, kbi discovers files with `os.walk`,
which descends into hidden directories, so cards under `.kb/` are found with no
glob change — the dot-directory worry was unfounded for this codebase. Second,
the natural place to express *what gets indexed* is the set of enabled
`file_types`: a card is its own type keyed on the compound `.kb.md` extension, so
"distilled-only" vs "deep" is just which types a config turns on (D12). For that
to work, an explicit `file_types` had to **replace** the defaults rather than
merge into them — the prior merge behavior silently re-added the default
`markdown`/`freeplane` types, making a card-only scope impossible. The trade-off
is that any config specifying `file_types` must now list *every* type it wants;
this is explicit and was already true of existing configs.

### Addendum G — Capturing remote sources (URLs); transcript as source of truth

A common use is "summarize a YouTube sermon/talk and add it to the KB." The card
schema already allows a URL `source`, but a card cannot be *co-located* with a
remote source, and an early idea — hiding the fetched transcript inside `.kb/` —
left the directory visibly empty and gave `-resegment` nothing local to act on.
The resolution: treat the fetched **transcript as the visible local source
document** (the sermon's `Plan.md`), so the directory is a normal "directory of
documents," browsable and re-segmentable, with the card sidecar in `.kb/`.

Capture is a *lossy, sticky projection* of the video onto text: once captured,
every automated step (distill, reconcile, drift via `source_hash`) reads the
transcript, not the video. This is correct for spoken-word content (the transcript
is ~the whole message) and is made honest by two devices: the URL is always
retained in `source` as the canonical original (the real fallback), and
`meta.capture` records the fidelity. So there are two tiers — the local capture is
the *operational* source of truth; the URL/video is the *canonical* one.

Higher-fidelity **visual capture** (`transcript+visual` = spoken text + verbatim
on-screen text + short visual descriptions) changes nothing architecturally: it
only produces a richer *local text* capture, so distill/reconcile are unaffected.

*Original decision:* visual richness was assumed not to be detectable cheaply
(knowing requires looking at the video, ~as costly as processing it), so the
system would never auto-decide: transcript-only by default, a warning from a
scan for visual-reference phrases ("as you can see on this slide…"), and an
opt-in `-visual`.

*Amended 2026-09-20:* the premise was wrong. Looking at *a few* frames is cheap:
`video-frames probe` seeks the remote stream for ~8 evenly spaced low-res frames
(seconds, no download), and a handful of images tells a slide talk from a
talking head. Since the check is cheap, a flag the user must remember to pass is
the weaker design, so capture is now automatic: it runs when two or more probe
frames show content (slides, code, diagrams) or the transcript references the
screen. The phrase scan remains, both as a second trigger (a mostly talking-head
video can still show one critical slide) and to place forced frames at the
moments referenced. `-visual` and `-no-visual` remain as overrides for a
detection miss and for a fast, cheap run. The expensive part (download, one
frame per distinct visual, reading each frame) runs only after the probe says
it is worth it. Keeping the capture visible and
editable is also a feature: messy auto-transcripts can be cleaned, then re-distilled.

This capture role is the residual purpose previously earmarked for `/kb-import`
(Addendum D). It was first folded into `/kb-card`.

*Amended 2026-12-27:* capture moved to `/distill -save`, unchanged in how it works.
Folding it into `/kb-card` had joined three separate jobs: acquiring a source,
summarizing it for a reader, and summarizing it for the index. Only the last is the
card system's job. In practice the reader's summary went missing, because the card
was the only distillation written and it sat in a hidden directory. Now `/distill`
acquires and writes for the reader, `/kb-card` writes for the index, and
`/distill -save` runs both as a convenience. `/kb-card` run by hand on a local file
does not need `/distill`.
