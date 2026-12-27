#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.8"
# dependencies = [
#   "PyYAML>=6.0",
#   "jsonschema>=4.0",
# ]
# ///
"""
Knowledgebase Indexer - Builds navigational indexes over structured file collections.

This is the main entry point that implements the functionality described in kbi_PRD.md.
It computes a render-independent index model with four navigation views, then emits
it through a renderer (Freeplane .mm mind map by default; a Markdown renderer is
planned). The four views are:
- File System Index: Hierarchical directory structure
- Keyword Index: Context-sensitive search results
- Tag Index: Tag-based file organization
- Word Index: Significant word frequency index
"""

import sys
import argparse
import glob
import hashlib
import os
import fnmatch
import re
import subprocess
from pathlib import Path
from typing import List, Dict, Any, Optional
import traceback
import time

# Import our modules
from config import ConfigLoader

# Import from the main handlers module
from core_handlers import handler_registry, HierarchicalNode

from handlers.freeplane_handler import FreeplaneHandler
from handlers.markdown_handler import MarkdownHandler
from handlers.card_handler import CardHandler
from search import HierarchicalSearchEngine, SearchResultAggregator
from keywords import load_keyword_files, KeywordProcessor
from mindmap_generator import FreeplaneMapGenerator
from markdown_renderer import MarkdownIndexRenderer
from index_model import file_is_generated, CardGroup
from handlers.card_handler import is_file_summary, is_dir_summary
from word_filter import SignificantWordFilter
from logging_config import AppLogger, LoggedOperation, create_component_logger


# Built-in file types: (name, extensions, handler). Handlers are part of kbi — the
# config selects among these by name (`types` include/exclude); it never declares
# them. A file is classified by its most-specific (longest-extension) matching type.
BUILTIN_TYPES = [
    ("card", [".kb.md"], "CardHandler"),
    ("freeplane", [".mm"], "FreeplaneHandler"),
    ("markdown", [".md", ".markdown"], "MarkdownHandler"),
]


# Built-in source-exclude patterns applied by --update-cards's staleness check even
# when no kb.yml is present.  Users extend them via kb.yml `source_exclude`, and
# lift individual ones for an area via kb.yml `override_default_source_exclude`
# (e.g. CLAUDE.md in a repo whose CLAUDE.md files ARE the content; R-UPD-STALE-007).
# Hidden files (.*) are always excluded separately.
_DEFAULT_SOURCE_EXCLUDE = [
    '*.conflict*',   # Google Drive / OneDrive sync-conflict artefacts
    '*.mm.md',       # mm2md converted outputs (derived, not source)
    '*.summary.md',  # /distill -save summaries; the card is made from the original (D15)
    'CLAUDE.md',     # Claude Code project instructions — never a KB source
]


