# Knowledge Base System — Reference Manual

This is the reference for the knowledge-base system: the meta-file formats
(schema, syntax, and semantics), the `/kb-card` authoring command, and the `kbi`
indexer/catalog. For *why* the system is shaped this way, see
`DESIGN_PRINCIPLES_AND_DECISIONS.md`; for worked examples, see `TUTORIAL.md`.

## Concepts and artifacts

The system has three layers: **cards** (distilled units of knowledge, authored
and distributed), **slices** (generated per-domain indexes that consumers read),
and the **catalog** (the cross-repo aggregate). Two sides operate on them:

- **Author-side** — `/kb-card`, run inside a content repo, writes cards and the
  segmentation manifest. These are committed with that repo.
- **Catalog-side** — `kbi`, run separately, reads cards *read-only* and generates
  the catalog (slices and/or a mind map). Indexing never writes into a content
  repo. The exception is the optional `--update-cards` pass, which runs `/kb-card`
  on stale directories and commits their `.kb/` changes (§5.7).

Cards exist so that sources can be *found*. They are readable markdown, but a
summary meant for reading or study belongs in a visible document outside `.kb/`,
never only in a card (`DESIGN_PRINCIPLES_AND_DECISIONS.md` §2.1 and D24).

Artifacts and where they live:

| Artifact              | Path                          | Written by          | Read by                  |
|-----------------------|-------------------------------|---------------------|--------------------------|
| Card                  | `<dir>/.kb/<name>.kb.md`      | `/kb-card` (author) | `kbi`, humans, consumers |
| Area config           | `<area>/.kb/kb.yml`           | author (once)       | `/kb-card`               |
| Segmentation manifest | `<dir>/.kb/segmentation.yml`  | `/kb-card`          | `/kb-card`               |
| Catalog config        | a `kbi` config file (YAML)    | author              | `kbi`                    |
| Slice                 | `<catalog>/index/<domain>.md` | `kbi` (generated)   | consumers, humans        |

In a card-only catalog (`types: {include: [card]}`), `kbi` indexes only `*.kb.md`
cards. It can also index markdown and Freeplane files directly; the config's
`types` setting decides. Everything it indexes about a card lives inside the
`*.kb.md` itself: `kb.yml` and `segmentation.yml` are author-side and never
become index content.

## 1. The Card — `<name>.kb.md`

A distilled, self-contained unit of knowledge: YAML frontmatter plus a Markdown
body. Lives in the `.kb/` directory beside its source.

### 1.1 Filename

- One card from a file/dir: `<source-stem>.kb.md` (e.g. `Plan.kb.md`); a
  whole-directory card may use the directory basename.
- Multiple cards from one file (section splits): `<source-stem>.<section-slug>.kb.md`
  (e.g. `report.architecture.kb.md`), each with the same `source` and a distinct
  `scope`.
- The bare-stem slot `<source-stem>.kb.md` is **reserved for the file-summary
  card** (see §1.7) when one exists for that source. When a file-summary card is
  present, *every* topic card from that source must take the
  `<source-stem>.<section-slug>.kb.md` form, even if there is only one — the
  bare stem is never shared.

### 1.2 Frontmatter fields

Required:

- `id` — stable UUID; the immortal identity. Never changes, never reused.
  Everything (`builds_on`, links) ultimately resolves to it.
