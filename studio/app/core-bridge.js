'use strict';
// Standalone, Electron-free adapter to the repository's existing tested mod core.
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const sha = (data) => crypto.createHash('sha256').update(data).digest('hex');

// Core 0.5 camera matrix: the rows (cameras) and the columns of one of its simple options:
// "Disable fading" and (alpha.4) the enhanced angles ("look straight up or down", noPitchClamp).
const GROUPS = {
  fade: { test: (g) => /fad/i.test(g.label || '') || /fade/i.test(g.brief || ''), name: 'disable fading' },
  angles: { test: (g) => /angle/i.test(g.brief || '') || (g.cols || []).includes('noPitchClamp'), name: 'enhanced camera angles' },
};
function groupShape(meta, kind = 'fade') {
  const def = (meta.settings || []).find((s) => s.key === 'cells' && s.type === 'matrix');
  const group = def && (def.simple || []).find(GROUPS[kind].test);
  if (!def || !group || !(def.rows || []).length) throw new Error(`The camera module has no "${GROUPS[kind].name}" option this version of Studio understands`);
  return { rows: def.rows.map((r) => r.value), cols: group.cols };
}
const noFadeShape = (meta) => groupShape(meta, 'fade');
function noFadeOn(meta, cells, kind = 'fade') {
  const { rows, cols } = groupShape(meta, kind);
  return rows.every((r) => cols.every((c) => ((cells || {})[r] || {})[c] === true));
}
function withNoFade(meta, cells, enabled, kind = 'fade') {
  const { rows, cols } = groupShape(meta, kind);
  const out = { ...(cells || {}) };
  for (const r of rows) {
    const row = { ...(out[r] || {}) };
    for (const c of cols) { if (enabled) row[c] = true; else delete row[c]; }
    if (Object.keys(row).length) out[r] = row; else delete out[r];
  }
  return out;
}

// alpha.5: metadata-driven settings for the official core's modules (the same mod.json contract the
// launcher's Mods popup reads). Studio shows the setting types the popup supports except "matrix"
// (the camera matrix keeps Studio's own toggles); unknown types are listed as unsupported.
const SPECIAL = new Set(['localization', 'camera', 'camera-fade', 'no-fade', 'wiki']); // Studio's own controls
const SUPPORTED = new Set(['range', 'toggle', 'choice']);
const KEY = /^[A-Za-z0-9_-]{1,64}$/;

function optionsOf(def, module, dir) {
  if (Array.isArray(def.options)) return def.options;
  if (module && typeof module.options === 'function') {
    try { return module.options(def.key, { dir }) || []; } catch { return []; }
  }
  return [];
}

/** The setting definition, normalized, or null when Studio cannot show it safely. */
function settingOf(def, module, dir) {
  if (!def || typeof def !== 'object' || typeof def.key !== 'string' || !KEY.test(def.key) || !SUPPORTED.has(def.type)) return null;
  const base = { key: def.key, type: def.type, label: String(def.label || def.key).slice(0, 120), hint: String(def.hint || '').slice(0, 1200) };
  if (def.type === 'range') {
    const min = Number(def.min), max = Number(def.max), step = def.step === undefined ? 1 : Number(def.step);
    if (![min, max, step].every(Number.isFinite) || !(min < max) || !(step > 0) || (max - min) / step > 1e6) return null;
    const dflt = Number.isFinite(Number(def.default)) ? Number(def.default) : min;
    return { ...base, min, max, step, default: dflt, prefix: String(def.prefix || '').slice(0, 8), suffix: String(def.suffix || '').slice(0, 12),
      offLabel: def.offLabel ? String(def.offLabel).slice(0, 40) : null };
  }
  if (def.type === 'toggle') return { ...base, default: def.default === true };
  const options = optionsOf(def, module, dir)
    .filter((o) => o && (typeof o.value === 'string' || (typeof o.value === 'number' && Number.isFinite(o.value))) && o.label !== undefined)
    .slice(0, 64).map((o) => ({ value: o.value, label: String(o.label).slice(0, 80) }));
  // Values keep their JSON type: 1 and "1" are different options, and a duplicate is refused (Codex review).
  const seen = new Set(options.map((o) => `${typeof o.value}:${o.value}`));
  if (!options.length || seen.size !== options.length) return null;
  return { ...base, options, default: options.some((o) => o.value === def.default) ? def.default : options[0].value };
}