class KnowledgebaseIndexer:
    """Main application class for generating knowledge indexes (render-independent model, pluggable renderers)."""
    
    def __init__(self, config: Dict[str, Any]):
        """Initialize with configuration."""
        self.config = config
        self.debug = False
        self.logger = create_component_logger('main')
        
        # Initialize components
        self.config_loader = ConfigLoader()
        self.search_engine = HierarchicalSearchEngine()
        self.result_aggregator = SearchResultAggregator()
        self.keyword_processor = KeywordProcessor()
        
        # Register handlers
        handler_registry.register_handler('FreeplaneHandler', FreeplaneHandler)
        handler_registry.register_handler('MarkdownHandler', MarkdownHandler)
        handler_registry.register_handler('CardHandler', CardHandler)
        
        self.logger.info("KnowledgebaseIndexer initialized successfully")
    
    def set_debug(self, debug: bool):
        """Enable or disable debug output."""
        self.debug = debug
        self.search_engine.set_debug(debug)
        self.keyword_processor.set_debug(debug)
    
    def _enabled_types(self) -> List[str]:
        """Type names enabled by config `types`: include (whitelist) | exclude
        (blacklist) | neither (all built-in types)."""
        names = [t[0] for t in BUILTIN_TYPES]
        spec = self.config.get('types') or {}
        if spec.get('include') is not None:
            inc = set(spec['include'])
            return [n for n in names if n in inc]
        if spec.get('exclude') is not None:
            exc = set(spec['exclude'])
            return [n for n in names if n not in exc]
        return names

    def _type_of(self, filename: str):
        """The file's type = its most-specific (longest-extension) matching built-in
        type, or None. So `foo.kb.md` is a `card`, not `markdown`."""
        best, best_len = None, -1
        for name, exts, _ in BUILTIN_TYPES:
            for e in exts:
                if filename.endswith(e) and len(e) > best_len:
                    best, best_len = name, len(e)
        return best

    def _builtin_handler(self, type_name: str):
        for name, exts, handler_name in BUILTIN_TYPES:
            if name == type_name:
                return handler_registry.get_handler(handler_name, {'extensions': exts})
        return None

    @staticmethod
    def _path_excluded(path_str: str, exclude_patterns: List[str]) -> bool:
        """Check if a path matches any `directories.exclude` pattern."""
        for pattern in exclude_patterns:
            # Handle ** patterns by converting to fnmatch-style
            if '**' in pattern:
                # Extract the directory name to exclude (e.g., "node_modules" from "**/node_modules/**")
                parts = pattern.strip('*').strip('/').split('/')
                for part in parts:
                    if part and part in path_str.split(os.sep):
                        return True
            elif fnmatch.fnmatch(path_str, pattern):
                return True
        return False

    def discover_files(self) -> List[str]:
        """Discover files in directories matching glob patterns, filtered to enabled built-in types.

        Optimized version that uses os.walk with early directory pruning for much better performance.
        """
        with LoggedOperation('main', 'file_discovery') as op:
            include_dir_patterns = self.config['directories']['include']
            exclude_dir_patterns = self.config['directories'].get('exclude', [])

            # Automatically exclude the output file to prevent self-indexing
            output_file = Path(self.config['output']['file']).resolve()
            self.logger.debug(f"Excluding output file from indexing: {output_file}")

            # Candidate extensions = every built-in type's extensions; a file is
            # kept only if its most-specific type is enabled (config `types`).
            enabled_types = set(self._enabled_types())
            supported_extensions = set()
            for _name, exts, _h in BUILTIN_TYPES:
                supported_extensions.update(exts)

            AppLogger.log_algorithm_step('main', 'starting_file_discovery', {
                'include_dir_patterns': len(include_dir_patterns),
                'exclude_dir_patterns': len(exclude_dir_patterns),
                'supported_extensions': len(supported_extensions)
            })

            self.logger.debug(f"Include directory patterns: {include_dir_patterns}")
            self.logger.debug(f"Exclude directory patterns: {exclude_dir_patterns}")
            self.logger.debug(f"Supported extensions: {sorted(supported_extensions)}")

            # Resolve include directories (simple patterns, not recursive glob)
            include_directories = []
            for pattern in include_dir_patterns:
                path = Path(pattern).expanduser()
                if path.exists():
                    if path.is_dir():
                        include_directories.append(path.resolve())
                    elif path.is_file():
                        include_directories.append(path.parent.resolve())
                else:
                    self.logger.warning(f"Include pattern does not exist: {pattern}")

            self.logger.info(f"Scanning {len(include_directories)} root directories")

            def is_excluded(path_str: str) -> bool:
                return self._path_excluded(path_str, exclude_dir_patterns)

            # Walk directories and collect files with early pruning
            all_files = set()
            dirs_scanned = 0
            dirs_pruned = 0

            for root_directory in include_directories:
                try:
                    for dirpath, dirnames, filenames in os.walk(str(root_directory)):
                        dirs_scanned += 1

                        # Prune excluded directories IN-PLACE to avoid descending into them
                        # This is the key optimization - we never visit excluded dirs
                        dirs_to_remove = []
                        for dirname in dirnames:
                            full_dir_path = os.path.join(dirpath, dirname)
                            if is_excluded(full_dir_path):
                                dirs_to_remove.append(dirname)
                                dirs_pruned += 1

                        for dirname in dirs_to_remove:
                            dirnames.remove(dirname)

                        # Process files in this directory
                        for filename in filenames:
                            file_path = os.path.join(dirpath, filename)

                            # Keep only files whose most-specific built-in type is enabled
                            if (any(filename.endswith(ext) for ext in supported_extensions)
                                    and self._type_of(filename) in enabled_types):
                                # Double-check the full path isn't in an excluded location,
                                # isn't the output file, and isn't a kbi-generated index
                                # (skip our own output anywhere in the tree, not just the
                                # configured output path — avoids self-recursion).
                                if (not is_excluded(file_path)
                                        and Path(file_path).resolve() != output_file
                                        and not file_is_generated(file_path)):
                                    all_files.add(file_path)

                        # Progress logging for large scans
                        if dirs_scanned % 1000 == 0:
                            self.logger.debug(f"Scanned {dirs_scanned} directories, pruned {dirs_pruned}, found {len(all_files)} files so far...")

                except PermissionError:
                    self.logger.warning(f"Permission denied accessing directory: {root_directory}")
                    continue
                except Exception as e:
                    self.logger.error(f"Error scanning directory {root_directory}: {e}")
                    continue

            # Convert to sorted list
            result_files = sorted(list(all_files))

            AppLogger.log_algorithm_step('main', 'file_discovery_complete', {
                'include_dirs': len(include_directories),
                'dirs_scanned': dirs_scanned,
                'dirs_pruned': dirs_pruned,
                'files_found': len(result_files)
            })

            self.logger.info(f"File discovery complete: {len(result_files)} files found (scanned {dirs_scanned} dirs, pruned {dirs_pruned})")

            return result_files
    
    def create_file_handlers(self, files: List[str]) -> Dict[str, Any]:
        """Assign each file the handler for its (enabled) built-in type."""
        handlers = {}
        enabled_types = set(self._enabled_types())
        for file_path in files:
            t = self._type_of(file_path)
            if t not in enabled_types:
                continue
            handler = self._builtin_handler(t)
            if handler and handler.validate_file(file_path):
                handlers[file_path] = handler
            elif self.debug:
                print(f"No handler found for: {file_path}")
        
        if self.debug:
            print(f"Created handlers for {len(handlers)} files")
        
        return handlers
    
    def build_file_system_index(self, files: List[str], handlers: Dict[str, Any],
                               exported_paths: Optional[set] = None) -> Dict[str, List[HierarchicalNode]]:
        """Build hierarchical file system index for non-card files.

        Card files are excluded here — they appear in `build_card_groups` instead,
        grouped under their source path with FS-view annotations (D21).

        `exported_paths` is the set of absolute paths that are format-export
        derivatives (e.g. a .pdf exported from a .pptx). They carry no independent
        content and are suppressed from the FS view.
        """
        file_system_index = {}
        skip = exported_paths or set()

        for file_path in files:
            handler = handlers.get(file_path)
            if not handler:
                continue
            if isinstance(handler, CardHandler):
                continue  # cards go through build_card_groups
            if file_path in skip:
                continue  # format-export derivative — absorbed by its source card group

            try:
                root_nodes = handler.get_root_nodes(file_path)
                file_system_index[file_path] = root_nodes

                if self.debug:
                    print(f"Indexed {file_path}: {len(root_nodes)} root nodes")

            except Exception as e:
                if self.debug:
                    print(f"Error indexing {file_path}: {e}")
                continue

        return file_system_index

    @staticmethod
    def _resolve_path_list(card_record: Dict[str, Any], field: str) -> List[str]:
        """Resolve a frontmatter list field of relative paths to absolute paths.

        Used for `exported_as` and `refines`. Returns a (possibly empty) list;
        URL entries are silently dropped.
        """
        file_path = card_record.get('file_path', '')
        raw = card_record.get(field) or []
        if isinstance(raw, str):
            raw = [raw]
        card_dir = Path(file_path).parent
        result = []
        for entry in raw:
            s = str(entry).strip()
            if not s or s.startswith(('http://', 'https://')):
                continue
            result.append(str((card_dir / s).resolve()))
        return result

    @staticmethod
    def _resolve_exported_as(card_record: Dict[str, Any]) -> List[str]:
        """Resolve the `exported_as` frontmatter list to absolute filesystem paths."""
        return KnowledgebaseIndexer._resolve_path_list(card_record, 'exported_as')

    @staticmethod
    def _resolve_refines(card_record: Dict[str, Any]) -> List[str]:
        """Resolve the `refines` frontmatter list to absolute filesystem paths.

        `refines` lists the superseded/absorbed source files that were folded into
        this canonical card. Those files carry no independent content and are
        suppressed from the FS view.
        """
        return KnowledgebaseIndexer._resolve_path_list(card_record, 'refines')

    @staticmethod
    def _parse_md_link_path(s: str) -> str:
        """Extract the path from a markdown link '[text](<path>)' or '[text](path)'.

        Returns the path portion, or `s` unchanged if it is not a markdown link.
        Angle-bracket form '[text](<path with spaces>)' is used when the path
        contains spaces (CommonMark spec); both forms are accepted here.
        """
        m = re.match(r'^\[([^\]]*)\]\(<([^>]*)>\)$', s)
        if m:
            return m.group(2)
        m = re.match(r'^\[([^\]]*)\]\(([^)]*)\)$', s)
        if m:
            return m.group(2)
        return s

    @staticmethod
    def _resolve_card_source(card_record: Dict[str, Any]) -> Optional[str]:
        """Resolve a card's `source` frontmatter to an absolute filesystem path.

        Returns None for pure-URL sources (no local path). A list source (URL +
        local capture) uses the first non-URL entry as the local path.
        Accepts paths written as markdown links ('[label](path)' or
        '[label](<path with spaces>)') and strips the link syntax.
        """
        file_path = card_record.get('file_path', '')
        source = card_record.get('source')
        if not source:
            return None
        if isinstance(source, list):
            local = next(
                (str(s).strip() for s in source
                 if not str(s).strip().startswith(('http://', 'https://'))),
                None
            )
            if local is None:
                return None
            source = local
        source = KnowledgebaseIndexer._parse_md_link_path(str(source).strip())
        if source.startswith(('http://', 'https://')):
            return None
        card_dir = Path(file_path).parent
        return str((card_dir / source).resolve())

    def build_card_groups(self, bfiles: List[str], card_records: Dict[str, Any]) -> Dict[str, CardGroup]:
        """Group card files by resolved source path and compute FS-view annotations.

        Implements the annotation rule from D21 / REFERENCE.md §1.7 / §5.3:
        - A `kind: file_summary` card → its essence annotates the source node
          and it is NOT rendered as a leaf (hide_summary_card=True).
        - A lone topic card (N=1, no file_summary) → its essence annotates the
          source node; the card IS still rendered as a leaf.
        - N≥2 topic cards with no file_summary → source node has no annotation.
        """
        groups: Dict[str, CardGroup] = {}

        for fp in bfiles:
            rec = card_records.get(fp)
            if not rec:
                continue
            if is_dir_summary(rec):
                continue  # dir_summary cards annotate directory nodes, not file groups
            source = self._resolve_card_source(rec)
            if source is None:
                source = str(Path(fp).parent.parent.resolve())
            if source not in groups:
                groups[source] = CardGroup()
            label = rec.get('title') or Path(fp).name
            groups[source].cards.append((label, fp, rec.get('essence') or ''))
            for exp_path in self._resolve_exported_as(rec):
                if exp_path not in groups[source].exported_as:
                    groups[source].exported_as.append(exp_path)
            for ref_path in self._resolve_refines(rec):
                if ref_path not in groups[source].refines:
                    groups[source].refines.append(ref_path)

        for source, group in groups.items():
            card_recs = [(fp, card_records[fp]) for _, fp, _ in group.cards if fp in card_records]
            summary = [(fp, r) for fp, r in card_recs if is_file_summary(r)]
            topic = [(fp, r) for fp, r in card_recs if not is_file_summary(r)]

            if summary and topic:
                # file_summary exists alongside topic cards: hide the file_summary,
                # use its essence to annotate the source node
                fp, rec = summary[0]
                group.annotation = rec.get('essence', '')
                group.hidden_card = fp
            elif summary and not topic:
                # file_summary is the only card (no topic cards): show it as a leaf
                # (graceful fallback — spec says file_summary meaningful only with N≥2 topics)
                _, rec = summary[0]
                group.annotation = rec.get('essence', '')
                group.hidden_card = None
            elif len(topic) == 1:
                _, rec = topic[0]
                group.annotation = rec.get('essence', '')
                group.hidden_card = None

        return groups

    def build_dir_annotations(self, bfiles: List[str], card_records: Dict[str, Any]) -> Dict[str, str]:
        """Build abs_dir_path → essence mapping from kind: dir_summary cards."""
        dir_annotations: Dict[str, str] = {}
        for fp in bfiles:
            rec = card_records.get(fp)
            if not rec or not is_dir_summary(rec):
                continue
            dir_path = self._resolve_card_source(rec)
            if dir_path is None:
                dir_path = str(Path(fp).parent.parent.resolve())
            essence = rec.get('essence', '')
            if essence:
                dir_annotations[dir_path] = essence
        return dir_annotations

    @staticmethod
    def _compute_dir_fingerprint(directory: str) -> str:
        """SHA-256 hash of sorted {filename,size,mtime_ns} for non-hidden files outside .kb/."""
        entries = []
        try:
            for name in sorted(os.listdir(directory)):
                if name.startswith('.'):
                    continue
                full = os.path.join(directory, name)
                if os.path.isfile(full):
                    st = os.stat(full)
                    entries.append(f"{name},{st.st_size},{st.st_mtime_ns}\n")
        except OSError:
            pass
        digest = hashlib.sha256("".join(entries).encode()).hexdigest()
        return f"sha256:{digest}"

    @staticmethod
    def _effective_source_exclude(kb: Dict[str, Any]) -> List[str]:
        """Source-exclude patterns for one parsed kb.yml mapping (R-UPD-STALE-007).

        The built-in defaults, minus any named in
        `override_default_source_exclude` (exact pattern match), plus the
        area's own `source_exclude` patterns.
        """
        lifted = set(kb.get('override_default_source_exclude') or [])
        patterns = [p for p in _DEFAULT_SOURCE_EXCLUDE if p not in lifted]
        patterns.extend(kb.get('source_exclude') or [])
        return patterns

    @staticmethod
    def _load_source_exclude(source_dir: Path) -> List[str]:
        """Return the source-exclude glob patterns for source_dir.

        Resolved from the nearest ancestor `.kb/kb.yml` (nearest wins): the
        built-in _DEFAULT_SOURCE_EXCLUDE, minus the patterns it lists under
        `override_default_source_exclude`, plus its `source_exclude` patterns.
        With no kb.yml (or an unreadable one) the built-in defaults apply, so
        existing areas still get the standard artefact filters.
        """
        current = source_dir
        while True:
            kb_yml = current / '.kb' / 'kb.yml'
            if kb_yml.exists():
                try:
                    import yaml as _yaml
                    kb = _yaml.safe_load(kb_yml.read_text(encoding='utf-8')) or {}
                    return KnowledgebaseIndexer._effective_source_exclude(kb)
                except Exception:
                    break
            parent = current.parent
            if parent == current:
                break
            current = parent
        return list(_DEFAULT_SOURCE_EXCLUDE)

    @staticmethod
    def _content_hash_matches(path: Path, stored_hash: str) -> bool:
        """True if path's sha256 matches stored_hash (prefix compare).

        stored_hash may be a truncated prefix (e.g. 'sha256:5ca9f4a552e44df8');
        only as many characters as were stored are compared.  An unreadable
        file counts as a mismatch.
        """
        try:
            full = 'sha256:' + hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            return False
        return full.startswith(stored_hash)

    @staticmethod
    def _split_manifest_path_entry(entry: Any) -> tuple:
        """Return (path_str, stored_hash) from a manifest path entry.

        Accepts the bare-string form ('../foo.mm' — no hash tracked) and the
        dict form ({path: ../foo.mm, source_hash: sha256:...}).  The path may
        be written as a markdown link; URLs yield ('', '').
        """
        if isinstance(entry, dict):
            raw_path = str(entry.get('path', '') or '').strip()
            stored = str(entry.get('source_hash', '') or '').strip()
        else:
            raw_path = str(entry).strip()
            stored = ''
        p = KnowledgebaseIndexer._parse_md_link_path(raw_path)
        if not p or p.startswith('http'):
            return '', ''
        return p, stored

    @staticmethod
    def _file_hash(path: Path) -> str:
        """Canonical KB content hash: 'sha256:<hex>' of raw bytes; '' if unreadable."""
        try:
            return 'sha256:' + hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            return ''

    @staticmethod
    def _manifest_card_source_path(card: Dict[str, Any], kb_dir: Path) -> Optional[Path]:
        """Resolve a manifest card entry's `source` to an absolute local path.

        Returns None for pure-URL sources and empty values.  A list source
        (URL + local capture) resolves to its first non-URL entry.  Markdown
        link syntax is parsed transparently.
        """
        raw_source = card.get('source', '')
        if not raw_source:
            return None
        if isinstance(raw_source, list):
            local = next(
                (s for s in raw_source if not str(s).startswith('http')),
                None,
            )
            if local is None:
                return None
            raw_source = str(local)
        path_str = KnowledgebaseIndexer._parse_md_link_path(str(raw_source).strip())
        if path_str.startswith('http'):
            return None
        return (kb_dir / path_str).resolve()

    @staticmethod
    def _dir_content_delta(seg: Dict[str, Any], kb_dir: Path) -> Dict[str, Any]:
        """Compute the content delta between segmentation.yml and the directory.

        Returns a dict describing exactly what drifted — this is the payload
        of the --update-cards delta handoff, so /kb-card consumes it instead of
        re-deriving it:

          bootstrap  — True when no cards are recorded yet (first run)
          changed    — [{path, old_hash, new_hash, cards}] tracked sources
                       whose bytes no longer match their recorded hash
          new        — [path] untracked files with a tracked extension that
                       pass the source_exclude filters
          deleted    — [{path, cards}] tracked sources gone from disk
          reopened   — [{path, decision, old_hash, new_hash}] absorbed
                       (supersedes/exported_as/refines) or excluded files
                       whose recorded hash no longer matches — the recorded
                       decision needs re-deciding
          pending    — [slug] card entries checkpointed with
                       `status: pending` (plan written, body not yet
                       authored) — an interrupted run to resume
          unchanged  — count of tracked sources whose hash still matches

        Paths are relative to the source directory (kb_dir's parent).
        Pure-URL sources and dir_summary cards are skipped; a card without a
        source_hash is tracked-but-uncomparable (counted unchanged).  A
        deleted absorbed/excluded file is not drift — its entry is pruned at
        the next reconcile.
        """
        source_dir = kb_dir.parent
        delta: Dict[str, Any] = {'bootstrap': False, 'changed': [], 'new': [],
                                 'deleted': [], 'reopened': [], 'pending': [],
                                 'unchanged': 0}
        cards = seg.get('cards', []) or []
        if not cards:
            delta['bootstrap'] = True
            return delta

        def rel(p: Path) -> str:
            try:
                return os.path.relpath(str(p), str(source_dir))
            except ValueError:
                return str(p)

        # abs source path -> {'stored': hash-or-'', 'cards': [slugs]}
        tracked: Dict[Path, Dict[str, Any]] = {}
        # abs absorbed path -> {'stored': hash-or-'', 'decision': str}
        # Files absorbed into a card (supersedes / exported_as / refines) are
        # deliberately not carded separately; their presence on disk must not
        # look like a new untracked source.  Hashed entries (dict form)
        # re-open the decision on drift.
        absorbed: Dict[Path, Dict[str, str]] = {}
        for card in cards:
            slug = str(card.get('slug', '') or '')
            # A checkpointed entry: the plan (boundary + decisions) was
            # persisted but the card body was not yet authored — an
            # interrupted run to resume, regardless of content drift.
            if str(card.get('status', '') or '') == 'pending':
                delta['pending'].append(slug or str(card.get('file', '') or ''))
            for field in ('supersedes', 'exported_as', 'refines'):
                raw_list = card.get(field) or []
                if isinstance(raw_list, (str, dict)):
                    raw_list = [raw_list]
                for entry in raw_list:
                    p, stored = KnowledgebaseIndexer._split_manifest_path_entry(entry)
                    if not p:
                        continue
                    abs_p = (kb_dir / p).resolve()
                    if abs_p not in absorbed or stored:
                        absorbed[abs_p] = {'stored': stored,
                                           'decision': f"{field} of card '{slug}'"}
            # dir_summary cards use dir_hash, not source_hash; their source is
            # the directory itself ('..' relative to .kb/).  Skip them here.
            if card.get('kind') == 'dir_summary':
                continue
            source_path = KnowledgebaseIndexer._manifest_card_source_path(card, kb_dir)
            if source_path is None:
                continue
            rec = tracked.setdefault(source_path, {'stored': '', 'cards': []})
            if slug:
                rec['cards'].append(slug)
            if not rec['stored']:
                rec['stored'] = str(card.get('source_hash', '') or '')

        for source_path in sorted(tracked):
            rec = tracked[source_path]
            if not source_path.exists():
                delta['deleted'].append({'path': rel(source_path),
                                         'cards': rec['cards']})
                continue
            if source_path.is_dir():
                continue  # safety guard — should not happen for non-dir_summary cards
            if not rec['stored']:
                delta['unchanged'] += 1  # no hash recorded — nothing to compare
                continue
            full = KnowledgebaseIndexer._file_hash(source_path)
            if full and full.startswith(rec['stored']):
                delta['unchanged'] += 1
            else:
                delta['changed'].append({'path': rel(source_path),
                                         'old_hash': rec['stored'],
                                         'new_hash': full,
                                         'cards': rec['cards']})

        # Hashed absorbed entries: drift re-opens the supersession decision.
        for abs_p in sorted(absorbed):
            rec_a = absorbed[abs_p]
            if rec_a['stored'] and abs_p.is_file():
                full = KnowledgebaseIndexer._file_hash(abs_p)
                if not (full and full.startswith(rec_a['stored'])):
                    delta['reopened'].append({'path': rel(abs_p),
                                              'decision': rec_a['decision'],
                                              'old_hash': rec_a['stored'],
                                              'new_hash': full})

        # Files the author evaluated and deliberately excluded from carding.
        # While the recorded hash matches, the decision stands and the file is
        # treated as tracked-and-unchanged; drift re-opens the decision.
        excluded_paths: set = set()
        for entry in (seg.get('excluded', []) or []):
            p, stored = KnowledgebaseIndexer._split_manifest_path_entry(entry)
            if not p:
                continue
            abs_p = (kb_dir / p).resolve()
            excluded_paths.add(abs_p)
            reason = str(entry.get('reason', '') or '') if isinstance(entry, dict) else ''
            if stored and abs_p.is_file():
                full = KnowledgebaseIndexer._file_hash(abs_p)
                if not (full and full.startswith(stored)):
                    delta['reopened'].append({
                        'path': rel(abs_p),
                        'decision': f"excluded ({reason})" if reason else 'excluded',
                        'old_hash': stored,
                        'new_hash': full})

        # Check for new source files that have no card yet.  Two filters keep
        # noise out:
        #   1. source_exclude patterns (kb.yml + built-in defaults) — removes
        #      explicitly unwanted files regardless of extension.
        #   2. Extension heuristic — only consider files whose suffix matches
        #      an extension already tracked; this automatically excludes
        #      .pdf/.html/.log/.csv etc. from directories that only track .mm
        #      or .md sources.  Users add same-extension exclusions via kb.yml
        #      source_exclude, and lift built-in ones (e.g. CLAUDE.md) via
        #      override_default_source_exclude (R-UPD-STALE-007).
        tracked_exts = {p.suffix.lower() for p in tracked if p.suffix}
        if tracked_exts:
            exclude_patterns = KnowledgebaseIndexer._load_source_exclude(source_dir)
            try:
                for name in os.listdir(str(source_dir)):
                    if name.startswith('.'):
                        continue
                    if any(fnmatch.fnmatch(name, pat) for pat in exclude_patterns):
                        continue
                    candidate = (source_dir / name).resolve()
                    if not candidate.is_file():
                        continue
                    if candidate.suffix.lower() not in tracked_exts:
                        continue
                    if (candidate not in tracked
                            and candidate not in absorbed
                            and candidate not in excluded_paths):
                        delta['new'].append(rel(candidate))
            except OSError:
                pass
        delta['new'].sort()

        return delta

    @staticmethod
    def _delta_has_drift(delta: Dict[str, Any]) -> bool:
        """True if a _dir_content_delta result contains any drift or unfinished work."""
        return bool(delta['bootstrap'] or delta['changed'] or delta['new']
                    or delta['deleted'] or delta['reopened'] or delta['pending'])

    @staticmethod
    def _dir_content_changed(seg: Dict[str, Any], kb_dir: Path) -> bool:
        """Return True if the directory's content drifted from segmentation.yml.

        Thin wrapper over _dir_content_delta — see it for the drift rules.
        This is a content-level check that avoids false positives from mtime
        changes (git checkout, sync, touch) that trick the mtime-based
        dir_fingerprint into reporting stale when nothing actually changed.
        """
        return KnowledgebaseIndexer._delta_has_drift(
            KnowledgebaseIndexer._dir_content_delta(seg, kb_dir))

    def _scan_managed_directories(self, config: Dict[str, Any]) -> tuple:
        """Return (stale_dirs, current_count) for all managed directories.

        A managed directory is any directory with a `.kb/segmentation.yml`
        that contains a `dir_fingerprint` field.  Returns a 2-tuple:
          stale_dirs   — list of (abs_path_str, content_delta) tuples for
                         directories with real content drift; the delta is
                         the _dir_content_delta result, kept for the
                         /kb-card --delta handoff
          current_count — count of directories with no content drift

        Uses a two-level check:
          1. mtime-based dir_fingerprint (fast) — if unchanged, skip immediately.
          2. Content-based source_hash comparison — if dir_fingerprint changed but
             all source file contents are identical to their stored hashes, the
             directory is mtime-stale but content-current; skip Claude.
        """
        try:
            import yaml as _yaml
        except ImportError:
            print("Warning: PyYAML not available", file=sys.stderr)
            return [], 0

        include_dirs = (config.get('directories', {}) or {}).get('include', ['.'])
        if not include_dirs:
            include_dirs = ['.']

        visited: set = set()
        stale: list = []
        current_count = 0

        for inc in include_dirs:
            inc_path = Path(inc).resolve()
            for root, dirs, _files in os.walk(str(inc_path)):
                dirs[:] = sorted(d for d in dirs if not d.startswith('.'))
                seg_yml = Path(root) / '.kb' / 'segmentation.yml'
                try:
                    exists = seg_yml.exists()
                except PermissionError:
                    continue
                if not exists:
                    continue
                abs_dir = str(Path(root).resolve())
                if abs_dir in visited:
                    continue
                visited.add(abs_dir)
                try:
                    seg = _yaml.safe_load(seg_yml.read_text(encoding='utf-8')) or {}
                except Exception:
                    seg = {}
                stored_fp = seg.get('dir_fingerprint', '')
                current_fp = self._compute_dir_fingerprint(abs_dir)
                if current_fp == stored_fp:
                    current_count += 1
                    continue
                # dir_fingerprint changed — do a content-level check before
                # paying the Claude invocation cost.  Keep the computed delta
                # for the /kb-card --delta handoff.
                delta = self._dir_content_delta(seg, seg_yml.parent)
                if not self._delta_has_drift(delta):
                    current_count += 1
                else:
                    stale.append((abs_dir, delta))

        return stale, current_count

    # Card-source extensions counted by the unmanaged-directory report.  Only
    # text sources /kb-card distills directly; binary formats (.pdf, .docx,
    # .pptx) are left out because they flood the report from code checkouts.
    _UNMANAGED_SOURCE_EXTS = ('.md', '.markdown', '.mm')

    @staticmethod
    def _count_card_sources(filenames: List[str],
                            exclude_patterns: Optional[List[str]] = None) -> int:
        """Count files that /kb-card would treat as sources (not cards).

        exclude_patterns defaults to the built-in source excludes; the scan
        passes the directory's effective patterns (R-UPD-UNMG-001).
        """
        if exclude_patterns is None:
            exclude_patterns = _DEFAULT_SOURCE_EXCLUDE
        n = 0
        for name in filenames:
            if name.startswith('.') or name.endswith('.kb.md'):
                continue
            if not name.lower().endswith(KnowledgebaseIndexer._UNMANAGED_SOURCE_EXTS):
                continue
            if any(fnmatch.fnmatch(name, pat) for pat in exclude_patterns):
                continue
            n += 1
        return n

    def _scan_unmanaged_directories(self, config: Dict[str, Any]) -> tuple:
        """Return (under_managed, elsewhere) lists of unmanaged directories.

        Implements R-UPD-UNMG-001..005 (docs/kbi_PRD.md §6.5).

        Walks the same tree the indexer would visit (include roots, minus
        `directories.exclude` and hidden directories, minus the report-only
        `update_cards.ignore_unmanaged` paths).  Each entry is a
        (abs_path_str, source_count, own_only) tuple, sorted by count
        descending:

          - A fully unmanaged subtree (no `.kb/segmentation.yml` anywhere in
            it) holding card sources is reported once, at its top: the
            directory whose parent is managed, is an include root, or is
            unmanaged but has a managed descendant.  source_count covers the
            whole subtree; own_only is False.
          - An unmanaged directory that is not reported that way (an include
            root, or a directory with a managed descendant) but holds card
            sources directly is reported for those files alone; own_only is
            True.

        under_managed holds entries with a managed ancestor; elsewhere the
        rest.
        """
        dirs_cfg = config.get('directories', {}) or {}
        include_dirs = dirs_cfg.get('include', ['.']) or ['.']
        exclude_patterns = dirs_cfg.get('exclude', []) or []
        ignore_raw = ((config.get('update_cards') or {})
                      .get('ignore_unmanaged') or [])
        ignore_paths = []
        ignore_globs = []
        for entry in ignore_raw:
            expanded = os.path.expanduser(str(entry))
            if any(c in expanded for c in '*?['):
                ignore_globs.append(expanded)
            else:
                ignore_paths.append(str(Path(expanded).resolve()))

        def ignored(path_str: str) -> bool:
            for ip in ignore_paths:
                if path_str == ip or path_str.startswith(ip + os.sep):
                    return True
            return any(fnmatch.fnmatch(path_str, g) for g in ignore_globs)

        under: list = []
        elsewhere: list = []
        seen_roots: set = set()

        for inc in include_dirs:
            root = str(Path(inc).expanduser().resolve())
            if root in seen_roots or not os.path.isdir(root) or ignored(root):
                continue
            seen_roots.add(root)

            # One top-down walk records each directory; processing the list
            # in reverse visits children before parents for the aggregation.
            managed: Dict[str, bool] = {}
            own: Dict[str, int] = {}
            children: Dict[str, List[str]] = {}
            order: List[str] = []
            # Effective source excludes per directory: inherited from the
            # parent unless the directory carries its own .kb/kb.yml.
            src_excl: Dict[str, List[str]] = {}
            for dirpath, dirnames, filenames in os.walk(root):
                parent_dir = os.path.dirname(dirpath)
                if (parent_dir in src_excl and not os.path.isfile(
                        os.path.join(dirpath, '.kb', 'kb.yml'))):
                    src_excl[dirpath] = src_excl[parent_dir]
                else:
                    src_excl[dirpath] = self._load_source_exclude(Path(dirpath))
                dirnames[:] = sorted(
                    d for d in dirnames
                    if not d.startswith('.')
                    and not self._path_excluded(os.path.join(dirpath, d),
                                                exclude_patterns)
                    and not ignored(os.path.join(dirpath, d)))
                is_managed = os.path.isfile(
                    os.path.join(dirpath, '.kb', 'segmentation.yml'))
                managed[dirpath] = is_managed
                own[dirpath] = 0 if is_managed else self._count_card_sources(
                    filenames, src_excl[dirpath])
                children[dirpath] = [os.path.join(dirpath, d) for d in dirnames]
                order.append(dirpath)

            has_managed: Dict[str, bool] = {}
            total: Dict[str, int] = {}
            for d in reversed(order):
                kids = [k for k in children[d] if k in managed]
                has_managed[d] = managed[d] or any(has_managed[k] for k in kids)
                total[d] = own[d] + sum(total[k] for k in kids)

            # Report pass: descend through managed directories and through
            # unmanaged directories that still contain a managed descendant;
            # stop at the top of each fully unmanaged subtree.
            stack = [(root, False)]
            while stack:
                d, anc_managed = stack.pop()
                kids = [k for k in children[d] if k in managed]
                if managed[d]:
                    stack.extend((k, True) for k in kids)
                    continue
                bucket = under if anc_managed else elsewhere
                if d != root and not has_managed[d]:
                    if total[d]:
                        bucket.append((d, total[d], False))
                    continue
                if own[d]:
                    bucket.append((d, own[d], True))
                stack.extend((k, anc_managed) for k in kids)

        def key(e):
            return (-e[1], e[0])
        return sorted(under, key=key), sorted(elsewhere, key=key)

    @staticmethod
    def _print_unmanaged_report(under: list, elsewhere: list,
                                prefix: str = '--update-cards') -> None:
        """Print the unmanaged-directory report (see _scan_unmanaged_directories)."""
        def emit(entries):
            width = len(str(max(e[1] for e in entries)))
            for d, count, own_only in entries:
                note = '  (files in this directory only)' if own_only else ''
                print(f"  {count:>{width}}  {d}{note}", flush=True)

        if under:
            print(f"{prefix}: {len(under)} unmanaged director"
                  f"{'ies' if len(under) != 1 else 'y'} under managed areas "
                  f"(source files; run /kb-card to bootstrap):", flush=True)
            emit(under)
        if elsewhere:
            print(f"{prefix}: {len(elsewhere)} other unmanaged director"
                  f"{'ies' if len(elsewhere) != 1 else 'y'} "
                  f"(source files; silence with update_cards.ignore_unmanaged):",
                  flush=True)
            emit(elsewhere)

    @staticmethod
    def _is_budget_exhausted(output: str) -> bool:
        """True if claude CLI output indicates a hard spend/usage limit."""
        return bool(re.search(r'(spend|usage)\s+limit', output, re.IGNORECASE))

    @staticmethod
    def _kb_commit_enabled(source_dir: Path) -> bool:
        """Return the nearest-ancestor kb.yml `update_commit` setting (default True)."""
        current = source_dir
        while True:
            kb_yml = current / '.kb' / 'kb.yml'
            if kb_yml.exists():
                try:
                    import yaml as _yaml
                    kb = _yaml.safe_load(kb_yml.read_text(encoding='utf-8')) or {}
                    return bool(kb.get('update_commit', True))
                except Exception:
                    return True
            parent = current.parent
            if parent == current:
                return True
            current = parent

    @staticmethod
    def _extract_decisions(output: str) -> str:
        """Best-effort extraction of the 'Decisions made' report section.

        Returns the section (capped at 40 lines, stopping at the next
        heading) so headless judgment calls land in the auto-commit message
        body — making `git log` a durable decision journal.  Empty string
        when the report has no such section.
        """
        m = re.search(r'^(?:#{1,6}\s*|\*{2})Decisions made.*$', output,
                      re.MULTILINE | re.IGNORECASE)
        if not m:
            return ''
        lines = output[m.start():].splitlines()
        body = [lines[0]]
        for line in lines[1:]:
            if re.match(r'^#{1,6}\s', line) or len(body) >= 40:
                break
            body.append(line)
        return '\n'.join(body).strip()

    @staticmethod
    def _commit_kb_updates(directory: str, body: str = '') -> None:
        """Commit refreshed `.kb/` card state in a git work tree — nothing else.

        Stages and commits only paths under `<directory>/.kb` using an explicit
        pathspec with `git commit --only`, so changes staged elsewhere in the
        repository are neither committed nor disturbed.  `-s` adds the
        Signed-off-by trailer from the repository's git identity.  `body`
        (e.g. the run's 'Decisions made' section) is appended to the commit
        message.  No-op when the directory is outside a work tree,
        `update_commit: false` is set in the nearest kb.yml, or `.kb/` is
        clean.
        """
        def git(*args: str):
            return subprocess.run(['git', '-C', directory, *args],
                                  capture_output=True, text=True)

        r = git('rev-parse', '--is-inside-work-tree')
        if r.returncode != 0 or r.stdout.strip() != 'true':
            return
        if not KnowledgebaseIndexer._kb_commit_enabled(Path(directory)):
            return
        if not git('status', '--porcelain', '--', '.kb').stdout.strip():
            return
        r = git('add', '-A', '--', '.kb')
        if r.returncode != 0:
            print(f"Warning: git add .kb failed in {directory}: {r.stderr.strip()}",
                  file=sys.stderr)
            return
        prefix = git('rev-parse', '--show-prefix').stdout.strip().rstrip('/') or '.'
        msg = f"kb: refresh knowledge cards for {prefix} (kbi --update-cards)"
        if body:
            msg += '\n\n' + body
        r = git('commit', '--only', '-s', '-m', msg, '--', '.kb')
        if r.returncode != 0:
            print(f"Warning: git commit .kb failed in {directory}: "
                  f"{(r.stderr or r.stdout).strip()}", file=sys.stderr)
            return
        sha = git('rev-parse', '--short', 'HEAD').stdout.strip()
        print(f"--update-cards: committed .kb refresh in {directory} ({sha})", flush=True)

    # Diffs above this size are omitted from the delta file — the agent reads
    # the source instead (a huge diff is no cheaper than the file itself).
    _DIFF_MAX_LINES = 200

    # Converter used to diff .mm sources at the markdown level (raw .mm XML
    # diffs are noise).  Same converter /kb-card uses for distillation.
    _MM2MD = Path.home() / 'dev/utility-scripts/freeplane/mm2md.py'

    @staticmethod
    def _mm_pair_to_md(old_bytes: bytes, new_bytes: bytes) -> Optional[tuple]:
        """Convert two .mm revisions to markdown for diffing; None if unavailable."""
        import tempfile
        conv = KnowledgebaseIndexer._MM2MD
        if not conv.is_file():
            return None
        texts = []
        for data in (old_bytes, new_bytes):
            src_path = out_path = None
            try:
                with tempfile.NamedTemporaryFile(suffix='.mm', delete=False) as src:
                    src.write(data)
                    src_path = src.name
                out_path = src_path + '.md'
                r = subprocess.run(['python3', str(conv), src_path, out_path],
                                   capture_output=True, text=True, timeout=60)
                if r.returncode != 0:
                    return None
                texts.append(Path(out_path).read_text(encoding='utf-8'))
            except (OSError, subprocess.TimeoutExpired):
                return None
            finally:
                for p in (src_path, out_path):
                    if p:
                        try:
                            os.unlink(p)
                        except OSError:
                            pass
        return texts[0], texts[1]

    @staticmethod
    def _source_diff(directory: str, rel_path: str, old_hash: str) -> Optional[str]:
        """Best-effort unified diff of a changed source against its carded state.

        The previous content is only recoverable when the directory is in a
        git work tree and the HEAD version of the file matches the recorded
        hash (guaranteed right after a --update-cards auto-commit).  .mm sources
        are diffed via their mm2md conversion when the converter is
        available.  Returns None for binary content, oversized diffs
        (> _DIFF_MAX_LINES lines), or an unrecoverable old version — the
        agent then reads the source itself.
        """
        import difflib
        r = subprocess.run(['git', '-C', directory, 'show', f'HEAD:./{rel_path}'],
                           capture_output=True)
        if r.returncode != 0:
            return None
        old_bytes = r.stdout
        if old_hash and not ('sha256:' + hashlib.sha256(old_bytes).hexdigest()
                             ).startswith(old_hash):
            return None  # HEAD is not the carded version — diff base untrusted
        cur_path = Path(directory) / rel_path
        try:
            new_bytes = cur_path.read_bytes()
        except OSError:
            return None
        label = rel_path
        if cur_path.suffix.lower() == '.mm':
            conv = KnowledgebaseIndexer._mm_pair_to_md(old_bytes, new_bytes)
            if conv is None:
                return None
            old_text, new_text = conv
            label = rel_path + ' (mm2md conversion)'
        else:
            try:
                old_text = old_bytes.decode('utf-8')
                new_text = new_bytes.decode('utf-8')
            except UnicodeDecodeError:
                return None
        lines = list(difflib.unified_diff(
            old_text.splitlines(keepends=True), new_text.splitlines(keepends=True),
            fromfile=f'a/{label}', tofile=f'b/{label}', n=3))
        if not lines or len(lines) > KnowledgebaseIndexer._DIFF_MAX_LINES:
            return None
        return ''.join(lines)

    def _write_delta_file(self, root: Path, directory: str,
                          delta: Dict[str, Any]) -> Optional[str]:
        """Write the per-directory content delta for the /kb-card handoff.

        Adds a best-effort unified diff to each changed entry when the
        previous content is recoverable (see _source_diff).  Returns the
        delta file path, or None when it could not be written (the agent
        then falls back to re-deriving the delta itself).
        """
        try:
            import yaml as _yaml
        except ImportError:
            return None
        from datetime import datetime
        doc = {
            'directory': directory,
            'generated': datetime.now().isoformat(timespec='seconds'),
            'scope': 'non-recursive',
            'note': ('Authoritative content delta from kbi --update-cards. Hashes are '
                     'sha256 of raw file bytes. Do not re-hash, re-read, or touch '
                     'sources counted in `unchanged`.'),
            'bootstrap': delta['bootstrap'],
            'unchanged': delta['unchanged'],
            'changed': [dict(e) for e in delta['changed']],
            'new': list(delta['new']),
            'deleted': [dict(e) for e in delta['deleted']],
            'reopened': [dict(e) for e in delta['reopened']],
            'pending': list(delta['pending']),
        }
        for entry in doc['changed']:
            diff = self._source_diff(directory, entry['path'], entry['old_hash'])
            if diff:
                entry['diff'] = diff
        try:
            root.mkdir(parents=True, exist_ok=True)
            slug = re.sub(r'[^A-Za-z0-9._-]+', '-', directory).strip('-')
            digest = hashlib.sha256(directory.encode()).hexdigest()[:8]
            path = root / f"{slug}-{digest}.delta.yml"
            with open(path, 'w', encoding='utf-8') as fh:
                fh.write('# kbi --update-cards content delta — consumed by /kb-card --delta\n')
                _yaml.safe_dump(doc, fh, sort_keys=False, allow_unicode=True, width=100)
            return str(path)
        except OSError:
            return None

    def run_update(self, config: Dict[str, Any], no_commit: bool = False) -> None:
        """Refresh stale card sets before indexing.

        For every directory under the include paths that has a
        `.kb/segmentation.yml` with a `dir_fingerprint` field, recompute
        the fingerprint and invoke `claude -p /kb-card <dir>` when stale.
        Directories without a `segmentation.yml` are not refreshed; they are
        listed in the unmanaged-directory report instead.

        After each successful refresh the directory's `.kb/` changes are
        committed if it lives in a git work tree (suppressed by `no_commit`
        or `update_commit: false` in kb.yml).  The loop aborts early when
        the Claude CLI reports a spend/usage limit or fails twice in a row —
        the remaining directories stay stale and are picked up next run.
        """
        import tempfile

        print("--update-cards: scanning for managed directories …", flush=True)
        stale, current_count = self._scan_managed_directories(config)

        for d, _delta in stale:
            print(f"  stale: {d}", flush=True)

        total = len(stale) + current_count
        print(f"--update-cards: {total} managed director{'ies' if total != 1 else 'y'} found, "
              f"{len(stale)} stale, {current_count} current", flush=True)

        under, elsewhere = self._scan_unmanaged_directories(config)
        self._print_unmanaged_report(under, elsewhere)

        if not stale:
            return

        delta_root = Path(tempfile.gettempdir()) / 'kbi-update'
        consecutive_failures = 0
        refreshed = 0
        for i, (d, delta) in enumerate(stale, 1):
            print(f"--update-cards: [{i}/{len(stale)}] refreshing {d}", flush=True)
            delta_file = self._write_delta_file(delta_root, d, delta)
            prompt = ('/kb-card' if delta_file is None
                      else f'/kb-card --delta {delta_file}')
            proc = subprocess.run(['claude', '-p', prompt], cwd=d,
                                  capture_output=True, text=True)
            if proc.stdout:
                print(proc.stdout, end='' if proc.stdout.endswith('\n') else '\n',
                      flush=True)
            if proc.stderr:
                print(proc.stderr, file=sys.stderr,
                      end='' if proc.stderr.endswith('\n') else '\n')

            if proc.returncode == 0:
                refreshed += 1
                consecutive_failures = 0
                if not no_commit:
                    self._commit_kb_updates(
                        d, body=self._extract_decisions(proc.stdout or ''))
                continue

            print(f"Warning: /kb-card returned {proc.returncode} for {d}",
                  file=sys.stderr)
            consecutive_failures += 1
            budget = self._is_budget_exhausted((proc.stdout or '') + (proc.stderr or ''))
            if budget or consecutive_failures >= 2:
                reason = ('spend/usage limit reached' if budget
                          else 'two consecutive failures')
                remaining = [t[0] for t in stale[i:]]
                still = len(remaining) + 1
                print(f"--update-cards: aborting ({reason}); "
                      f"{still} director{'ies' if still != 1 else 'y'} "
                      f"still stale (picked up next run):", file=sys.stderr)
                for r in [d] + remaining:
                    print(f"  still stale: {r}", file=sys.stderr)
                return

        print(f"--update-cards: done ({refreshed} of {len(stale)} "
              f"director{'ies' if len(stale) != 1 else 'y'} refreshed)", flush=True)

    def _resolve_keyword_files(self, domain: Optional[str]) -> List[str]:
        """Return the keyword file paths that apply to `domain`.

        Each entry in `keywords.files` is either a plain string (global — applies
        to all domains) or a dict ``{path: ..., domain: ...}`` (domain-scoped).
        The `domain` value may be a single string or a list of strings; the file
        is included when `domain` matches any entry in that list.
        For the unpartitioned case (domain is None) all files are included.
        For a named domain, global files and matching domain-scoped files are included.
        For NONE_DOMAIN (files with no domain in a partitioned index) only
        global files are included.
        """
        from index_model import NONE_DOMAIN
        raw = self.config.get('keywords', {}).get('files', [])
        result = []
        for entry in raw:
            if isinstance(entry, str):
                result.append(entry)          # global
            elif isinstance(entry, dict):
                path = entry.get('path', '')
                file_domain = entry.get('domain')
                if file_domain is None:
                    result.append(path)        # global dict form
                elif domain is None:
                    result.append(path)        # unpartitioned: include all
                elif domain != NONE_DOMAIN:
                    domains = [file_domain] if isinstance(file_domain, str) else list(file_domain)
                    if domain in domains:
                        result.append(path)    # domain-scoped match
        return result

    def process_keyword_searches(self, files: List[str], handlers: Dict[str, Any],
                                 domain: Optional[str] = None) -> List[Any]:
        """Process keyword-based searches and return hierarchical keyword entries with results.

        `domain` is the current partition's domain name (None = unpartitioned,
        NONE_DOMAIN = files with no domain). Only keyword files that apply to
        this domain are loaded (see `_resolve_keyword_files`).
        """
        keyword_files = self._resolve_keyword_files(domain)

        if not keyword_files:
            if self.debug:
                print("No keyword files configured")
            return []

        # Load keyword entries
        try:
            keyword_entries, warnings = load_keyword_files(keyword_files, debug=self.debug)
            
            if warnings and self.debug:
                print("Keyword file warnings:")
                for warning in warnings:
                    print(f"  {warning}")
            
            if not keyword_entries:
                if self.debug:
                    print("No keyword entries found")
                return []
            
            # Execute searches for each keyword entry (recursively for the tree)
            self._execute_keyword_searches(keyword_entries, files, handlers)
            
            return keyword_entries
        
        except Exception as e:
            if self.debug:
                print(f"Error processing keywords: {e}")
                traceback.print_exc()
            return []
    
    @staticmethod
    def _split_keyword_sequence(text: str) -> List[str]:
        """Split on ':' that are outside character classes [...].

        A bare ':' is the sequence separator; ':' inside [...] is part of the
        regex pattern and must not be split on.
        """
        parts = []
        current: List[str] = []
        depth = 0
        for ch in text:
            if ch == '[':
                depth += 1
                current.append(ch)
            elif ch == ']' and depth:
                depth -= 1
                current.append(ch)
            elif ch == ':' and not depth:
                parts.append(''.join(current).strip())
                current = []
            else:
                current.append(ch)
        parts.append(''.join(current).strip())
        return parts

    def _execute_keyword_searches(self, entries: List, files: List[str], handlers: Dict[str, Any]):
        """Recursively execute searches for keyword entries and store results."""
        for entry in entries:
            if entry.is_leaf:
                # This is a search pattern - execute the search
                sequence = self._split_keyword_sequence(entry.text)

                if self.debug:
                    print(f"Searching sequence: {' → '.join(sequence)}")

                try:
                    search_results = self.search_engine.search_sequence(files, sequence, handlers)
                except Exception as e:
                    if self.debug:
                        print(f"  Skipping entry {entry.text!r}: {e}")
                    search_results = {}
                # Store results directly on the entry object
                entry.search_results = search_results
            else:
                # This is an interior node - no search, but process children
                entry.search_results = {}
                self._execute_keyword_searches(entry.children, files, handlers)
    
    def extract_tags(self, files: List[str], handlers: Dict[str, Any]) -> Dict[str, List[tuple]]:
        """Extract tags from all files and aggregate by tag (R-TAG-001 to R-TAG-004)."""
        all_tag_results = {}
        
        for file_path in files:
            handler = handlers.get(file_path)
            if not handler:
                continue
            
            try:
                file_tag_map = handler.extract_tags(file_path)
                
                # Merge this file's tag map into the global tag map
                for tag, node_matches in file_tag_map.items():
                    if tag not in all_tag_results:
                        all_tag_results[tag] = []
                    all_tag_results[tag].extend(node_matches)
                    
                if file_tag_map and self.debug:
                    print(f"Extracted tags from {file_path}: {list(file_tag_map.keys())}")
            
            except Exception as e:
                if self.debug:
                    print(f"Error extracting tags from {file_path}: {e}")
                continue
        
        return all_tag_results
    
    def extract_significant_words(self, files: List[str], handlers: Dict[str, Any]) -> Dict[str, Dict]:
        """Extract significant words with match instances (R-WORD-012, R-WORD-013, R-WORD-014, R-WORD-015)."""
        word_filter = SignificantWordFilter()
        word_to_matches = {}
        
        # Get minimum frequency from config, default to 2
        min_frequency = self.config.get('word_index', {}).get('min_frequency', 2)
        
        for file_path in files:
            handler = handlers.get(file_path)
            if not handler:
                continue
            
            try:
                # Get root nodes from handler
                root_nodes = handler.get_root_nodes(file_path)
                
                # Collect word matches from each node
                def collect_word_matches_recursive(node):
                    node_content = handler.get_node_content(node)
                    if node_content:
                        # Extract significant words from this node
                        significant_words = word_filter.extract_significant_words(node_content)
                        
                        # Record matches for each word
                        for word in significant_words:
                            if word not in word_to_matches:
                                word_to_matches[word] = {}
                            if file_path not in word_to_matches[word]:
                                word_to_matches[word][file_path] = []
                            
                            # Create match instance
                            match_instance = {
                                'node_id': getattr(node, 'id', ''),
                                'node_text': getattr(node, 'text', ''),
                                'node_type': getattr(node, 'node_type', 'content'),
                                'file_path': file_path
                            }
                            
                            # Avoid duplicates
                            if match_instance not in word_to_matches[word][file_path]:
                                word_to_matches[word][file_path].append(match_instance)
                    
                    # Recurse through children
                    for child in handler.get_child_nodes(node):
                        collect_word_matches_recursive(child)
                
                for root_node in root_nodes:
                    collect_word_matches_recursive(root_node)
                
                if self.debug:
                    word_count = sum(len(matches) for matches in word_to_matches.values() 
                                   if file_path in matches)
                    if word_count > 0:
                        print(f"Extracted word matches from {file_path}: {word_count} match instances")
                
            except Exception as e:
                if self.debug:
                    print(f"Error extracting words from {file_path}: {e}")
                continue
        
        # Filter by minimum frequency (R-WORD-005)
        filtered_words = {}
        for word, file_matches in word_to_matches.items():
            total_files = len(file_matches)
            if total_files >= min_frequency:
                filtered_words[word] = file_matches
        
        # Apply word consolidation (R-WORD-014, R-WORD-015)
        word_to_files_simple = {word: list(matches.keys()) for word, matches in filtered_words.items()}
        consolidated = word_filter.consolidate_word_variations(word_to_files_simple, max_combined=24)
        
        # Convert back to match-instance format
        consolidated_matches = {}
        for pattern, consolidation_info in consolidated.items():
            if consolidation_info['is_consolidated']:
                # Merge matches from all consolidated words
                merged_matches = {}
                for original_word in consolidation_info['words']:
                    if original_word in filtered_words:
                        for file_path, match_instances in filtered_words[original_word].items():
                            if file_path not in merged_matches:
                                merged_matches[file_path] = []
                            merged_matches[file_path].extend(match_instances)
                consolidated_matches[pattern] = merged_matches
            else:
                # Use original word if available in filtered_words
                original_word = consolidation_info['words'][0]
                if original_word in filtered_words:
                    consolidated_matches[pattern] = filtered_words[original_word]
        
        if self.debug:
            print(f"Consolidated {len(word_to_matches)} words into {len(consolidated_matches)} patterns with frequency >= {min_frequency}")
        
        return consolidated_matches

    def build_index_model(self, files: List[str], handlers: Dict[str, Any]):
        """Build the unified, domain-partitioned index model (D16).

        Resolves each file's domain (card frontmatter → nearest kb.yml → none),
        partitions files by domain (a single unpartitioned bucket when no file has
        a domain), and computes every view per partition. Card-only views
        (dependencies, glossary) are populated from card records.
        """
        from index_model import (IndexModel, DomainIndex, resolve_domain,
                                  NONE_DOMAIN, view_enabled, VIEW_WORD)

        # The word index is opt-in and expensive (tokenises every node of every
        # file). Skip computing it entirely unless it will be emitted, so disabling
        # it saves the build time, not just the output size.
        renderer = (self.config.get('output', {}) or {}).get('format', 'freeplane')
        word_on = view_enabled(self.config, VIEW_WORD, renderer)

        card_records: Dict[str, Dict[str, Any]] = {}
        file_domain: Dict[str, Any] = {}
        any_domain = False
        for fp in files:
            handler = handlers.get(fp)
            rec = None
            if isinstance(handler, CardHandler):
                try:
                    rec = handler.get_card_record(fp)
                    card_records[fp] = rec
                except Exception as e:
                    if self.debug:
                        print(f"Error reading card {fp}: {e}")
            dom = resolve_domain(fp, rec)
            if dom:
                any_domain = True
            file_domain[fp] = dom

        # Whether to partition by domain: auto (partition iff any file has a
        # domain) | on (always) | off (never — a single flat index).
        setting = (self.config.get('output', {}) or {}).get('partition_by_domain', 'auto')
        partitioned = True if setting == 'on' else False if setting == 'off' else any_domain

        def bucket(dom):
            if not partitioned:
                return None
            return dom if dom else NONE_DOMAIN

        buckets: Dict[Any, List[str]] = {}
        for fp in files:
            buckets.setdefault(bucket(file_domain[fp]), []).append(fp)

        # slug/id → record, for cross-domain dependency resolution
        card_by_key: Dict[str, Dict[str, Any]] = {}
        for rec in card_records.values():
            if rec.get('slug'):
                card_by_key[str(rec['slug'])] = rec
            if rec.get('id'):
                card_by_key[str(rec['id'])] = rec

        # Pre-compute the set of all absorbed paths (format-export derivatives and
        # superseded/refined sources) so they can be suppressed from the FS view.
        all_exported: set = set()
        for rec in card_records.values():
            all_exported.update(self._resolve_exported_as(rec))
            all_exported.update(self._resolve_refines(rec))

        model = IndexModel(partitioned=partitioned)
        for name, bfiles in buckets.items():
            di = DomainIndex(name=name, files=bfiles)
            di.file_system = self.build_file_system_index(bfiles, handlers, all_exported)
            di.card_groups = self.build_card_groups(bfiles, card_records)
            di.dir_annotations = self.build_dir_annotations(bfiles, card_records)
            di.keyword_entries = self.process_keyword_searches(bfiles, handlers, domain=name)
            di.tags = self.extract_tags(bfiles, handlers)
            di.words = self.extract_significant_words(bfiles, handlers) if word_on else {}
            for fp in bfiles:
                rec = card_records.get(fp)
                if not rec:
                    continue
                for term in (rec.get('defines') or []):
                    di.glossary[str(term)] = rec
                deps = rec.get('builds_on') or []
                if deps:
                    targets = [(card_by_key[str(r)]['title'] if str(r) in card_by_key else str(r),
                                card_by_key.get(str(r), {}).get('file_path'))
                               for r in deps]
                    di.dependencies.append((rec, targets))
            model.domains[name] = di
        return model

    def run(self) -> str:
        """Discover files, build the unified model, and render it.

        `output.format` selects only the renderer; the model is always the full
        superset (D16).
        """
        try:
            if self.debug:
                print("=== Index Generation Process ===")
            files = self.discover_files()
            if not files:
                raise ValueError("No files found matching the configured patterns")
            handlers = self.create_file_handlers(files)
            if not handlers:
                raise ValueError("No valid handlers found for discovered files")
            valid_files = list(handlers.keys())

            if self.debug:
                print("\n=== Building Index Model ===")
            model = self.build_index_model(valid_files, handlers)

            output_format = self.config['output'].get('format', 'freeplane')
            if self.debug:
                print(f"\n=== Rendering ({output_format}) ===")
            if output_format == 'markdown':
                return MarkdownIndexRenderer(self.config).render_model(model)
            generator = FreeplaneMapGenerator(self.config['output']['file'])
            return generator.render_model(model, self.config)

        except Exception as e:
            if self.debug:
                print(f"Error during index generation: {e}")
                traceback.print_exc()
            raise


