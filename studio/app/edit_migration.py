"""1.1 migration: one saved character edit per character outfit.

Earlier versions created a new edit (minamoto_chiyo_012, minamoto_chiyo_012_2, ...) every
time an outfit was edited, and Remove kept Blender projects whose library entry was gone.
This migration keeps exactly one library edit per character outfit and moves everything
else into Studio's internal archive (data/removed, the 1.0 record layout):

* the edit to keep must be unambiguous: the only one selected in the current selection and
  every saved profile (an unreadable selection file makes every duplicate ambiguous).
  Otherwise the user chooses; nothing is chosen by name, suffix, timestamp or order, and
  differing edits are never merged;
* superseded edits keep their files byte-for-byte, including their Blender projects;
* Blender projects that no library edit uses (and no open editor holds) are archived too;
* selection and profiles change only where the user chose a different duplicate;
* every run is journaled with copies of the selection files and the intended result per
  file, so an interrupted run resumes and `revert` restores the pre-migration layout.
  Studio 1.0 can read both the migrated and the reverted data.
"""
import datetime
import hashlib
import json
import os
import uuid
from pathlib import Path

from library_items import Library, read, write

VERSION = 1


def _archive_key():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:10]


def _sha(path):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def _json_bytes(value):
    return json.dumps(value, indent=2, ensure_ascii=False).encode('utf-8')