/** A value for `setting`, or an Error explaining why it is refused. */
function valueFor(setting, value) {
  if (setting.type === 'toggle') return typeof value === 'boolean' ? value : new Error(`${setting.label}: expected on or off.`);
  if (setting.type === 'choice') return setting.options.some((o) => o.value === value) ? value : new Error(`${setting.label}: not one of its options.`);
  const n = Number(value);
  if (typeof value !== 'number' || !Number.isFinite(n)) return new Error(`${setting.label}: expected a number.`);
  // A tick of the slider: tolerant of floating-point error relative to one step, then normalised to the grid.
  const steps = (n - setting.min) / setting.step;
  const tick = Math.round(steps);
  if (Math.abs(steps - tick) > 1e-6) return new Error(`${setting.label}: not a multiple of ${setting.step}.`);
  const decimals = Math.min(12, Math.max(0, -Math.floor(Math.log10(setting.step)) + 2));
  const snapped = Number((setting.min + tick * setting.step).toFixed(decimals));
  if (snapped < setting.min - setting.step * 1e-6 || snapped > setting.max + setting.step * 1e-6) return new Error(`${setting.label}: outside ${setting.min}..${setting.max}.`);
  return Math.min(setting.max, Math.max(setting.min, snapped));
}

/** Every installed module's displayable settings (metadata only; code only where already trusted). */
function describeModules(folder, root, saved, loaded) {
  const out = [];
  let names = [];
  try { names = fs.readdirSync(root).sort(); } catch { return out; }
  for (const name of names) {
    if (SPECIAL.has(name) || !KEY.test(name)) continue;
    const dir = path.join(root, name);
    const file = path.join(dir, 'mod.json');
    if (!fs.existsSync(file)) continue;
    const meta = folder.readJson(file, null);
    if (!meta || typeof meta !== 'object') { out.push({ id: name, name, error: 'mod.json could not be read' }); continue; }
    const id = typeof meta.id === 'string' ? meta.id : name;
    if (id !== name || SPECIAL.has(id)) continue;
    const settings = [], unsupported = [];
    // options() only from the module the existing build loader already loaded from this very folder
    const own = loaded[name];
    const trusted = own && own.dir === dir && own.id === name ? own.module : null;
    for (const def of Array.isArray(meta.settings) ? meta.settings : []) {
      const setting = settingOf(def, trusted, dir);
      if (!setting) { unsupported.push(String((def && (def.label || def.key)) || 'setting').slice(0, 80)); continue; }
      const stored = ((saved || {})[id] || {})[setting.key];
      const ok = stored !== undefined && !(valueFor(setting, stored) instanceof Error);
      settings.push({ ...setting, value: ok ? stored : setting.default, saved: stored !== undefined });
    }
    if (!settings.length && !unsupported.length) continue;
    out.push({ id, name: String(meta.name || id).slice(0, 80), description: String(meta.description || '').slice(0, 400),
      section: String(meta.section || 'Other').slice(0, 40), order: Number.isFinite(Number(meta.order)) ? Number(meta.order) : 1000,
      version: meta.version || null, active: Boolean(trusted), settings, unsupported });
  }
  return out.sort((a, b) => a.order - b.order || a.id.localeCompare(b.id));
}

/** The shared settings file for a write: missing = {}, unreadable or odd-shaped = refuse (the core's
 *  loadSettings turns an unreadable file into {}, and writing that back would lose every setting). */
function sharedSettingsStrict(folder, home) {
  const file = path.join(folder.dataDir(home), 'settings.json');
  let value = {};
  let text = null;
  try {
    text = fs.readFileSync(file, 'utf8');
  } catch (e) {
    // only a confirmed missing file is a fresh start; any other failure (access, lock) refuses (Codex review)
    if (!e || e.code !== 'ENOENT') throw new Error(`The shared LUK.GG settings file could not be read (${(e && e.code) || e}); nothing was changed.`);
  }
  if (text !== null) {
    try { value = JSON.parse(text); } catch (e) { throw new Error(`The shared LUK.GG settings file could not be read (${e.message}); nothing was changed. Open the official launcher to repair it.`); }
  }
  if (!value || typeof value !== 'object' || Array.isArray(value) || (value.mods !== undefined && (typeof value.mods !== 'object' || value.mods === null || Array.isArray(value.mods)))) {
    throw new Error('The shared LUK.GG settings file has an unexpected shape; nothing was changed.');
  }
  return value;
}