- `title` — human-readable title (also the card's H1).
- `source` — path **relative to the card's `.kb/` directory** to the origin: a
  file, a directory (`..`), a URL, or a list of these. The "dig deeper" link.
  Written as a **markdown link** so the source can be opened directly from the
  card in an editor (e.g. `C-c C-o` in Emacs `markdown-mode`). Use the
  angle-bracket form `[<label>](<relative-path>)` — it is always safe, handles
  spaces in paths, and is CommonMark-compatible. The YAML string must be quoted
  so `[` is not misread as a YAML flow sequence. kbi resolves the path by
  stripping the link syntax transparently. For a remote source, list the URL
  first (plain string, canonical) and the local capture second (linked) — see
  §1.6.
- `domain` — the subject domain; routes the card to a slice and selects the
  area profile.
- `tags` — bottom-up content tags (kebab-case). Reused across cards to form the
  content-centered index.

Optional:

- `slug` — readable alias for the card (kebab-case). Used in `builds_on` and link
  targets for readability; resolves to `id` underneath.
- `kind` — card role. Absent (the default) means a **topic card**. Valid values:
  - `file_summary` — marks the card as a file-level summary for its `source` (see
    §1.7). At most one per source. The renderer uses its essence to annotate the
    source's file node and does not render it as a leaf.
  - `dir_summary` — marks the card as a directory-level summary (see §1.8). At
    most one per directory. The renderer uses its essence to annotate the directory
    node and does not render it as a leaf.
- `builds_on` — list of card ids/slugs this card depends on (prerequisite edges).
- `defines` — terms this card is the canonical home for (feeds the glossary and
  `[[term]]` link resolution).
- `related` — lateral (non-prerequisite) links. (Reserved; use sparingly.)
- `created` / `updated` — ISO dates. `updated` vs the source date flags staleness.
- `source_hash` — `sha256:<hex>`; change-detection for regeneration.
- `summary` — link to the readable `<stem>.summary.md` beside the source, when one
  exists (§1.6). For readers of the card to follow; not used for drift detection.
- `meta` — open map for domain-specific keys (e.g. `scripture`, `section`,
  `cve`; and `capture` for remote sources — see §1.6), so the core schema stays
  universal.

### 1.3 Body

- `# <title>` — H1 (one per file).
- `> essence` — a one-sentence blockquote; the mandatory hook hoisted into slices.
  May span lines (joined).
- `## Core Concepts` — distilled nested bullets (tabs for nesting).
- `## Key Quotes` — present **only** for quote-enabled profiles (see §2.2);
  exact quotes grouped under short thematic sub-bullets.

### 1.4 Inline links

- Stored form: `[[target|surface text]]` where `target` is a card `slug` (or
  `id`); the surface text is what reads in prose.
- Authoring shorthand `[[term]]` resolves via the term index (a card's `defines`)
  to the defining card. Links resolve to the whole card (no sub-anchors in v1).

### 1.5 Example

```markdown
---
id: ac806768-6b8d-4c4c-bd22-f8a5a831f7ff
slug: fall-2025-l07-when-god-interrupts
title: When God Interrupts Your Life
source: "[Plan.md](<../Plan.md>)"
domain: spiritual
tags: [faith, obedience, interruption-as-invitation]
defines: [interruption-as-invitation]
created: 2026-06-07
updated: 2026-06-07
meta:
  scripture: ["Hebrews 11:8-19"]
---

# When God Interrupts Your Life

> What looks like an interruption is God's invitation into His greater purposes.

## Core Concepts

- faith moves forward without all the answers
	- obedience before understanding

## Key Quotes

- on faith
	- "What we call interruptions, God calls invitations."
```

### 1.6 Remote sources and capture

A card cannot be co-located with a remote source (a URL has no local home). The
command `/distill -save <url>` fetches a **transcript** and writes it as a
*visible* local source document in the directory (browsable and re-segmentable);
the card sidecars it in `.kb/`. Conventions:

- `source` is a list: the **URL first** (canonical "dig deeper") and the **local
  capture** second (the analyzable basis used for `-resegment` and drift).
- `meta.capture` records the capture method/fidelity: `transcript` or
  `transcript+visual`; with visuals, `meta.visual` records
  `{frames_read, visuals, trigger}`.
- `/distill -save` also writes `<stem>.summary.md`, the summary meant for reading.
  It gets no card; the original's card links to it through `summary`.
- Filename: a URL has no source stem, so the card and capture are named from the
  slug (e.g. a date-prefixed slug).

The local capture is the *operational* source of truth (what tools read); the URL
is the *canonical* original (human fallback). **Visual capture**
(`transcript+visual` = spoken text + verbatim on-screen text + short visual
descriptions, merged into the transcript at their timestamps) is **automatic**:
`/distill -save` probes a few frames of the video and scans the transcript for
on-screen references, and captures visuals when either shows the video carries
content on screen. `-visual` forces it; `-no-visual` suppresses it. Frame
selection is done by `~/.claude/bin/video-frames`. See
`DESIGN_PRINCIPLES_AND_DECISIONS.md` (D15 / Addendum G).

```yaml
# a captured talk
source:
  - https://www.youtube.com/watch?v=XXXXXXXX                          # canonical — watch it
  - "[2026-06-08-grace-that-interrupts.md](<../2026-06-08-grace-that-interrupts.md>)"
meta:
  capture: transcript
  speaker: "..."
  preached: 2026-06-08
```

### 1.7 File-summary cards (`kind: file_summary`)

When a single source produces multiple topic cards, the source as a whole still
has an essence that the section cards individually do not carry — "what this
file is conveying." That essence is captured as a **file-summary card**: the
same `.kb.md` shape, in the same `.kb/` directory, identified by frontmatter
`kind: file_summary`. There is no second file type and no companion manifest;
kbi reads it through the same handler as every other card and recognizes the
role from the frontmatter.

Authoring rules:

- **Opt-in** at the area level via `kb.yml` `file_summary: auto|on|off` (§2.1),
  or per run via `/kb-card -file-summary` / `-no-file-summary` (§4.1).
- **N=1 short-circuit.** When a source produces only one topic card, no
  file-summary card is written — the lone topic card's `>` essence already
  serves as the file's summary, and the renderer reuses it for the file-node
  annotation (§5.3). The file-summary card is meaningful only when N≥2 topic
  cards exist for the source.
- **Filename:** the bare-stem slot `<source-stem>.kb.md` (§1.1).
- **Scope:** the file as a whole; the frontmatter has no `scope.section`. The
  body distills the source itself (one-sentence essence, then `## Core
  Concepts` describing the file's overall content/argument), not a TOC of the
  topic cards.
- **Refresh:** when any topic card under the same source is refreshed or
  re-segmented, the file-summary card is regenerated in the same pass.
- **At most one** `file_summary` card per source.

### 1.8 Directory-summary cards (`kind: dir_summary`)

When a directory contains multiple distinct sources, the directory as a whole can
have a collective essence that its individual file cards do not carry — "what this
directory is about." That essence is captured as a **directory-summary card**: the
same `.kb.md` shape, in the same `.kb/` directory, identified by frontmatter
`kind: dir_summary`.

Authoring rules (handled by `/kb-card`, documented here for completeness):

- **Opt-in** at the area level via `kb.yml` `dir_summary: auto|on|off` (§2.1),
  or per run via `/kb-card -dir-summary` / `-no-dir-summary` (§4.1).
- **N=1 short-circuit.** When a directory contains only one distinct source (after
  deduplication and format-export collapsing), no dir_summary card is written — the
  lone source's file_summary (or topic card) already serves as the directory
  annotation.
- **Filename:** `<dirname>.kb.md` — the directory's basename. For example, for a
  `reports/` directory: `reports/.kb/reports.kb.md`.
- **Scope:** the directory as a whole. `source: ..` (the directory, relative to
  `.kb/`). No `scope` field. The body synthesizes the directory's overall theme,
  not a file-by-file TOC.
- **Refresh:** tracked via `dir_hash` in `segmentation.yml` — a hash of the
  sorted `source_hash` values for all sources in the directory. Regenerated only
  when that hash changes.
- **At most one** `dir_summary` card per directory.

## 2. Area Config — `kb.yml`

One per knowledge-base area, at `<area>/.kb/kb.yml`. It declares policy for the
whole subtree beneath it. You need not create it by hand: on first run, if no
`kb.yml` is found, `/kb-card` auto-creates the `.kb/` directory and bootstraps a
default `kb.yml` (asking a few questions, or using `-domain` if given).

**Inheritance:** the effective config for a directory is resolved by walking up
to the nearest ancestor `.kb/kb.yml`, merged **per key, nearest-ancestor-wins**.
A sub-level `kb.yml` may override individual keys (e.g. only `card_split`) and
inherit the rest.

### 2.1 Fields

Required:

- `domain` — the area's domain; also its catalog key and subscription target.
  Unique across the catalog (one area per domain). May be broad (`technical`) or
  granular (`sdv-research`).

Optional:

- `title` / `description` — friendly name / one-line summary (catalog + slice
  header).
- `profile` — named distill profile (see §2.2). Defaults from `domain`.
- `distill_level` (1–3) / `quotes` (bool) — fine overrides of the profile.
- `seed_tags` — ~10–15 anchor tags new cards reconcile against (keeps the
  vocabulary convergent).
- `meta_fields` — domain-specific frontmatter keys cards should carry (e.g.
  `scripture`), so authoring extracts them into `meta`.
- `card_unit` — granularity anchor: `repo | directory | file | section` (default:
  adaptive — the tool picks the unit from the content; see §4).
- `card_split` — whether to split an over-dense unit: `auto | never` (default:
  adaptive, which behaves like `auto` — a genuinely over-dense unit is split; set
  `never` to suppress splitting and force one card per unit). See §4.
- `card_density` — how deep to split: `coarse | normal | fine | exhaustive`,
  default `normal` (see §4).
- `file_summary` — `auto | on | off` (default `auto`, which currently resolves
  to `on`). Controls whether `/kb-card` may author a `kind: file_summary` card
  per source (see §1.7). The `auto` default is reserved so the resolved
  behavior can be flipped later without a breaking config change. The N=1
  short-circuit applies regardless: a file producing only one topic card never
  gets a separate summary card.
- `dir_summary` — `auto | on | off` (default `auto`, which currently resolves
  to `on`). Controls whether `/kb-card` may author a `kind: dir_summary` card
  per directory (see §1.8). The N=1 short-circuit applies regardless: a
  directory with only one distinct source never gets a separate summary card.
- `draws_on` — list of upstream domains this area subscribes to (drives consumer
  wiring; rendered as a cross-domain edge).
- `source_exclude` — list of glob patterns for files in the directory that should
  never be treated as KB sources. Used by `kbi --update-cards` when scanning for new
  untracked files that might need a card. The following patterns are always applied
  as built-in defaults even when `source_exclude` is absent; any patterns listed
  here are appended to those defaults:
    - `*.conflict*` — Google Drive / OneDrive sync-conflict artefacts
    - `*.mm.md` — markdown outputs from mm2md conversion (derived, not source)
    - `*.summary.md` — readable summaries written by `/distill -save`; the card is
      made from the original beside them
    - `CLAUDE.md` — Claude Code project instructions (never a KB source)

  Example — also exclude PDFs that are export copies of a `.pptx`:

  ```yaml
  source_exclude:
    - "*.pdf"
  ```
- `override_default_source_exclude` — list of built-in default patterns (from
  the list above, matched exactly) to **lift** for this area. Use it where a
  default is wrong for the content, e.g. a repo whose `CLAUDE.md` files are the
  knowledge itself (persona definitions, protocols) rather than tooling
  instructions. The lifted pattern no longer filters new-source detection in
  `--update-cards` or the unmanaged-directory report, so those files are
  carded and tracked like any other source. Like `source_exclude`, it is
  resolved from the nearest ancestor `kb.yml` and applies to the whole
  subtree; the remaining defaults still apply.

  ```yaml
  override_default_source_exclude:
    - CLAUDE.md
  ```

### 2.2 Profiles and resolution

A profile is "how to distill" = distill level + quotes on/off. Built-in profiles:

| Profile      | distill_level | quotes | Typical domains         |
|--------------|---------------|--------|-------------------------|
| `standard`   | 2             | false  | technical, finance, sdv |
| `reflective` | 2             | true   | spiritual, personal-dev |
| `deep`       | 3             | true   | high-value material     |

Domain defaults: `spiritual`, `personal-dev` → `reflective`; all others →
`standard`. Resolution precedence (highest first): explicit `distill_level` /
`quotes` → named `profile` → domain default → `standard`.

### 2.3 Example

```yaml
domain: spiritual
title: Bible Studies for Life (BSFL)
profile: reflective
seed_tags: [faith, grace, discipleship, surrender, obedience, suffering]
meta_fields: [scripture]
```

## 3. Segmentation Manifest — `segmentation.yml`

One per directory, at `<dir>/.kb/segmentation.yml`. It is the **record** of how
that directory's sources were divided into cards (the reviewed boundary
decisions), covering every source in the directory — including multiple cards
carved from one file. It is *not* the card content (that is regenerated), and
it is *not* an index of cards (that is the cards themselves, plus
`ls *.kb.md`); it carries the segmentation state — `scope.signature`, `locked`,
`source_hash`, `density`, `density_overrides` — that has no other home.
`/kb-card` writes and reconciles it; `kbi` ignores it.

### 3.1 Top-level fields

- `version` — manifest format version (currently `1`).
- `updated` — ISO date of last reconcile.
- `density` — the directory's effective depth (`coarse|normal|fine|exhaustive`).
- `density_overrides` — optional list of per-`(source, section)` depth directives
  (non-uniform depth). Each entry: `source`, `section`, `density`.
- `focus` — optional list of per-`source` **focus directives**: non-uniform depth
  selected *semantically* rather than by section name (§4.5). Each entry:
	- `source` — path relative to `.kb/`.
	- `interest` — free prose naming what the author wants from this source.
	  Topics are matched against it semantically, never by heading name or
	  ordinal, so the directive survives re-segmentation.
	- `density` — depth **inside** the focus. Defaults to the source's ordinary
	  effective density; focus spends normal depth in one place, it does not
	  silently deepen.
	- `floor` — depth **outside** the focus: `none | coarse | normal | fine |
	  exhaustive`, default `none`. `none` means off-focus topics get no card of
	  their own and are carried by the file_summary card.
	- `resolved` — `in:` / `out:` lists of the topic titles the last pass judged
	  in-focus and off-focus. An audit record, not an input.
	- `decided` / `decided_on` — as for `excluded` (§3.1).
  A focus directive carries **no `source_hash`** and is deliberately *not*
  re-opened by content drift: unlike an `excluded:` entry it is a standing
  instruction, re-applied every pass until a replacing `-focus` or a clearing
  `-no-focus`. It is intra-file, so it plays no part in staleness detection;
  when its source is deleted the directive is pruned at the next reconcile.
- `dir_fingerprint` — `sha256:<hex>`. A lightweight hash of `{filename, size,
  mtime_ns}` tuples for all non-hidden source files in the directory (all files
  outside `.kb/`), sorted by filename. Written (or updated) every time `/kb-card`
  successfully runs on the directory. **This is the staleness signal for `kbi
  --update-cards`** (§5.7): kbi recomputes the fingerprint from `os.stat()` calls — no
  file reads needed — and compares it to the stored value. A mismatch means at
  least one file was added, removed, renamed, resized, or touched since the last
  `/kb-card` run.
- `cards` — the list of card entries.
- `excluded` — optional list of files the author evaluated and deliberately
  decided **not** to card (disposable scratch, templates with no distillable
  knowledge, empty files). Each entry: `path` (relative to `.kb/`), `reason`
  (short, human-auditable), `source_hash` (`sha256:<hex>` of the file at
  decision time). The decision stands while the hash matches: `kbi --update-cards`
  treats the file as tracked-and-unchanged, and `/kb-card` skips it without
  re-evaluation. Content drift re-opens the decision (the file is re-surfaced
  as new); deleting the file just prunes the entry at the next reconcile. A
  bare-string entry (path only) excludes without hash tracking. Entries also
  carry `decided:` (`user` = answered at the review gate, `auto` = applied
  headlessly by delta mode) and `decided_on:` (ISO date) — see
  `kbi decisions` (§5.8) for auditing auto decisions.

### 3.2 Card entry fields

- `slug` — the card's slug.
- `id` — the card's stable UUID.
- `file` — the card filename within `.kb/`.
- `source` — source path relative to `.kb/` (same as the card's `source`).
- `scope` — for section/sub-file cards: `section` (heading identity) and
  `signature` (a short semantic fingerprint — *not* page numbers, so the boundary
  can be re-validated after edits). Omit for whole-file/whole-directory cards.
- `title` — the card title.
- `locked` — `true` if the boundary is human-ratified. A locked boundary is never
  changed *silently*, but is auto-escalated to review when content drift
  invalidates it. It is not immutable.
- `source_hash` — `sha256:<hex>` of the source at last author/refresh; drives
  drift detection.
- `supersedes` / `exported_as` — optional lists of absorbed source files
  (near-duplicates/earlier versions, and format exports, respectively) that
  are not carded separately. Preferred entry form is a dict —
  `{path: ../foo_v1.pdf, source_hash: sha256:...}` — so that editing the
  absorbed file re-opens the decision (`kbi --update-cards` marks the directory
  stale and `/kb-card` re-surfaces the file as new). The legacy bare-string
  form (path only) remains accepted and tracks no hash. Dict entries also
  carry `decided:`/`decided_on:` (same semantics as `excluded`, §3.1).
- `status` — transient checkpoint marker. `pending` means the entry's plan
  (boundary + decisions) is persisted but its card body is not yet authored;
  `/kb-card` writes it at the Step 2.5 checkpoint and removes it as each
  body lands. `kbi --update-cards` treats pending entries as work to resume (the
  directory stays stale and the delta lists them), so an interrupted run
  never re-derives its analysis. Absent in a completed run.
- `dir_hash` — present only on `kind: dir_summary` entries. Canonical formula
  (owned by `kbi manifest-sync`, §5.8): `sha256:<hex>` of the sorted **unique**
  `source_hash` values for all sources in the directory, newline-joined.
  `/kb-card` uses this to decide whether to regenerate the dir_summary card on
  a re-run, without re-reading card bodies. Never hand-compute it — run
  `manifest-sync` and act on its `dir_hash: changed/unchanged` report.
  (Manifests written before the formula was canonicalized may hold a value
  from a different serialization; the first `manifest-sync` normalizes it,
  which triggers at most one spurious dir_summary refresh.)

### 3.3 Reconcile semantics

On a re-run, `/kb-card` diffs the sources against `segmentation.yml` and
classifies each card (see §4.4). Boundaries are sticky; content is regenerated.
Decisions are refined, never redone.

### 3.4 Example

```yaml
version: 1
updated: 2026-06-07
density: fine
dir_fingerprint: sha256:a1b2c3d4...   # recomputed by kbi --update-cards for staleness check
density_overrides:
  - source: ../reports/foo.pdf
    section: "Architecture"
    density: fine
focus:                                 # semantic depth: deep here, file_summary elsewhere
  - source: ../2026-03-14-marx-lecture.md
    interest: >-
      whether communism is sound in principle vs. unworkable in practice,
      and the causal argument for the gap
    density: fine                      # depth inside the focus
    floor: none                        # off-focus topics: file_summary only
    decided: user
    decided_on: 2026-08-23
    resolved:                          # audit record of the last pass's judgement
      in:  ["The in-principle case", "Why it fails in practice"]
      out: ["Hegelian dialectic background", "Paris Commune chronology"]
cards:
  - slug: sdv-arch-overview
    id: 7f3a0000-0000-0000-0000-000000000000
    file: foo.architecture.kb.md
    source: ../reports/foo.pdf
    supersedes:                        # absorbed near-duplicate/earlier version
      - path: ../reports/foo_v1.pdf   #   dict form: hash re-opens the decision
        source_hash: sha256:1c9e22b0...
        decided: user                 #   user (review gate) | auto (headless)
        decided_on: 2026-07-18
    scope:
      section: "Architecture"
      signature: "VMkernel, VMFS, cluster file system"
    title: 'Foo: Architecture'
    locked: true
    source_hash: sha256:8aae357d...
  - slug: reports-dir
    id: 9e4f0000-0000-0000-0000-000000000000
    file: reports.kb.md
    kind: dir_summary
    source: ..
    title: Reports
    dir_hash: sha256:7f3c19a2...     # hash of sorted source_hashes; refresh trigger
excluded:                            # evaluated, deliberately not carded
  - path: ../reports/Delme.md
    reason: disposable-by-name
    source_hash: sha256:44d0be71...  # decision stands while this matches
    decided: auto                    # audit with `kbi decisions` (§5.8)
    decided_on: 2026-07-18
```

(A card entry may transiently carry `status: pending` — the checkpoint
marker for a written plan whose body is not yet authored; see §3.2.)

## 4. The `/kb-card` Command (author-side)

Creates/updates cards and reconciles `segmentation.yml`. Granularity is
**adaptive-first** (the command proposes the cut) with `kb.yml` overrides and
manual review. It does **not** run `kbi`.

### 4.1 Usage

```
/kb-card [source] [-r] [-plan] [-resegment] [-update]
         [--delta <file>]
         [-focus "<prose>" | -no-focus] [-floor none|coarse|normal|fine|exhaustive]
         [-density coarse|normal|fine|exhaustive] [-cards <N>]
         [-file-summary | -no-file-summary]
         [-domain <d>] [-level 1|2|3] [-quotes | -no-quotes]
```

- `source` — file, directory, or omitted (current directory). For a URL, use
  `/distill -save <url>` (see §1.6).
- `-r` — recurse: author a card per unit across the tree.
- `-plan` — propose/update `segmentation.yml` and **stop before authoring** —
  the review/adjustment gate.
- `-resegment` — discard a source's existing boundaries and re-propose fresh.
- `-update` — refresh content of existing cards whose source drifted.
- `--delta <file>` — **delta mode**, how `kbi --update-cards` invokes the command
  (§5.7). The file is an authoritative content delta; the run is strictly
  scoped to what it lists (no re-hashing or re-reading of unchanged
  sources), runs headless (judgment calls applied and recorded as
  `decided: auto`), and resumes any `pending` entries. See kb-card.md
  "Delta mode" for the full contract.
- `-focus "<prose>"` — author deep cards only for the topics of `source` that
  match the prose; everything else is carried by the file_summary card (§4.5).
  Recorded durably as a `focus` entry in `segmentation.yml` and re-applied on
  every later pass. `-no-focus` clears it; a second `-focus` replaces it.
- `-floor` — depth for the **off-focus** topics of a focused source (default
  `none`: no cards of their own). Only meaningful with `-focus`.
- `-density` — depth of the split (overrides `kb.yml card_density`). Under
  `-focus` it sets the depth *inside* the focus.
- `-cards <N>` — a **maximum** card count (a ceiling, **never a quota**):
  partitioning stops at the finest meaningful boundary and never invents or
  fragments topics to reach N.
- `-file-summary` / `-no-file-summary` — per-run override of the area's
  `kb.yml file_summary` setting (§2.1). The N=1 short-circuit applies even
  with `-file-summary`: a source producing only one topic card never gets a
  separate summary card. See §1.7.
- `-dir-summary` / `-no-dir-summary` — per-run override of the area's
  `kb.yml dir_summary` setting (§2.1). The N=1 short-circuit applies even with
  `-dir-summary`. See §1.8.
- `-domain` / `-level` / `-quotes` / `-no-quotes` — override domain / profile.

### 4.2 Granularity model (three dials)

- `card_unit` — *where* cuts can fall: `repo | directory | file | section`.
  Default is adaptive (the tool picks).
- `card_split` — *whether* to split a unit: `auto | never`. Default is adaptive
  (≈ `auto`); `never` forces one card per unit even when it is dense. Setting
  `auto` only makes the default behavior explicit.
- `card_density` — *how deep* to split: `coarse | normal | fine | exhaustive`. For
  one report this is roughly the difference between ~2 / ~4 / ~8 / ~16 cards
  (themes → section groups → sections → subsections). Density expresses
  willingness to spend cards; **cohesion is the floor** — it cannot manufacture
  distinctions the content lacks. Depth may be non-uniform via `density_overrides`.

All three are *optional overrides* of the adaptive proposal; omit them to let
`/kb-card` choose.

Depth may also be made non-uniform by **topic** rather than by section name —
see `-focus` (§4.5). `density_overrides` needs a heading you can name, which you
cannot write before a long source has been segmented; a focus directive says
what you want in prose and lets the segmentation pass decide which topics it
lands on.

### 4.3 Pipeline

1. Resolve scope + area config (`kb.yml`) and the effective profile/density. On
   first run, auto-create `.kb/` and bootstrap a default `kb.yml` if none is found.
   Load any `focus` directive for each source in scope (from `-focus`, else the
   one recorded in `segmentation.yml`).
2. **Segment:** propose boundaries (adaptive, honoring overrides), reconcile
   against `segmentation.yml`, present the delta for review — for a focused
   source, scan topics coarsely first and cut deep only inside the focus
   (§4.5) — record every
   deliberate non-carding decision in `excluded:` (with `decided:`/
   `decided_on:`, §3.1), then **checkpoint**: write `segmentation.yml` with
   `status: pending` on entries whose bodies are not yet authored. (`-plan`
   stops here.)
3. **Author/refresh:** distill each new/refreshed/re-segmented scope per the
   profile; reconcile tags; extract `meta`; assemble frontmatter; linkify known
   terms; write the card; clear the entry's `status: pending`.
3b. **Dir-summary:** after all per-source cards are written for a directory, if
    `dir_summary` is `on` and the directory has ≥2 distinct sources, refresh
    the dir_summary card when the directory's collective content moved —
    signaled by `kbi manifest-sync` reporting `dir_hash: changed` (§3.2,
    §5.8); skip when unchanged.
4. Retire orphans; prune `excluded`/absorbed entries for deleted files; run
   `kbi manifest-sync` to finalize hashes/fingerprint; report, including a
   `Decisions made` section for newly recorded decisions. (Does not run
   `kbi`.)

### 4.4 Reconcile outcomes

On re-run, each existing card is classified:

- **keep** — `source_hash` unchanged.
- **refresh** — source changed but the boundary still resolves (validated
  semantically against `scope.section`/`signature`) → regenerate content, keep
  the boundary.
- **re-segment** — source changed and the boundary no longer resolves → break the
  lock and escalate that source to review.
- **orphan** — the source is gone → retire the card.
- **new** — an uncarded section/source appeared → propose a new card.

Beyond the cards themselves:

- **settled** — a file covered by a hash-matching `excluded:` or hashed
  `supersedes`/`exported_as` entry → skipped entirely: no reads, no
  re-evaluation, not re-flagged at review.
- **reopened** — an excluded/absorbed file whose recorded hash drifted → the
  file re-surfaces as **new** and the recorded decision is re-decided (the
  only time a settled decision is re-asked).
- **pruned** — an excluded/absorbed file deleted from disk → its entry (and
  any `refines:` pointer to it) is removed; nothing to re-decide.
- **resume** — an entry still marked `status: pending` with a matching
  `source_hash` → its plan and decisions are settled; authoring continues
  directly without re-running segmentation.
- **off-focus** — a topic of a focused source that does not match the stored
  `interest` → recorded in the directive's `resolved.out` and *not* surfaced as
  **new**. This is the one classification that suppresses review, and it is why
  `file_summary` is forced on for focused sources (§4.5).

### 4.5 Focus — non-uniform depth by topic

`-focus "<prose>"` answers a case the density dials cannot: an hour-long lecture
covers a dozen topics and you want real cards for one of them. Rejecting the
other eleven by hand is both a review burden and a token cost — they get
distilled before you can discard them — and nothing durable records the choice,
so the next refresh proposes them all again.

A focus directive is a *standing* instruction attached to the source:

```bash
/kb-card 2026-03-14-marx-lecture.md \
    -focus "communism sound in principle vs unworkable in practice, and why"
```

**What it does to segmentation.** The pass runs in two stages. First a coarse
scan of the *whole* source to enumerate its top-level topics — titles and
signatures only, no distillation. Then each topic is matched semantically
against `interest`, and deep cuts are made only inside the ones that match. The
subsections of off-focus topics are never enumerated and their bodies are never
authored, so the depth decision happens *before* the expensive step rather than
after it. The whole-source scan is not avoidable; fine segmentation and body
distillation of the topics you did not ask for is.

**Breadth is preserved by the file_summary.** A focus directive forces
`file_summary` on for its source and disables the N=1 short-circuit. The summary
card carries the source's overall message and its full topic list, so a focused
source is *shallower* outside the focus, never absent. Set `-floor coarse` if
you additionally want a shallow card per off-focus topic; the default `none`
leaves that job to the summary.

**Focus vs. `excluded:`.** Both record a deliberate narrowing, with opposite
drift semantics — and that is the point:

|                  | `excluded:`                    | `focus:`                      |
|------------------|--------------------------------|-------------------------------|
| Granularity      | whole file                     | topics within one file        |
| Keyed by         | `source_hash`                  | nothing — prose only          |
| On content drift | re-opens; file re-surfaces new | re-applied unchanged          |
| Says             | "judge this again if it moves" | "keep giving me this from it" |

An exclusion is a decision about a file that may deserve revisiting. A focus is
a description of what you want, which does not stop being true because the
speaker added a paragraph. Consequently a focus directive stores no hash, and
`kbi decisions` lists it on every audit rather than treating it as settled.

**Honesty.** Every card from a focused source records `meta.focus: "<interest>"`
so neither you nor a later reader mistakes a six-minute distillation for a
treatment of the whole lecture. The review gate reports the focus and both
`resolved` lists, so a topic dropping out of scope is visible.

## 5. The `kbi` Indexer and Catalog Config (catalog-side)

`kbi` discovers files, computes a render-independent index model, and emits it
through a renderer. The config path is a **required positional argument**:

```
python3 kbi.py <config.yml>
```

There is no default-config fallback — a run without a config errors out. Use
`python3 kbi.py --sample-config [PATH]` to scaffold a starter config (defaults to
`kbi.yml`; `--sample-keywords [PATH]` does the same for a keyword file), and
`--output <path>` to override `output.file`. The sample commands create any
missing parent directories in `PATH`.

### 5.1 Config schema

- `directories.include` — list of root paths to scan (the registry of indexed
  repos). `directories.exclude` — glob patterns to prune.
- `keywords.files` — optional keyword files driving the Keyword view. Each
  entry is either a plain string (global — applied to all domains) or a dict
  `{path: ..., domain: ...}` (domain-scoped). The `domain` value is a single
  domain name or a list of names; the file is included when the current
  partition's domain matches any entry in the list. In the unpartitioned case all
  keyword files are used. For `NONE_DOMAIN` (domainless files in a partitioned
  index) only global files apply.
- `output.file` — for `freeplane`, the `.mm` output file; for `markdown`, the
  output **directory** for the index files.
- `output.format` — `freeplane` (default) or `markdown`. Selects *only*
  serialization; both formats render the same model (D16).
- `output.partition_by_domain` — `auto | on | off` (default `auto`): partition the
  index by domain if any file has one (`auto`), always (`on`), or never — a single
  flat index (`off`). Use `off` for a general/deep index that incidentally spans a
  domained tree.
- `output.views` — optional per-view emission map; each of `file_system`,
  `keyword`, `tag`, `word`, `dependencies`, `glossary` is `auto | on | off`
  (default `auto`; see §5.3). The **word** index is **opt-in** (`auto` resolves to
  off for both renderers); enable it with `views: { word: on }`. When off it is
  not even computed, so it adds no build time — prefer `kbi search` (§5.6) for
  ad-hoc lookups.
- `types` — optional `{include: [...]}` or `{exclude: [...]}` selecting which
  **built-in** types to index. The built-in types are `card` (`.kb.md`),
  `markdown` (`.md`/`.markdown`), and `freeplane` (`.mm`). Handlers are built in;
  the config only includes/excludes them by name. Omit `types` to index all.
- `update_cards.ignore_unmanaged` — optional list of paths or globs (`~`
  expanded) left out of the `--update-cards` unmanaged-directory report (§5.7),
  e.g. code checkouts that will never get cards. Affects only the report, not
  what is indexed.
- `extends` — optional path to a base config (relative to this file, `~`
  expanded). The base loads first and this file merges over it: mappings merge
  key by key with this file winning, while lists and scalars replace the base
  value (`[]` clears an inherited list). Bases may chain; cycles are an error.
  Use it when several catalogs share a registry and differ only in renderer,
  e.g. a markdown catalog that extends the Freeplane config and overrides just
  `output` and `keywords` (see §5.5).

### 5.2 Scoping via `types`

A file is **classified by its most-specific built-in type** (e.g. `.kb.md` is a
`card`, not `markdown`), then indexed iff that type is enabled. So:

- **Card-only (catalog):** `types: { include: [card] }` → only `.kb.md` cards.
- **Deep, without the summaries:** `types: { exclude: [card] }` → all content
  *except* cards. Because `.kb.md` classifies as `card`, excluding `card` drops
  those files entirely — they do **not** fall through to the `markdown` handler.
- **Deep, everything:** omit `types` → all built-in types (cards parsed
  card-aware).

### 5.2a Self-index skip (provenance marker)

kbi stamps every index it writes (`.mm` and `.md`) with an invisible marker —
the comment `<!-- kbi:generated v=N at=<UTC> -->`. On discovery, kbi skips any
file whose head carries the `kbi:generated` token, so a generated index sitting
inside a scanned tree is **not re-ingested as source** (which would otherwise
balloon the word index with one index's words counted into another). Notes:

- The marker is an XML/HTML comment: invisible in Freeplane and in rendered
  markdown. In `.mm` it sits just inside `<map>` (where Freeplane writes its own
  comment), so it survives Freeplane's loader.
- Detection is by **content**, not filename — robust to renames and to *which*
  config produced the file. The configured `output.file` is also excluded
  separately.
- **Transition:** an index generated before this feature lacks the marker and is
  not recognised until it is **regenerated once** with current kbi. Until then,
  exclude it manually (`directories.exclude`) if it is being re-indexed.

### 5.3 The index model and views

`kbi` builds one model from whatever the handlers extract, then a renderer
serializes it; `output.format` chooses *only* the serialization (D16). The model
is **partitioned by domain** — a file's domain is its card frontmatter `domain`,
else the nearest `kb.yml` domain, else none. Partitioning is conditional: a `none`
bucket holds domainless files when *some* files have a domain; the partition layer
is absent when *no* file does.

Within each domain, every **view** is a *key → file-location* mapping — a
navigational index that links to files, it does not contain their content (open a
linked file to read it):

- **File System** — directory tree → file links.

  *Directory node annotation:* if a `kind: dir_summary` card exists whose
  `source` resolves to that directory, annotate the directory node with its `>`
  essence and do **not** render the dir_summary card as a child leaf. See §1.8.

  *File node annotation:* if a `kind: file_summary` card exists for that source,
  use its `>` essence and do not render that card as a leaf; else if exactly one
  topic card exists for that source, use that card's essence (and still render it
  as a leaf); else (≥2 topic cards, no file_summary card) the file node has no
  annotation. See §1.7.
- **Word** — significant word → file links. **Opt-in** (off by default); see §5.6
  for the preferred ad-hoc alternative.
- **Keyword** — keyword hierarchy (from `keywords.files`) → file links.
- **Tag** — tag → file links (freeplane node-tags or card frontmatter tags).
- **Dependencies** — card → links to the cards it `builds_on` (cards only).
- **Glossary** — defined term → link to its defining card (cards only).

A leaf links to the indexed file (`LINK` in freeplane, `[label](<path>)` in
markdown), labeled by the card title (for `.kb.md`) or the filename.

**Emission** is controlled by `output.views.<view>` (`auto|on|off`). `auto` is the
renderer default: include-if-data for every view, **except** the word index, which
is **opt-in** — `auto` resolves to off for both renderers. Enable it with
`views: { word: on }`. While off it is not computed at all (no build-time cost);
for ad-hoc full-text lookups use `kbi search` (§5.6) instead.

### 5.4 Renderer output structure

- **`freeplane` (`.mm`)** — a `Navigation Index`; when partitioned, a branch per
  domain, each holding its view branches; when not, the views sit at the root.
- **`markdown`** — a directory: `INDEX.md` plus one `<domain>.md` per domain (when
  partitioned), or just `INDEX.md` holding the views (when not). Each file opens
  with a file-type-agnostic how-to header, then a section per view.

### 5.5 Catalog config example

```yaml
directories:
  include:
    - "/home/jon/dev/BSFL"
    - "/home/jon/dev/research/SDV-research"
  exclude: ["**/.git/**", "**/__pycache__/**"]
keywords:
  files:
    - "/home/jon/dev/kb/keywords-global.txt"       # global: all domains
    - path: "/home/jon/dev/kb/keywords-sdv.txt"    # domain-scoped
      domain: "sdv"
output:
  file: "/home/jon/dev/kb/index"
  format: "markdown"
types:
  include: [card]
```

A second catalog over the same registry can extend this one and override only
what differs (R-CFG-016..020):

```yaml
extends: catalog.yml          # resolved relative to this file
keywords:
  files: []                   # replaces, not appends to, the inherited list
output:
  file: "/home/jon/dev/kb/index.mm"
  format: "freeplane"
```

### 5.6 Searching the indexed files — `kbi search`

```
python3 kbi.py search <config.yml> PATTERN [backend args...]
```

`search` resolves the **exact same file set** the config would index (same
`types`, directory excludes, and generated-file skip), then runs **ripgrep** over
those files — falling back to **grep** if `rg` is not on `PATH`. This is the
on-demand replacement for the word index: full-text search scoped to precisely the
indexed set, with nothing pre-materialised.

- The `PATTERN` is the search regex; any further arguments are **passed through**
  to the backend (e.g. `-i`, `-C2`, `-l`, `-w`).
- `.mm` files are searched as raw XML (matches land on `TEXT="…"` lines); `.md`
  and `.kb.md` are searched as text.
- Exit status follows the backend: `0` = match found, `1` = no match, `2` = error
  (bad config, no backend, etc.).

```bash
kbi.py search configs/Study25.yml "a-core" -i        # case-insensitive
kbi.py search configs/Study25.yml "TODO|FIXME" -l    # list matching files only
```

### 5.7 `kbi --update-cards` — auto-refresh stale cards before indexing

```
python3 kbi.py --update-cards <config.yml>
```

`--update-cards` resolves the same directory set the config would index, then for each
directory that contains a `.kb/segmentation.yml`:

1. **Compute the current `dir_fingerprint`**: hash of sorted
   `{filename, size, mtime_ns}` tuples for all non-hidden files outside `.kb/`
   in that directory. This is pure `os.stat()` — no file reads.
2. **Compare** to the `dir_fingerprint` stored in `segmentation.yml`.
3. If they differ (or `segmentation.yml` is absent, or has no `dir_fingerprint`):
   mark the directory **stale**.
4. For each stale directory, write a **content delta file** to
   `<tmpdir>/kbi-update/<dir-slug>.delta.yml` and invoke:
   ```
   claude -p '/kb-card --delta <delta-file>'
   ```
   Wait for completion before proceeding to the next directory. The delta is
   authoritative (computed from the manifest's recorded hashes) and strictly
   scopes the agent's work: `unchanged` (count — untouchable), `changed`
   (path, old/new hash, bound card slugs), `new`, `deleted`, `reopened`
   (a recorded exclusion/supersession whose input drifted), `pending`
   (checkpointed entries from an interrupted run — resume authoring, no
   re-analysis), `bootstrap`.
   Each `changed` entry also carries a unified `diff` when the previous
   content is recoverable — the directory is a git work tree and the HEAD
   version matches the recorded hash (guaranteed right after an auto-commit,
   see below) — and the diff is ≤200 lines (`.mm` sources are diffed at the
   mm2md level). Small diffs let the agent refresh cards without re-reading
   whole sources. If the delta file cannot be written, the plain `/kb-card`
   invocation is used and the agent re-derives the delta.
5. After all stale directories are refreshed, proceed with normal indexing.

The mtime fingerprint is backed by a content-level check: when the fingerprint
differs but every tracked source's bytes still match its recorded
`source_hash`, the directory is treated as current (no Claude invocation).
Files absorbed into a card via `supersedes` / `exported_as` / `refines` count
as tracked for this check — a superseded or exported file still present on
disk never marks the directory stale. When such an entry records a
`source_hash` (dict form, §3.2), content drift in the absorbed file *does*
mark the directory stale so the supersession decision can be re-decided.
Files in the manifest's `excluded:` section (§3.1) behave the same way:
tracked-and-unchanged while their hash matches, stale on drift, and a
deletion never triggers a refresh (the entry is pruned at the next
reconcile).

**Fail fast.** The refresh loop aborts early when the Claude CLI output
reports a spend/usage limit, or after two consecutive nonzero exits. The
remaining directories are listed and stay stale; the next `--update-cards` run picks
them up.

**Auto-commit.** After each successful refresh, if the directory is inside a
git work tree, kbi commits that directory's `.kb/` changes — and nothing else
(`git add -A -- .kb` + `git commit --only -- .kb`, so changes staged elsewhere
in the repository are neither committed nor disturbed). The message is
`kb: refresh knowledge cards for <repo-relative-dir> (kbi --update-cards)` with a
`Signed-off-by` trailer from the repository's git identity (`git commit -s`);
when the run's report contains a `Decisions made` section, it is embedded in
the commit body, making `git log` a durable journal of headless decisions.
Nothing is ever pushed. Opt out per run with `--no-commit`, or per area with
`update_commit: false` in the nearest `.kb/kb.yml`.

If `--update-cards` is combined with a normal index run, the refresh pass runs first.
A directory without a `segmentation.yml` (no cards authored yet) is not refreshed:
`--update-cards` updates existing card sets; it does not bootstrap new areas.

**Unmanaged-directory report.** After the managed scan, `--update-cards` lists
unmanaged directories that hold card sources, so areas needing a first
`/kb-card` run are visible:

- Only directories the config would index are visited (include roots, minus
  `directories.exclude` and hidden directories).
- Card sources are `.md`, `.markdown` and `.mm` files, minus `*.kb.md` cards and
  the source excludes in effect (the built-ins `CLAUDE.md`, `*.mm.md`, `*.summary.md`,
  `*.conflict*`, minus any lifted by the nearest `kb.yml`
  `override_default_source_exclude`, plus its `source_exclude`). Binary
  formats (`.pdf`, `.docx`, `.pptx`) are not counted.
- A fully unmanaged subtree is listed once, at its top: the directory whose
  parent is managed, is an include root, or is unmanaged but has a managed
  descendant. Its count covers the whole subtree. For example, if
  `tech-research/` is unmanaged but `tech-research/sdsi/` is managed,
  `tech-research/debian/` is listed rather than `tech-research/`.
- An unmanaged directory that is not listed that way (an include root, or one
  with a managed descendant) but holds card sources itself is listed with those
  files alone, marked `(files in this directory only)`.
- Directories with a managed ancestor are listed first, then the rest; each
  group is sorted by source count, descending.
- `update_cards.ignore_unmanaged` in the config (§5.1) silences directories that
  will never get cards, such as code checkouts.

To get this report alone, without checking staleness, refreshing cards,
committing or building an index, run:

```
python3 kbi.py list-unmanaged <config.yml>
```

```
--update-cards: 2 unmanaged directories under managed areas (source files; run /kb-card to bootstrap):
  269  /home/jon/dev/advisor/council-meetings
    5  /home/jon/dev/research/tech-research/debian
--update-cards: 1 other unmanaged directory (source files; silence with update_cards.ignore_unmanaged):
  27  /home/jon/dev/research/competitive-analysis
```

**Note:** `claude -p /kb-card` uses the slow path (Claude CLI). On large trees
with many stale directories, this can be slow. `--update-cards` is intended for
scheduled or pre-commit use, not interactive indexing.

### 5.8 `kbi hash` / `kbi manifest-sync` / `kbi decisions` — manifest helpers

Owned-by-tooling verbs so `/kb-card` never hand-computes hashes or
serializations, and so headless decisions stay auditable:

```
python3 kbi.py hash <file>...        # sha256:<hex>  <path> — canonical source_hash
python3 kbi.py manifest-sync [<dir>] # refresh a manifest's derivable fields
python3 kbi.py decisions [<root>]    # list decided: auto entries, newest first
```

- `hash` prints the canonical KB content hash per file: sha256 of the **raw
  bytes** of the named file. For `.mm` sources this is the `.mm` itself,
  never its mm2md conversion.
- `manifest-sync` recomputes, from current on-disk bytes: every card's
  `source_hash` (local file sources), hashed `supersedes`/`exported_as`/
  `excluded` entries (dict form only — bare strings stay untracked),
  `dir_hash` on dir_summary entries (canonical formula, §3.2),
  `dir_fingerprint`, and the top-level `updated` date. It reports what
  changed and warns about missing/unreadable sources without touching their
  entries. Because it **ratifies current content as the decided state**,
  `/kb-card` runs it only as the final step of a successful pass — never to
  silence unreviewed drift. YAML comments and formatting are normalized on
  rewrite. It also warns about entries still marked `status: pending`
  (unauthored bodies from an interrupted run), and reports the number of
  `focus` directives in effect. A focus directive holds no derivable field, so
  it is preserved verbatim.
- `decisions` walks the tree under `<root>` (default `.`) for managed
  directories and prints every `decided: auto` entry (exclusions and hashed
  `supersedes`/`exported_as` records written headlessly by delta mode),
  newest first — the durable audit trail for unattended `--update-cards` runs.
  `--all` includes `decided: user` entries too. **`focus` directives are always
  listed**, whatever their `decided:` value: unlike an exclusion, a focus does
  not settle — it re-shapes every subsequent pass, so it belongs in every audit. Accepting a decision is
  free (do nothing); overriding is a manifest edit (set `decided: user`) or
  an interactive `/kb-card` run. Decisions also appear in each run's
  `Decisions made` report section and in the auto-commit message bodies.

## 6. Consumer Subscription Model

Consumers (council members, projects, ad-hoc sessions) **subscribe** to a domain
by referencing its slice — they pull; the KB never pushes.

- **Index location (convention):** `~/dev/kb/index/<domain>.md` (a per-domain
  navigational index of links, not content).
- **Shared protocol once:** the generic retrieval protocol (scan the index by
  tag / title to find candidate cards → open the linked cards → read their content
  there) lives in the council `CLAUDE.md`.
- **Per-member subscription:** each member's `CLAUDE.md` declares only *which*
  slice(s) it subscribes to. Because `CLAUDE.md` loads up the directory tree, a
  member-only session inherits the shared protocol automatically.
- **Project subscription:** a project declares `draws_on: [<domain>]` in its
  `kb.yml`, or references the slice directly in its `CLAUDE.md`.