def _apply_output_default(config: dict, config_path: str) -> None:
    """Set output.file from the config stem when not explicitly configured."""
    if config['output'].get('file'):
        return
    stem = Path(config_path).stem
    fmt = config['output'].get('format', 'freeplane')
    config['output']['file'] = f"{stem}.mm" if fmt == 'freeplane' else stem


def run_search(argv: List[str]) -> int:
    """`kbi search <config> PATTERN [backend args]` — search the indexed files.

    Discovers exactly the files the index would cover (same `types`, directory
    excludes, and generated-file skip), then runs ripgrep (preferred) or grep over
    that file set. Arguments after PATTERN are passed through to the backend.
    """
    import shutil
    import subprocess

    parser = argparse.ArgumentParser(
        prog='kbi search',
        description="Search the files an index config covers, using ripgrep (or grep).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Extra arguments after PATTERN are passed through to the backend (rg, else grep):
  kbi search configs/Study25.yml "a-core" -i -C2
  kbi search configs/Study25.yml "TODO" -l        # list matching files only
        """
    )
    parser.add_argument('config', help='Path to the index configuration file')
    parser.add_argument('pattern', help='Search pattern (regex)')
    args, passthrough = parser.parse_known_args(argv)

    try:
        config = ConfigLoader().load_config(args.config)
        _apply_output_default(config, args.config)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2

    files = KnowledgebaseIndexer(config).discover_files()
    if not files:
        print("No indexed files to search (check the config's directories/types).",
              file=sys.stderr)
        return 1

    backend = shutil.which('rg') or shutil.which('grep')
    if not backend:
        print("Error: neither `rg` nor `grep` is on PATH.", file=sys.stderr)
        return 2
    is_rg = os.path.basename(backend) == 'rg'

    # grep needs filename+line-number forced on; rg shows both by default.
    base = [backend] if is_rg else [backend, '-n', '-H']
    base += [*passthrough, '-e', args.pattern, '--']

    # Search in chunks to stay under ARG_MAX; aggregate the exit status the way
    # rg/grep do: 0 = match found, 1 = no match, >1 = error.
    CHUNK = 2000
    found = error = False
    for i in range(0, len(files), CHUNK):
        rc = subprocess.run(base + files[i:i + CHUNK]).returncode
        if rc == 0:
            found = True
        elif rc > 1:
            error = True
    return 2 if error else (0 if found else 1)


def run_list_unmanaged(argv: List[str]) -> int:
    """`kbi list-unmanaged <config>` — report directories that have no cards yet.

    Prints the same unmanaged-directory report as `--update-cards`
    (R-UPD-UNMG-006) without checking staleness, refreshing cards,
    committing, or building an index.
    """
    parser = argparse.ArgumentParser(
        prog='kbi list-unmanaged',
        description="List directories with card sources but no .kb/segmentation.yml "
                    "(the --update-cards report, without refreshing anything).")
    parser.add_argument('config', help='Path to the index configuration file')
    args = parser.parse_args(argv)

    try:
        config = ConfigLoader().load_config(args.config)
        _apply_output_default(config, args.config)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2

    ix = KnowledgebaseIndexer(config)
    under, elsewhere = ix._scan_unmanaged_directories(config)
    if not under and not elsewhere:
        print("list-unmanaged: no unmanaged directories found.")
        return 0
    try:
        ix._print_unmanaged_report(under, elsewhere, prefix='list-unmanaged')
    except BrokenPipeError:
        # Output piped to a reader that closed early (e.g. `| head`).
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    return 0


def run_hash(argv: List[str]) -> int:
    """`kbi hash <file>...` — print the canonical KB content hash per file.

    One line per file: `sha256:<hex>  <path>` (sha256 of raw bytes — the
    exact value recorded as `source_hash` in segmentation.yml).  /kb-card
    shells out to this instead of hand-computing hashes, so there is a
    single authority for which bytes get hashed (always the raw file, never
    a converted form).
    """
    parser = argparse.ArgumentParser(
        prog='kbi hash',
        description='Print the canonical KB source hash (sha256 of raw bytes) per file.')
    parser.add_argument('files', nargs='+', help='Files to hash')
    args = parser.parse_args(argv)

    rc = 0
    for f in args.files:
        digest = KnowledgebaseIndexer._file_hash(Path(f))
        if not digest:
            print(f"Error: cannot read {f}", file=sys.stderr)
            rc = 2
            continue
        print(f"{digest}  {f}")
    return rc


def _compute_dir_hash(source_hashes: List[str]) -> str:
    """Canonical dir_hash: sha256 of the sorted unique source_hash strings, newline-joined."""
    blob = '\n'.join(sorted(set(h for h in source_hashes if h)))
    return 'sha256:' + hashlib.sha256(blob.encode()).hexdigest()


def _focus_detail(entry: Dict[str, Any], width: int = 60) -> str:
    """One-line summary of a `focus` directive for the `kbi decisions` audit.

    A focus directive is depth made non-uniform by semantic topic match rather
    than by section name (R-FOCUS-MODEL-001).  Its `interest` prose is the
    decision; `floor` says what the off-focus topics get (`none` = carried by
    the file_summary card alone).
    """
    interest = ' '.join(str(entry.get('interest', '') or '').split())
    if len(interest) > width:
        interest = interest[:width - 1].rstrip() + '…'
    floor = str(entry.get('floor', '') or 'none')
    out = entry.get('resolved') or {}
    n_in = len(out.get('in') or []) if isinstance(out, dict) else 0
    n_out = len(out.get('out') or []) if isinstance(out, dict) else 0
    bits = [f'focus "{interest}"' if interest else 'focus (no interest recorded)',
            f'floor: {floor}']
    if n_in or n_out:
        bits.append(f'{n_in} in / {n_out} off-focus')
    return '; '.join(bits)


def run_manifest_sync(argv: List[str]) -> int:
    """`kbi manifest-sync [<dir>]` — mechanically refresh segmentation.yml hashes.

    Recomputes, from current on-disk bytes, everything in the manifest that
    is derivable: every card's `source_hash` (local file sources), hashed
    `supersedes`/`exported_as`/`refines` and `excluded` entries (dict form
    only — bare strings stay untracked), `dir_hash` on dir_summary entries
    (canonical formula: sha256 of the sorted unique source_hash values,
    newline-joined), `dir_fingerprint`, and the top-level `updated` date.

    A `focus` directive holds no derivable field, so it is preserved verbatim
    and only reported (R-FOCUS-TOOL-001).

    This RATIFIES current content as the decided state — /kb-card runs it as
    the last step of a successful pass, never to silence unreviewed drift.
    YAML comments and formatting are normalized on rewrite.  The report on
    stdout says what changed; `dir_hash: changed` means the directory's
    collective content moved and the dir_summary card body should have been
    refreshed in the same pass.
    """
    try:
        import yaml as _yaml
    except ImportError:
        print('Error: PyYAML not available', file=sys.stderr)
        return 2
    from datetime import date

    parser = argparse.ArgumentParser(
        prog='kbi manifest-sync',
        description='Recompute segmentation.yml hashes/fingerprint from current file bytes.')
    parser.add_argument('directory', nargs='?', default='.',
                        help='Managed directory (default: current directory)')
    args = parser.parse_args(argv)

    source_dir = Path(args.directory).resolve()
    seg_path = source_dir / '.kb' / 'segmentation.yml'
    if not seg_path.is_file():
        print(f"Error: no manifest at {seg_path}", file=sys.stderr)
        return 2
    try:
        seg = _yaml.safe_load(seg_path.read_text(encoding='utf-8')) or {}
    except Exception as e:
        print(f"Error: cannot parse {seg_path}: {e}", file=sys.stderr)
        return 2
    kb_dir = seg_path.parent

    K = KnowledgebaseIndexer
    stats = {'source_hash': 0, 'absorbed': 0, 'excluded': 0}
    warnings: List[str] = []

    def refresh_entry_hash(entry: Any, counter: str) -> None:
        """Refresh the hash of a dict-form path entry in place (if its file exists)."""
        if not isinstance(entry, dict):
            return  # bare string — no hash tracked, never upgraded silently
        p, stored = K._split_manifest_path_entry(entry)
        if not p or not stored:
            return
        abs_p = (kb_dir / p).resolve()
        if not abs_p.is_file():
            warnings.append(f"missing file (entry kept): {p}")
            return
        full = K._file_hash(abs_p)
        if full and full != entry.get('source_hash'):
            entry['source_hash'] = full
            stats[counter] += 1

    source_hashes: List[str] = []
    dir_summaries: List[Dict[str, Any]] = []
    for card in (seg.get('cards') or []):
        for field in ('supersedes', 'exported_as', 'refines'):
            raw_list = card.get(field)
            if isinstance(raw_list, list):
                for entry in raw_list:
                    refresh_entry_hash(entry, 'absorbed')
        if card.get('kind') == 'dir_summary':
            dir_summaries.append(card)
            continue
        source_path = K._manifest_card_source_path(card, kb_dir)
        if source_path is None:
            continue
        if not source_path.is_file():
            warnings.append(f"missing source (card kept): {card.get('slug', '?')}")
            continue
        full = K._file_hash(source_path)
        if not full:
            warnings.append(f"unreadable source: {card.get('slug', '?')}")
            continue
        source_hashes.append(full)
        if full != card.get('source_hash'):
            card['source_hash'] = full
            stats['source_hash'] += 1

    for entry in (seg.get('excluded') or []):
        refresh_entry_hash(entry, 'excluded')

    dir_hash_changed = False
    if dir_summaries and source_hashes:
        new_dir_hash = _compute_dir_hash(source_hashes)
        for card in dir_summaries:
            if card.get('dir_hash') != new_dir_hash:
                card['dir_hash'] = new_dir_hash
                dir_hash_changed = True

    old_fp = seg.get('dir_fingerprint', '')
    new_fp = K._compute_dir_fingerprint(str(source_dir))
    seg['dir_fingerprint'] = new_fp
    seg['updated'] = date.today()

    try:
        with open(seg_path, 'w', encoding='utf-8') as fh:
            fh.write('# .kb/segmentation.yml — reviewed segmentation manifest '
                     'for this directory.\n')
            _yaml.safe_dump(seg, fh, sort_keys=False, allow_unicode=True, width=100)
    except OSError as e:
        print(f"Error: cannot write {seg_path}: {e}", file=sys.stderr)
        return 2

    print(f"manifest-sync: {seg_path}")
    print(f"  source_hash updated: {stats['source_hash']}")
    print(f"  absorbed entries updated: {stats['absorbed']}")
    print(f"  excluded entries updated: {stats['excluded']}")
    print(f"  dir_hash: {'changed' if dir_hash_changed else 'unchanged'}")
    print(f"  dir_fingerprint: {'refreshed' if new_fp != old_fp else 'unchanged'}")
    # A focus directive holds no derivable field, so it is round-tripped
    # verbatim by the load/dump above (R-FOCUS-TOOL-001); just report it, since
    # it silently narrows card depth on every pass.
    focus_entries = [e for e in (seg.get('focus') or []) if isinstance(e, dict)]
    if focus_entries:
        print(f"  focus directives in effect: {len(focus_entries)}")
        for e in focus_entries:
            print(f"    {e.get('source', '?')} — {_focus_detail(e)}")
    pending = [str(c.get('slug', '?')) for c in (seg.get('cards') or [])
               if str(c.get('status', '') or '') == 'pending']
    if pending:
        print(f"  warning: {len(pending)} entr{'ies' if len(pending) != 1 else 'y'} "
              f"still pending (unauthored bodies): {', '.join(pending)}")
    for w in warnings:
        print(f"  warning: {w}")
    return 0


def run_decisions(argv: List[str]) -> int:
    """`kbi decisions [<root-dir>]` — list auto-made segmentation decisions.

    Walks the tree under root-dir (default: current directory) for managed
    directories (`.kb/segmentation.yml`) and prints every entry marked
    `decided: auto` — exclusions and hashed supersedes/exported_as records
    written headlessly by /kb-card delta mode — newest first, so decisions
    made by unattended --update-cards runs can be audited without terminal
    scrollback.  Accepting a decision is free (do nothing); to override,
    edit the manifest (or re-run /kb-card interactively), which flips the
    entry to `decided: user`.

    `focus` directives (R-FOCUS-TOOL-002) are listed regardless of `decided:`.
    A focus does not settle the way an exclusion does: it keeps narrowing card
    depth on every subsequent pass until it is replaced or cleared, so it is
    always relevant to an audit.
    """
    try:
        import yaml as _yaml
    except ImportError:
        print('Error: PyYAML not available', file=sys.stderr)
        return 2

    parser = argparse.ArgumentParser(
        prog='kbi decisions',
        description='List auto-made segmentation decisions (decided: auto), newest first.')
    parser.add_argument('root', nargs='?', default='.',
                        help='Tree to scan for managed directories (default: .)')
    parser.add_argument('--all', action='store_true',
                        help='Include user-ratified decisions (decided: user) too '
                             '(focus directives are always listed)')
    args = parser.parse_args(argv)

    rows: List[tuple] = []  # (decided_on, directory, kind, path, detail)

    def note(directory: str, kind: str, entry: Dict[str, Any], detail: str,
             path_key: str = 'path', always: bool = False) -> None:
        decided = str(entry.get('decided', '') or '')
        if not always and decided != 'auto' and not (args.all and decided == 'user'):
            return
        rows.append((str(entry.get('decided_on', '') or ''), directory,
                     f"{kind}{'' if decided == 'auto' else ' (user)'}",
                     str(entry.get(path_key, '') or ''), detail))

    root = Path(args.root).resolve()
    for dirpath, dirs, _files in os.walk(str(root)):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.'))
        seg_path = Path(dirpath) / '.kb' / 'segmentation.yml'
        if not seg_path.is_file():
            continue
        try:
            seg = _yaml.safe_load(seg_path.read_text(encoding='utf-8')) or {}
        except Exception:
            continue
        for entry in (seg.get('excluded') or []):
            if isinstance(entry, dict):
                note(dirpath, 'excluded', entry,
                     str(entry.get('reason', '') or ''))
        # Focus directives are ALWAYS listed, whatever their `decided:` value
        # (R-FOCUS-TOOL-002): unlike an exclusion a focus never settles — it
        # re-shapes depth on every subsequent pass, so it belongs in every audit.
        for entry in (seg.get('focus') or []):
            if isinstance(entry, dict):
                note(dirpath, 'focus', entry, _focus_detail(entry),
                     path_key='source', always=True)
        for card in (seg.get('cards') or []):
            for field in ('supersedes', 'exported_as'):
                raw_list = card.get(field)
                if not isinstance(raw_list, list):
                    continue
                for entry in raw_list:
                    if isinstance(entry, dict):
                        note(dirpath, field, entry,
                             f"absorbed into card '{card.get('slug', '?')}'")

    if not rows:
        print('No auto-made decisions recorded.')
        return 0
    rows.sort(key=lambda r: r[0], reverse=True)
    for decided_on, directory, kind, path, detail in rows:
        date_s = decided_on or '(no date)'
        detail_s = f" — {detail}" if detail else ''
        print(f"{date_s}  {kind:<12} {path}{detail_s}")
        print(f"{'':<12}in {directory}")
    n_focus = sum(1 for r in rows if r[2].startswith('focus'))
    print(f"\n{len(rows)} decision{'s' if len(rows) != 1 else ''}. "
          "Accepting is free; to override, edit the manifest entry "
          "(set decided: user) or re-run /kb-card interactively.")
    if n_focus:
        noun = ('is a standing focus directive' if n_focus == 1
                else 'are standing focus directives')
        print(f"{n_focus} of these {noun} (listed on every audit — a focus keeps "
              "narrowing card depth until /kb-card -no-focus or a replacing -focus).")
    return 0


def main():
    """Main entry point."""
    argv = sys.argv[1:]
    if argv and argv[0] == 'search':
        return run_search(argv[1:])
    if argv and argv[0] == 'list-unmanaged':
        return run_list_unmanaged(argv[1:])
    if argv and argv[0] == 'hash':
        return run_hash(argv[1:])
    if argv and argv[0] == 'manifest-sync':
        return run_manifest_sync(argv[1:])
    if argv and argv[0] == 'decisions':
        return run_decisions(argv[1:])

    parser = argparse.ArgumentParser(
        usage='%(prog)s [options] [config]\n'
              '       %(prog)s <command> [args]',
        description="""\
Generate navigational knowledge indexes for structured file collections (Freeplane .mm by default)

commands:
  search <config> PATTERN [args]   Grep just the files this config indexes
                                   (ripgrep if available, else grep)
  list-unmanaged <config>          List directories with sources but no cards
  hash <file>...                   Print the canonical source_hash per file
  manifest-sync [<dir>]            Refresh a .kb manifest's derivable fields
  decisions [<root>]               Audit auto-made segmentation decisions

  Each command takes its own --help (e.g. `kbi.py search --help`); with no
  command, the arguments below generate an index. See docs/REFERENCE.md
  §5.6–5.8.""",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Generate an index from a config file (required)
  python kbi.py configs/Study25.yml

  # Override the output path
  python kbi.py configs/Study25.yml --output my_index.mm

  # Refresh stale card sets first (delta handoff to /kb-card), then index
  python kbi.py configs/Study25.yml --update-cards      # add --no-commit to
                                                        # skip .kb auto-commits

  # Search just the indexed files (ripgrep, else grep)
  python kbi.py search configs/Study25.yml "a-core" -i

  # List directories that have card sources but no cards yet (report only)
  python kbi.py list-unmanaged configs/Study25.yml

  # Manifest helper verbs (used by /kb-card; see docs/REFERENCE.md §5.8)
  python kbi.py hash <file>...          # canonical source_hash per file
  python kbi.py manifest-sync [<dir>]   # refresh a manifest's derivable fields
  python kbi.py decisions [<root>]      # audit auto-made segmentation decisions

  # Scaffold a starter config (writes kbi.yml and exits; no config needed)
  python kbi.py --sample-config
        """
    )

    parser.add_argument(
        'config',
        nargs='?',
        help='Path to configuration file (required, except with --sample-config/--sample-keywords)'
    )

    parser.add_argument(
        '--output', '-o',
        help='Output file path (overrides config)'
    )
    
    parser.add_argument(
        '--debug', '-d',
        action='store_true',
        help='Enable debug output'
    )
    
    parser.add_argument(
        '--log-file',
        help='Path to debug log file (default: auto-generated in /tmp)'
    )
    
    parser.add_argument(
        '--console-level',
        choices=['DEBUG', 'INFO', 'WARNING', 'ERROR'],
        default='WARNING',
        help='Console logging level (default: WARNING)'
    )
    
    parser.add_argument(
        '--update-cards',
        action='store_true',
        help='Refresh stale card sets (via claude -p /kb-card) before indexing'
    )

    parser.add_argument(
        '--no-commit',
        action='store_true',
        help='With --update-cards: do not auto-commit refreshed .kb/ changes in git repositories'
    )

    parser.add_argument(
        '--sample-config',
        nargs='?', const='kbi.yml', default=None, metavar='PATH',
        help='Write a sample configuration file (default: kbi.yml) and exit'
    )

    parser.add_argument(
        '--sample-keywords',
        nargs='?', const='keywords.txt', default=None, metavar='PATH',
        help='Write a sample keyword file (default: keywords.txt) and exit'
    )
    
    args = parser.parse_args()
    
    # Handle sample file generation
    if args.sample_config is not None:
        sample_config = """# Sample kbi configuration file
directories:
  include:
    - "src/"
    - "docs/"
    - "."
  exclude:
    - "**/node_modules/**"
    - "**/.git/**"
    - "**/build/**"
    - "**/__pycache__/**"
    - "**/.venv/**"

keywords:
  files:
    - "keywords.txt"

output:
  file: "index.mm"
  format: "freeplane"
  partition_by_domain: "auto"   # auto | on | off
  # views:                      # per-view emission override (auto|on|off)
  #   word: "on"                # the word index is opt-in (off by default); use
  #                             # `kbi search <config> PATTERN` for ad-hoc lookups

# Select which built-in types to index (handlers are built in). Omit `types` to
# index all. A file is classified by its most-specific type (.kb.md = card).
# types:
#   exclude: [card]             # e.g. a deep content index without card summaries
#   include: [card]             # or a card-only catalog

# --update-cards also reports unmanaged directories (card sources but no
# .kb/segmentation.yml). Paths or globs listed here are left out of that report
# only; they are still indexed.
# update_cards:
#   ignore_unmanaged:
#     - "~/dev/yocto"
#     - "~/dev/aosp"
"""
        
        dest = Path(args.sample_config)
        if dest.parent != Path('.'):
            dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(sample_config)
        print(f"Sample configuration file created: {dest}")
        return 0

    if args.sample_keywords is not None:
        from keywords import create_sample_keyword_file
        dest = Path(args.sample_keywords)
        if dest.parent != Path('.'):
            dest.parent.mkdir(parents=True, exist_ok=True)
        create_sample_keyword_file(str(dest))
        return 0

    # A config is required for any actual indexing run (the utility modes above
    # exit before reaching here).
    if not args.config:
        parser.error("a config file is required (e.g. `kbi.py configs/Study25.yml`); "
                     "use --sample-config to scaffold one")

    try:
        # Set up logging first
        console_level = 'DEBUG' if args.debug else args.console_level
        log_file_path = AppLogger.setup_logging(
            console_level=console_level,
            enable_file_logging=True,
            log_file=args.log_file
        )
        
        main_logger = create_component_logger('startup')
        main_logger.info("Starting Knowledgebase Indexer")
        
        if log_file_path:
            main_logger.info(f"Debug logging enabled - Log file: {log_file_path}")
        
        # Load configuration
        config_loader = ConfigLoader()
        config = config_loader.load_config(args.config)
        _apply_output_default(config, args.config)

        main_logger.info(f"Configuration loaded from: {args.config}")

        # Override output if specified
        if args.output:
            config['output']['file'] = args.output
            main_logger.info(f"Output file overridden: {args.output}")
        
        # Create and run generator
        with LoggedOperation('startup', 'full_index_generation',
                           {'output_file': config['output']['file']}) as op:
            generator = KnowledgebaseIndexer(config)
            generator.set_debug(args.debug)

            if args.update_cards:
                generator.run_update(config, no_commit=args.no_commit)

            output_path = generator.run()
        
        main_logger.info(f"Index generation completed successfully: {output_path}")
        print(f"Index generated: {output_path}")
        
        if args.debug and log_file_path:
            print(f"Debug log available at: {log_file_path}")
        
        return 0
    
    except Exception as e:
        # Log error with context
        error_logger = create_component_logger('error')
        AppLogger.log_error_context('error', e, {
            'config_file': args.config,
            'output_file': args.output,
            'debug_mode': args.debug
        }, 'main_execution')
        
        print(f"Error: {e}", file=sys.stderr)
        
        if args.debug:
            traceback.print_exc()
        
        if args.debug:
            log_file = AppLogger.get_log_file_path()
            if log_file:
                print(f"Full debug information available in: {log_file}", file=sys.stderr)
        
        return 1


if __name__ == '__main__':
    sys.exit(main())