async function execute(request, emit = () => {}) {
  // Never resolve a missing mod folder against the working directory.
  if (typeof request.modDir !== 'string' || !path.isAbsolute(request.modDir)) throw new Error('The LUK.GG mod folder must be an absolute path.');
  const home = path.resolve(request.modDir);
  const core = path.join(home, 'core');
  const folder = require(path.join(core, 'system/mod-folder.js'));
  const builder = require(path.join(core, 'game-files/build-game-files.js'));
  // Check the core's actual contract instead of trusting config.json's version.
  const missing = [['mod-folder', folder, ['readJson', 'loadSettings', 'saveSettings', 'dataDir']],
    ['build-game-files', builder, ['fingerprintOf', 'build', 'isCurrent']]]
    .flatMap(([name, mod, fns]) => fns.filter((fn) => typeof mod[fn] !== 'function').map((fn) => `${name}.${fn}`));
  if (missing.length) throw new Error(`Unsupported LUK.GG core layout (missing ${missing.join(', ')}).`);
  const config = folder.readJson(path.join(core, 'config.json'), {});
  if (request.action === 'save-wiki') {
    // alpha.4: only the Wiki shortcut, one of the values the installed wiki module offers; every
    // other shared setting is written back exactly as loaded.
    const dir = path.join(home, 'mods', 'wiki');
    const meta = folder.readJson(path.join(dir, 'mod.json'), null);
    if (!meta || meta.id !== 'wiki' || !meta.entry) throw new Error('The installed LUK.GG core has no Wiki module.');
    const entry = path.resolve(dir, String(meta.entry));
    if (!entry.startsWith(dir + path.sep) || !entry.endsWith('.js')) throw new Error('The Wiki module has no valid entry file.');
    const allowed = (require(entry).options || (() => []))('hotkey', { dir }).map((o) => o.value);
    if (typeof request.hotkey !== 'string' || !allowed.includes(request.hotkey)) throw new Error('That Wiki shortcut is not offered by the installed Wiki module.');
    // alpha.6: the same strict read as save-settings (a damaged file is never replaced by defaults)
    const fresh = sharedSettingsStrict(folder, home);
    const wiki = (fresh.mods || {}).wiki;
    if (wiki !== undefined && (typeof wiki !== 'object' || wiki === null || Array.isArray(wiki))) throw new Error('The shared Wiki settings have an unexpected shape; nothing was changed.');
    const next = { ...fresh, mods: { ...(fresh.mods || {}), wiki: { ...(wiki || {}), hotkey: request.hotkey } } };
    folder.saveSettings(home, next);
    return { wiki: { hotkey: request.hotkey } };
  }
  if (request.action === 'save-settings') {
    // alpha.5: field-level changes to the shared settings, each checked against the module's own
    // mod.json; everything else in the file (other mods, unknown fields) is written back unchanged.
    const root = path.join(home, 'mods');
    const changes = Array.isArray(request.changes) ? request.changes.slice(0, 64) : [];
    const patch = [];
    for (const c of changes) {
      if (!c || typeof c.modId !== 'string' || !KEY.test(c.modId) || SPECIAL.has(c.modId) || typeof c.key !== 'string') throw new Error('Invalid module setting change.');
      const dir = path.join(root, c.modId);
      const meta = folder.readJson(path.join(dir, 'mod.json'), null);
      if (!meta || (meta.id || c.modId) !== c.modId) throw new Error(`The LUK.GG module ${c.modId} is not installed.`);
      const def = (Array.isArray(meta.settings) ? meta.settings : []).find((d) => d && d.key === c.key);
      // Saving never runs module code (Codex review): a choice whose options only the module's code
      // knows is changed in the official launcher.
      const setting = settingOf(def, null, dir);
      if (!setting) throw new Error(`The setting ${c.modId}.${c.key} cannot be changed from Studio; use the official launcher.`);
      const value = valueFor(setting, c.value);
      if (value instanceof Error) throw value;
      patch.push([c.modId, c.key, value]);
    }
    if (request.autoUpdate !== undefined && typeof request.autoUpdate !== 'boolean') throw new Error('Invalid auto-update preference.');
    const fresh = sharedSettingsStrict(folder, home);
    const next = { ...fresh, mods: { ...(fresh.mods || {}) } };
    for (const [id, key, value] of patch) {
      const current = next.mods[id];
      if (current !== undefined && (typeof current !== 'object' || current === null || Array.isArray(current))) throw new Error(`The shared settings of ${id} have an unexpected shape; nothing was changed.`);
      next.mods[id] = { ...(current || {}), [key]: value };
    }
    if (typeof request.autoUpdate === 'boolean') next.autoUpdate = request.autoUpdate;
    folder.saveSettings(home, next);
    return { saved: patch.length, autoUpdate: next.autoUpdate !== false };
  }
  // alpha.6 (Codex review): the core's lenient reader only after the two save branches, which read strictly
  const settings = folder.loadSettings(home);
  if (request.action === 'check-updates') {
    // alpha.5: read-only check with the official signed-release code (Ed25519-verified manifest);
    // nothing is downloaded or written. Installing stays with the official launcher.
    const updates = require(path.join(core, 'system/signed-updates.js'));
    const m = await updates.fetchManifest(updates.sourceOf(config, settings), config);
    const held = updates.olderReleaseMessage(config.version, m.version);
    const meta = folder.localMeta(home);
    const files = [];
    for (const rel of held ? [] : Object.keys(m.files)) {
      const dest = folder.localPath(home, rel);
      if (!dest) continue;
      if (!folder.isShellFile(rel, meta) && !fs.existsSync(dest)) continue;
      if (!updates.fileMatches(dest, m.files[rel])) files.push(rel);
    }
    return { installed: config.version || null, release: m.version || null, serial: m.serial || null, files, held: held || null,
      checked: new Date().toISOString(), modDir: home };
  }
  if (request.action === 'asset-ids') {
    const files = require(path.join(core, 'game-files/locate-game-files.js'));
    const mmap = require(path.join(core, 'formats/mmap-cipher.js'));
    const pool = require(path.join(core, 'formats/string-pool.js'));
    const bytes = mmap.decode(fs.readFileSync(files.findPool(request.gameDir || settings.gameDir).file)).data;
    const info = pool.parse(bytes);
    return {ids:Object.fromEntries(request.paths.map(p => [p,pool.find(bytes,info,p)]))};
  }
  const list = [];
  const publicMods = [];
  // Use the launcher's own mod list (every mods/<id>, sorted; loadMods in launcher-hooks.js) so
  // both compute the same fingerprint and neither rebuilds after the other.
  // Core 0.3 renamed the camera mod no-fade -> camera-fade and an update can leave the old folder
  // behind. Then camera-fade is the camera mod and the stale no-fade stays off: it makes the same edit.
  const root = path.join(home, 'mods');
  const present = (id) => fs.existsSync(path.join(root, id, 'mod.json'));
  // Core 0.5 renamed camera-fade -> camera (a matrix of camera options); its launcher skips a
  // retired camera-fade left beside it, and so does Studio.
  const camera = present('camera') ? 'camera' : present('camera-fade') ? 'camera-fade' : present('no-fade') ? 'no-fade' : null;
  const legacyIgnored = camera === 'camera-fade' && present('no-fade');
  for (const [id, ok] of [['localization', present('localization')], ['camera-fade', camera]]) {
    if (!ok) throw new Error(`Missing compatible LUK.GG module: ${id}`);
  }
  const saved = settings.mods || {};
  // A core folder cannot tell a genuine legacy core from a current one whose camera-fade was
  // removed (both report 0.3.0), so say which module is used instead of guessing.
  if (camera === 'no-fade') emit('Using the legacy no-fade camera module (this core has no camera-fade).');
  if (legacyIgnored && (saved['no-fade'] || {}).enabled === true) {
    emit('The launcher settings enable the stale no-fade mod as well as camera-fade. Studio keeps no-fade off; Apply saves that.');
  }
  // Studio sends its camera toggle as "no-fade"; it means whichever camera mod is installed.
  const requested = (request.settings && request.settings.mods) || {};
  let cameraState = null;
  let distance = null;
  const loaded = {};
  const owned = new Set();
  for (const name of fs.readdirSync(root).sort()) {
    if (camera === 'camera' && name === 'camera-fade') continue; // retired; core 0.5's loadMods skips it too
    const dir = path.join(root, name);
    const meta = folder.readJson(path.join(dir, 'mod.json'), null);
    const required = name === 'localization' || name === camera;
    // Core 0.5's build leaves out mods that edit no game files (e.g. the wiki window).
    if (!required && meta && Array.isArray(meta.edits) && meta.edits.length === 0) continue;
    if (!meta) {
      if (required) throw new Error(`The installed LUK.GG module ${name} is not compatible: mod.json could not be read`);
      if (fs.existsSync(path.join(dir, 'mod.json'))) emit(`Skipped the mod ${name}: its mod.json could not be read.`);
      continue;
    }
    const id = meta.id || name;
    // Studio's settings are keyed by the required folder names, so those must not be aliased,
    // and no other mod may claim an id that is already in use.
    if (required && id !== name) throw new Error(`The installed LUK.GG module ${name} is not compatible: it declares the id ${id}`);
    if (!required && (id === 'localization' || id === camera || list.some((m) => m.id === id))) {
      emit(`Skipped the mod ${name}: its id ${id} is already used.`);
      continue;
    }
    let module;
    try {
      const entry = path.resolve(dir, String(meta.entry || ''));
      if (!meta.entry || !entry.startsWith(dir + path.sep) || !entry.endsWith('.js')) throw new Error('mod.json has no valid entry file');
      module = require(entry);
      if (typeof module.prepare !== 'function') throw new Error('it has no prepare()');
      if (required && typeof module.edits !== 'function') throw new Error('it has no edits()');
    } catch (e) {
      // Never fall back to the stale no-fade when the current camera mod is broken.
      if (required) throw new Error(`The installed LUK.GG module ${id} is not compatible: ${e.message}`);
      emit(`Skipped the mod ${id}, which could not be loaded: ${e.message}`);
      continue;
    }
    const values = {};
    for (const def of meta.settings || []) values[def.key] = def.default;
    const stale = legacyIgnored && name === 'no-fade';
    // Studio's "no-fade" request is its camera toggle, never a setting for the stale mod.
    Object.assign(values, saved[id], stale ? null : requested[id]);
    if (name === camera && camera === 'camera') {
      // Studio's camera toggles are the module's own simple options: "Disable fading" and (alpha.4)
      // the enhanced angles, each its columns in every camera row. Other options keep what the
      // launcher saved.
      // Only an actual change of a group: a matrix the launcher set partly (e.g. the world camera
      // only) reads as "off" here and must not be cleared by applying "off" again.
      for (const [kind, key] of [['fade', 'no-fade'], ['angles', 'camera-angles']]) {
        const want = requested[key];
        if (want && typeof want.enabled === 'boolean' && want.enabled !== noFadeOn(meta, values.cells, kind)) values.cells = withNoFade(meta, values.cells, want.enabled, kind);
      }
    } else if (name === camera && camera !== 'no-fade' && !requested[id]) Object.assign(values, requested['no-fade']);
    if (stale) {
      if (values.enabled === true) owned.add(id); // Apply saves it as off; otherwise its saved value is left alone
      values.enabled = false;
    }
    if (required) owned.add(id);
    // alpha.4: a value Studio sends (e.g. mob-distance.increase) is Studio's to save; mods Studio
    // sends nothing for keep what the launcher saved.
    if (!required && !stale && requested[id]) owned.add(id);
    let prep;
    try {
      // As in the launcher's build, a failing prepare() stops the whole request.
      prep = (await module.prepare({ settings: values, dir, log: emit, fetch: async (rel) => {
        const file = path.resolve(dir, rel);
        if (!file.startsWith(dir + path.sep) || !fs.existsSync(file)) throw new Error('The chosen translation is not installed. Download it with the existing signed updater first.');
        return { file, sha: sha(fs.readFileSync(file)) };
      } })) || {};
    } catch (e) {
      throw new Error(`The LUK.GG module ${id} could not prepare its settings: ${e.message}`);
    }
    list.push({ id, version: meta.version || null, settings: values, inputs: prep.inputs || null,
      fingerprint: prep.fingerprint || null, module });
    let options = [];
    try { options = (module.options && module.options('language', {dir})) || []; } catch (e) { emit(`${id}.options failed: ${e.message}`); }
    publicMods.push({ id, settings: values, options });
    loaded[name] = { module, meta, id, dir };
    if (name === camera) {
      cameraState = { id, enabled: camera === 'camera' ? noFadeOn(meta, values.cells) : values.enabled === true, legacyIgnored };
      if (camera === 'camera') {
        try { cameraState.angles = noFadeOn(meta, values.cells, 'angles'); } catch { cameraState.angles = null; }
      }
    }
    if (id === 'mob-distance') {
      const def = (meta.settings || []).find((d) => d.key === 'increase' && d.type === 'range');
      if (def) distance = { value: values.increase, min: def.min, max: def.max, step: def.step, hint: def.hint || '', label: def.label || '' };
    }
  }
  // A private core copied by setup has no saved gameDir yet; use the core's own game discovery.
  const finder = path.join(core, 'system/find-launcher-and-game.js');
  const gameDir = request.gameDir || settings.gameDir || (fs.existsSync(finder) ? require(finder).findGameDir() : null) || null;
  const dataDir = folder.dataDir(home);
  const fingerprint = builder.fingerprintOf(config.version || null, list);
  if (request.action === 'apply') {
    // Writing game files needs a folder the user chose or the core saved, never a discovered guess.
    if (!(request.gameDir || settings.gameDir)) throw new Error('The game folder was not found. Start the official launcher once, then try again.');
    if (!builder.isCurrent({gameDir, dataDir, fingerprint})) {
      await builder.build({gameDir, dataDir, fingerprint, mods:list, log:emit,
        progress: (frac,text) => emit(text)});
    } else emit('Existing English and camera settings are already applied.');
    // Saved only after a successful build, so a failed build keeps the previous settings. Only
    // Studio's own settings (language, camera, a stale no-fade turned off) are written; other
    // mods keep whatever the launcher saved, so no defaults get pinned.
    // alpha.4 (Codex review): re-read the shared settings after the (long) build, so a change the
    // launcher saved meanwhile is kept; only the modules Studio owns are replaced.
    const fresh = folder.loadSettings(home);
    const next = {...fresh, mods:{...(fresh.mods || {})}, gameDir};
    for (const mod of list) if (owned.has(mod.id)) next.mods[mod.id] = mod.settings;
    folder.saveSettings(home, next);
  }
  // The Wiki edits no game files, so it is not in the build list; report its shortcut and options.
  let wiki = null;
  try {
    const dir = path.join(root, 'wiki');
    const meta = folder.readJson(path.join(dir, 'mod.json'), null);
    if (meta && meta.entry) {
      const entry = path.resolve(dir, String(meta.entry));
      if (entry.startsWith(dir + path.sep) && entry.endsWith('.js')) {
        const options = (require(entry).options || (() => []))('hotkey', { dir });
        const def = (meta.settings || []).find((d) => d.key === 'hotkey') || {};
        wiki = { hotkey: ((settings.mods || {}).wiki || {}).hotkey || def.default || 'none', options, version: meta.version || null };
      }
    }
  } catch (e) { emit(`The Wiki settings could not be read: ${e.message}`); }
  let modules = [];
  try { modules = describeModules(folder, root, settings.mods, loaded); } catch (e) { emit(`Module settings could not be read: ${e.message}`); }
  const general = { autoUpdate: settings.autoUpdate !== false, version: config.version || null, modDir: home };
  return {version:config.version, gameDir, settings, mods:publicMods, camera:cameraState, distance, wiki, modules, general, fingerprint,
    current: request.checkCurrent ? builder.isCurrent({gameDir,dataDir,fingerprint}) : null};
}

if (require.main === module) {
  const request = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
  execute(request, message => process.stdout.write('LOG '+message+'\n'))
    .then(value => process.stdout.write('RESULT '+JSON.stringify(value)+'\n'))
    .catch(error => { process.stderr.write(error.stack+'\n'); process.stdout.write('FAIL '+error.message+'\n'); process.exitCode=1; });
}
module.exports = {execute};