class Migration:
    def __init__(self, root, editor):
        self.root, self.editor = Path(root), Path(editor)
        self.edits = self.editor / 'workspace/edits'
        self.mods = self.editor / 'workspace/mods'
        self.data = self.root / 'data'
        self.runs = self.data / 'edit-migration'
        self.state_file = self.data / 'edit-migration.json'
        self.library = Library(self.root, self.editor)

    # ------------------------------------------------------------------ inventory
    def selections(self):
        """Every saved selection: relative path -> parsed JSON, or None if unreadable."""
        out = {}
        for relative in ['settings.json'] + ['profiles/' + p.name for p in sorted((self.data / 'profiles').glob('*.json'))]:
            path = self.data / relative
            if path.exists():
                value = read(path, None)
                out[relative] = value if isinstance(value, dict) and isinstance(value.get('asset', []), list) else None
        return out

    def inventory(self, skins):
        """(identity -> names, unused projects, unused working copies), skipping reserved edits."""
        from ap_modding import studio_edits
        groups = studio_edits.inventory(self.edits, self.mods, skins)
        used = set()
        for folder in studio_edits.list_mod_dirs(self.mods):
            used.add(folder.name.casefold())
            blend = studio_edits.blend_for(self.edits, folder.name, read(folder / 'mod.json', {}))
            if blend is not None:
                used.add(blend.stem.casefold())
        free = lambda stem: stem.casefold() not in used and studio_edits.lock_holder(self.edits, stem) is None
        orphans = sorted(p.name for p in self.edits.glob('*.blend') if free(p.stem))
        stale = sorted(p.name for p in (self.edits / '.unsaved').glob('*.blend') if free(p.stem) and not p.stem.endswith('_preview'))
        return groups, orphans, stale

    def decide(self, groups, choices):
        """identity -> name to keep, plus the identities that need the user's choice."""
        from ap_modding import studio_edits
        selections = self.selections()
        unreadable = any(v is None for v in selections.values())
        keep, pending = {}, {}
        for identity, names in groups.items():
            if len(names) < 2:
                continue
            if any(studio_edits.lock_holder(self.edits, n) is not None for n in names):
                continue  # an editor has one of them open: decide after it closes
            chosen = choices.get(identity)
            if chosen in names:
                keep[identity] = chosen
                continue
            selected = {n for v in selections.values() if v for n in v.get('asset', []) + v.get('assetOff', []) if n in names}
            if len(selected) == 1 and not unreadable:
                keep[identity] = selected.pop()
            else:
                pending[identity] = {
                    'identity': identity,
                    'options': [{'name': n, 'selectedIn': sorted(k for k, v in selections.items() if v and n in v.get('asset', []) + v.get('assetOff', [])),
                                 'modified': (self.mods / n / 'mod.json').stat().st_mtime} for n in names],
                    **({'note': 'A selection or profile file could not be read.'} if unreadable else {}),
                }
        return keep, pending

    # ------------------------------------------------------------------ run
    def state(self):
        return read(self.state_file, {}) or {}

    def run(self, skins, choices=None, log=print):
        """Migrate what is unambiguous (and any choices given); report what still needs a choice."""
        from ap_modding import studio_edits
        with studio_edits.publishing(self.edits, timeout=60):
            studio_edits.finish_pending(self.edits, self.mods)
            self.library.recover()
            state = self.state()
            choices = {**state.get('choices', {}), **(choices or {})}
            remap_total = dict(state.get('remap', {}))
            for journal in sorted(self.runs.glob('*/plan.json')):
                if not (journal.parent / 'done').exists() and not journal.parent.name.endswith('-reverted'):
                    remap_total.update(self._execute(journal, log))
            groups, orphans, stale = self.inventory(skins)
            keep, pending = self.decide(groups, choices)
            steps = []
            for identity, chosen in sorted(keep.items()):
                for name in groups[identity]:
                    if name != chosen:
                        steps.append({'op': 'archive-edit', 'name': name, 'identity': identity, 'keep': chosen, 'key': _archive_key()})
            steps += [{'op': 'archive-file', 'path': n, 'key': _archive_key()} for n in orphans]
            steps += [{'op': 'archive-file', 'path': '.unsaved/' + n, 'key': _archive_key()} for n in stale]
            if steps:
                folder = self.runs / (_archive_key())
                remap = {s['name']: s['keep'] for s in steps if s['op'] == 'archive-edit'}
                selection = {}
                for relative, value in self.selections().items():
                    source = self.data / relative
                    if value is None:
                        continue  # never rewrite a file that could not be read
                    target = folder / 'before' / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(source.read_bytes())
                    names = value.get('asset', [])
                    mapped = []
                    for n in names:
                        n = remap.get(n, n)
                        if n not in mapped:
                            mapped.append(n)
                    parked_names = value.get('assetOff', [])
                    parked = []  # Batch D: parked choices follow the remap; "on" wins over "parked"
                    for n in parked_names:
                        n = remap.get(n, n)
                        if n not in parked and n not in mapped:
                            parked.append(n)
                    entry = {'before': _sha(source)}
                    if mapped != names or parked != parked_names:
                        after = _json_bytes({**value, 'asset': mapped, **({'assetOff': parked} if 'assetOff' in value else {})})
                        (folder / 'after' / relative).parent.mkdir(parents=True, exist_ok=True)
                        (folder / 'after' / relative).write_bytes(after)
                        entry['after'] = hashlib.sha256(after).hexdigest()
                    selection[relative] = entry
                write(folder / 'plan.json', {'version': VERSION, 'steps': steps, 'remap': remap, 'selection': selection})
                remap_total.update(self._execute(folder / 'plan.json', log))
            state = {'version': VERSION, 'choices': {k: v for k, v in choices.items() if k in pending},
                     'pending': sorted(pending.values(), key=lambda p: p['identity']), 'complete': not pending,
                     'remap': remap_total, 'runs': sorted(p.parent.name for p in self.runs.glob('*/done'))}
            if state != self.state():
                write(self.state_file, state)
            return state

    def _execute(self, journal, log):
        plan = read(journal)
        removed = self.data / 'removed'
        for step in plan['steps']:
            record = removed / step['key']
            if step['op'] == 'archive-edit':
                data = read(record / 'record.json', None)
                if data is None:
                    if not (self.mods / step['name']).is_dir():
                        raise RuntimeError(f"Migration expected {step['name']} in the library; nothing more was changed.")
                    self.library.remove('asset', step['name'], key=step['key'], reason='1.1-migration-superseded', keep_selection=True)
                    log(f"Archived duplicate edit {step['name']} (kept {step['keep']}).")
                elif data.get('state') == 'pending':
                    self.library._finish(record)
            else:
                source, target = self.edits / step['path'], record / 'projects' / step['path']
                if not source.exists():
                    if target.is_file():
                        continue
                    raise RuntimeError(f"Migration expected {source}; nothing more was changed.")
                if not (record / 'record.json').exists():
                    record.mkdir(parents=True, exist_ok=True)
                    write(record / 'record.json', {'id': step['key'], 'name': Path(step['path']).stem, 'kind': 'project',
                                                   'reason': '1.1-migration-unused-project', 'projects': [step['path']], 'state': 'done'})
                self.library._move_file(source, target)
                log(f"Archived unused Blender project {step['path']}.")
        for relative, entry in plan.get('selection', {}).items():
            if 'after' not in entry:
                continue
            path = self.data / relative
            current = _sha(path)
            if current == entry['after']:
                continue
            if current != entry['before']:
                log(f"{relative} changed during the migration; it was left as it is.")
                continue
            temp = path.with_name(path.name + '.migrating')
            temp.write_bytes((journal.parent / 'after' / relative).read_bytes())
            os.replace(temp, path)
        (journal.parent / 'done').write_text('done', 'utf-8')
        return plan.get('remap', {})

    # ------------------------------------------------------------------ revert
    def revert(self, log=print):
        """Undo every completed run, newest first. An edit and its project come back together
        only if neither name is taken; selection files are restored only where they are still
        exactly as the migration left them. Returns what was kept and why."""
        from ap_modding import studio_edits
        kept = []
        with studio_edits.publishing(self.edits, timeout=60):
            for folder in sorted(self.runs.glob('*'), reverse=True):
                plan = read(folder / 'plan.json') if not folder.name.endswith('-reverted') else None
                if not plan:
                    continue
                removed = self.data / 'removed'
                for step in reversed(plan['steps']):
                    record = removed / step['key']
                    if step['op'] == 'archive-edit':
                        data = read(record / 'record.json', {})
                        pairs = [(record / 'item', self.mods / step['name'])] + \
                                [(record / 'projects' / r, self.edits / r) for r in data.get('projects', [])]
                        pairs = [(s, t) for s, t in pairs if s.exists()]
                        if any(t.exists() for _, t in pairs):
                            kept.append(f"{step['name']}: a library edit or project of that name exists now; kept in {record}")
                            continue
                        for source, target in pairs:
                            target.parent.mkdir(parents=True, exist_ok=True)
                            (self.library._move if source.is_dir() else self.library._move_file)(source, target)
                    else:
                        source, back = record / 'projects' / step['path'], self.edits / step['path']
                        if source.is_file():
                            if back.exists():
                                kept.append(f"{step['path']}: a file of that name exists now; kept in {record}")
                                continue
                            back.parent.mkdir(parents=True, exist_ok=True)
                            self.library._move_file(source, back)
                for relative, entry in plan.get('selection', {}).items():
                    if 'after' not in entry:
                        continue
                    current = self.data / relative
                    if not current.exists():
                        kept.append(f"{relative}: deleted after the migration; not recreated")
                    elif _sha(current) == entry['after']:
                        temp = current.with_name(current.name + '.reverting')
                        temp.write_bytes((folder / 'before' / relative).read_bytes())
                        os.replace(temp, current)
                    elif _sha(current) != entry['before']:
                        kept.append(f"{relative}: changed after the migration; kept as it is")
                (folder / 'done').unlink(missing_ok=True)
                os.replace(folder, folder.with_name(folder.name + '-reverted'))
                log(f"Reverted edit migration {folder.name}.")
            if self.state_file.exists():
                os.replace(self.state_file, self.state_file.with_name(f'edit-migration.reverted-{_archive_key()}.json'))
        return {'kept': kept}


def main(argv=None):
    """`python edit_migration.py revert <install root>`: for rollback, with Studio closed."""
    import sys
    argv = argv or sys.argv[1:]
    if len(argv) != 2 or argv[0] != 'revert':
        raise SystemExit('usage: edit_migration.py revert <install root>')
    root = Path(argv[1])
    editor = root / 'Components/Editor'  # the shared workspace lives here for every editor version
    # The 1.1 editor code (studio_edits) is needed: the active component, else any installed 1.1+ one.
    selected = (read(root / 'data/components.json', {}) or {}).get('editorVersion', '')
    candidates = [root / 'Components/EditorVersions' / selected] if selected else []
    candidates += sorted((root / 'Components/EditorVersions').glob('*'), key=lambda p: p.stat().st_mtime, reverse=True)
    src = next((c / 'src' for c in candidates if (c / 'src/ap_modding/studio_edits.py').is_file()), None)
    if src is None:
        raise SystemExit('No installed editor with the 1.1 saved-edit code was found.')
    sys.path.insert(0, str(src))
    print(json.dumps(Migration(root, editor).revert()))


if __name__ == '__main__':
    main()
