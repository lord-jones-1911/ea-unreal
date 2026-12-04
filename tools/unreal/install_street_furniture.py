"""GB-19 Ratby street furniture installer - Unreal Engine 5.8 editor Python (run in the editor, NOT during Play/PIE).

    py "<pkg>/install_street_furniture.py"                          # install the wave found in the package
    py "<pkg>/install_street_furniture.py" --wave trial_mb_fd       # explicit wave
    py "<pkg>/install_street_furniture.py" --dry-run                # verify everything, touch nothing
    py "<pkg>/install_street_furniture.py" --all                    # master zip: install EVERY wave in MANIFEST wave_order, one command
    py "<pkg>/install_street_furniture.py" --all --dry-run          # verify all waves (MD5 + placements + kit), touch nothing
--all verifies every wave's MD5 + placements and the kit BEFORE touching the level, imports the kit once, spawns the
waves in order (each still tagged Ratby_SF_<wave> in its own outliner folder), saves once, and writes
install_street_furniture_all_result.json. Re-running --all (or --wave X) replaces only the tagged actors of those waves.
  options: --pkg DIR  --kit DIR|ZIP  --placements FILE  --force-import  --no-save  --keep-materials

Kit FBXs (21 meshes) - two package layouts are supported:
  * self-contained wave zip (trial_mb_fd): kit/fbx/*.fbx is inside the package itself;
  * lightweight wave zip (cooper_butler_woodville, wagtail_buttercup, ...): only placements JSON + MANIFEST +
    scripts; MANIFEST.json says "kit_included": false and still lists the MD5 of every kit FBX.
  The kit is looked up in this order (first folder holding ALL 21 FBXs with matching MD5 wins):
    1. --kit DIR (folder containing kit/fbx, or the kit/fbx folder itself) or --kit _street_furniture_kit.zip
    2. the package folder itself (<pkg>/kit/fbx)
    3. sibling folders next to the package (e.g. the extracted trial_mb_fd package, or an extracted
       _street_furniture_kit folder); a _street_furniture_kit.zip next to the package is extracted beside it
    4. meshes already imported in /Game/Ratby/StreetFurniture/Meshes by an earlier wave -> import is skipped
       (logged, and recorded as kit.mode = "already_imported" in the result JSON)
    5. otherwise it stops with a clear error listing every place it looked.
  A kit copy whose FBX MD5 differs from MANIFEST.json is never used (explicit --kit or in-package copy -> hard error).

What it does (in order, stops loudly on the first failure - nothing is half-done silently):
  1. refuses to run while Play-In-Editor / a game world is active
  2. verifies MD5 of all 21 kit FBXs and of the wave placement JSON against MANIFEST.json
  3. validates every placement (known asset, finite transform, sane scale) - nothing is spawned if any is bad
  4. imports the 21 kit FBXs once into /Game/Ratby/StreetFurniture/Meshes (existing assets skipped unless --force-import)
  5. rebuilds the kit materials cleanly (Masked + Two-Sided foliage cards, unlit matte lamp lens, wood/concrete/bark/galvanised PBR),
     assigns them to every mesh slot, fails if any slot is empty or still WorldGridMaterial
  6. spawns StaticMeshActors in outliner folders Ratby_StreetFurniture/<Wave>/<Category>, tags every actor
     Ratby_SF and Ratby_SF_<Wave>; idempotent: only actors tagged Ratby_SF_<Wave> are replaced
  7. saves the level + dirty packages and writes install_street_furniture_<wave>_result.json
Houses, roads and every actor without the Ratby_SF tag are never touched.
"""
import sys, os, json, hashlib, math, time, traceback

TAG_ALL = 'Ratby_SF'
MESH_ROOT = '/Game/Ratby/StreetFurniture/Meshes'
MAT_ROOT = '/Game/Ratby/StreetFurniture/Materials'
OUTLINER_ROOT = 'Ratby_StreetFurniture'
LABEL_BLOCK_PREFIXES = ('BC_', 'BG_', 'BM_', 'CL_', 'CP_', 'FD_', 'FDR_', 'FL_', 'HC_', 'MB_', 'WC_', 'WT_', 'House', 'Road', 'Estate')     # never delete / adopt actors that look like estate houses or roads

# clean PBR recipes by material name prefix (first match wins)
MATERIAL_RECIPES = [
    ('M_Ratby_LeafCard_', dict(kind='foliage', rough=0.85, clip=0.33)),
    ('M_Ratby_Leaf_',     dict(kind='foliage', rough=0.85, clip=0.33)),
    ('M_Ratby_Bark_',     dict(kind='tex', rough=0.95, metal=0.0, spec=0.2)),
    ('M_Ratby_Timber_',   dict(kind='tex', rough=0.78, metal=0.0, spec=0.25)),
    ('M_Ratby_Concrete',  dict(kind='tex', rough=0.92, metal=0.0, spec=0.3)),
    ('M_Ratby_Galvanised', dict(kind='tex', rough=0.38, metal=0.85, spec=0.5)),
    ('M_Ratby_Paint_',    dict(kind='tex', rough=0.55, metal=0.0, spec=0.4)),
    ('M_Ratby_Grass_',    dict(kind='tex', rough=0.95, metal=0.0, spec=0.15)),
    ('M_Ratby_Iron_',     dict(kind='const', color=(0.02, 0.02, 0.022), rough=0.6, metal=0.6)),
    ('M_Ratby_LampHousing', dict(kind='const', color=(0.07, 0.075, 0.08), rough=0.5, metal=0.5)),
    ('M_Ratby_LampLens',  dict(kind='unlit_glass', color=(0.035, 0.04, 0.045))),
]


def log(msg): print('[Ratby_SF] ' + str(msg))


class InstallError(RuntimeError):
    pass


def md5_file(path):
    h = hashlib.md5()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest().upper()


def parse_args(argv):
    a = dict(wave=None, all=False, pkg=None, kit=None, placements=None, force_import=False, dry_run=False, no_save=False, keep_materials=False)
    it = iter(argv)
    for t in it:
        if t == '--wave': a['wave'] = next(it)
        elif t == '--pkg': a['pkg'] = next(it)
        elif t == '--all': a['all'] = True
        elif t == '--kit': a['kit'] = next(it)
        elif t == '--placements': a['placements'] = next(it)
        elif t == '--force-import': a['force_import'] = True
        elif t == '--dry-run': a['dry_run'] = True
        elif t == '--no-save': a['no_save'] = True
        elif t == '--keep-materials': a['keep_materials'] = True
        else: raise InstallError(f'unknown argument {t!r}')
    return a


def script_dir():
    try: return os.path.dirname(os.path.abspath(__file__))
    except NameError: return os.path.dirname(os.path.abspath(sys.argv[0])) if sys.argv and sys.argv[0] else os.getcwd()


def find_pkg(explicit):
    cands = [explicit] if explicit else [script_dir(), os.path.dirname(script_dir())]
    for c in cands:
        if c and os.path.isfile(os.path.join(c, 'MANIFEST.json')): return c
    raise InstallError(f'MANIFEST.json not found (looked in {cands}); pass --pkg <folder containing MANIFEST.json>')


# ------------------------------------------------------------------ editor helpers
def in_play(unreal):
    """True while PIE / simulate / a game world is running."""
    try:
        lev = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
        if lev.is_in_play_in_editor(): return True
    except Exception: pass
    try:
        if unreal.EditorLevelLibrary.get_game_world() is not None: return True
    except Exception: pass
    return False


def actor_tags(actor):
    return [str(t) for t in actor.tags]


def all_level_actors(unreal):
    return list(unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors())


def sf_actors(unreal, wave=None):
    out = []
    for a in all_level_actors(unreal):
        if not isinstance(a, unreal.StaticMeshActor): continue
        tg = actor_tags(a)
        if TAG_ALL not in tg: continue
        if wave is not None and f'{TAG_ALL}_{wave}' not in tg: continue
        if a.get_actor_label().startswith(LABEL_BLOCK_PREFIXES): continue
        out.append(a)
    return out


# ------------------------------------------------------------------ verification
def verify_package(pkg, wave_arg, placements_arg):
    man = json.load(open(os.path.join(pkg, 'MANIFEST.json')))
    problems = []
    pl_path = placements_arg
    if not pl_path:
        cands = [w for w in man['waves']] if wave_arg is None else [wave_arg]
        if len(cands) != 1: raise InstallError(f'several waves in package {list(man["waves"])}: pass --wave <name> or --all')
        wave_arg = cands[0]; pl_path = os.path.join(pkg, man['waves'][wave_arg]['file'])
    if not os.path.isfile(pl_path): raise InstallError(f'placement file not found: {pl_path}')
    doc = json.load(open(pl_path)); wave = doc['wave']
    if wave_arg and wave_arg != wave: raise InstallError(f'--wave {wave_arg} but file says {wave}')
    if wave not in man['waves']: raise InstallError(f'wave {wave} is not listed in MANIFEST.json waves {list(man["waves"])}')
    want = man['waves'][wave]['md5'].upper(); got = md5_file(pl_path)
    if got != want: problems.append(f'placement MD5 mismatch {os.path.basename(pl_path)}: {got} != {want}')
    if problems: raise InstallError('manifest verification failed:\n  ' + '\n  '.join(problems))
    return man, doc, pl_path


def kit_problems(root, man):
    """[] if root holds every kit FBX with the MANIFEST MD5; else a list of problems (missing first)."""
    probs = []
    for name, rec in man['kit_fbx'].items():
        p = os.path.join(root, rec['path'])
        if not os.path.isfile(p): probs.append(f'missing FBX {rec["path"]}'); continue
        got = md5_file(p)
        if got != rec['md5'].upper(): probs.append(f'MD5 mismatch {rec["path"]}: {got} != {rec["md5"]}')
    return probs


def _roots_for(path):
    """A user path may be the package-like root (has kit/fbx) or the kit/fbx folder itself."""
    path = os.path.abspath(path)
    if os.path.basename(path).lower() == 'fbx' and os.path.basename(os.path.dirname(path)).lower() == 'kit':
        return [os.path.dirname(os.path.dirname(path))]
    if os.path.basename(path).lower() == 'kit': return [os.path.dirname(path)]
    return [path]


def _extract_kit_zip(zp):
    import zipfile
    dest = os.path.splitext(zp)[0]
    if not os.path.isdir(os.path.join(dest, 'kit', 'fbx')):
        with zipfile.ZipFile(zp) as z: z.extractall(dest)
    return dest


def resolve_kit(unreal, pkg, man, kit_arg, force):
    """Find the kit FBX root (see module docstring). Returns dict(mode, root, searched)."""
    searched = []
    def bad(root, probs): return any(p.startswith('MD5') for p in probs)
    if kit_arg:
        src = _extract_kit_zip(kit_arg) if kit_arg.lower().endswith('.zip') and os.path.isfile(kit_arg) else kit_arg
        for r in _roots_for(src):
            probs = kit_problems(r, man); searched.append(r)
            if not probs: return dict(mode='explicit', root=r, searched=searched)
            raise InstallError(f'--kit {kit_arg}: kit verification failed:\n  ' + '\n  '.join(probs[:25]))
    probs = kit_problems(pkg, man); searched.append(pkg)
    if not probs: return dict(mode='in_package', root=pkg, searched=searched)
    if bad(pkg, probs) or man.get('kit_included', True):
        raise InstallError('manifest verification failed (kit inside package):\n  ' + '\n  '.join(probs[:25]))
    parent = os.path.dirname(os.path.abspath(pkg))
    for zp in sorted(os.path.join(parent, f) for f in os.listdir(parent) if f.lower().startswith('_street_furniture_kit') and f.lower().endswith('.zip')):
        try: _extract_kit_zip(zp)
        except Exception as e: log(f'kit zip {zp} unreadable: {e}')
    sibs = [parent] + sorted(os.path.join(parent, d) for d in os.listdir(parent) if os.path.isdir(os.path.join(parent, d)) and os.path.abspath(os.path.join(parent, d)) != os.path.abspath(pkg))
    for r in sibs:
        if not os.path.isdir(os.path.join(r, 'kit', 'fbx')): continue
        probs = kit_problems(r, man); searched.append(r)
        if not probs: return dict(mode='sibling', root=r, searched=searched)
        log(f'ignoring kit copy in {r}: {probs[0]}')
    if unreal is not None:
        eal = unreal.EditorAssetLibrary
        missing = [n for n in man['kit_fbx'] if not eal.does_asset_exist(f'{MESH_ROOT}/{n}')]
        searched.append(MESH_ROOT)
        if not missing:
            if force: raise InstallError('--force-import needs the kit FBXs, but none were found (pass --kit)')
            log(f'kit FBXs not found next to the package - all {len(man["kit_fbx"])} meshes already imported in {MESH_ROOT}: import skipped')
            return dict(mode='already_imported', root=None, searched=searched)
    raise InstallError('kit FBXs not found and not already imported. Looked in:\n  ' + '\n  '.join(searched) +
                       '\nExtract _street_furniture_kit.zip (or the trial_mb_fd package) next to this package, or pass --kit <folder|zip>.')


def validate_placements(man, doc):
    kit = man['kit_fbx']; bad = []; seen = set()
    for it in doc['placements']:
        i = it.get('id')
        if i in seen: bad.append(f'{i}: duplicate id')
        seen.add(i)
        if it['asset'] not in kit: bad.append(f'{i}: unknown asset {it["asset"]}')
        vals = list(it['ue_loc_cm']) + list(it['ue_rot_deg']) + list(it['scale'])
        if len(it['ue_loc_cm']) != 3 or len(it['ue_rot_deg']) != 3 or len(it['scale']) != 3: bad.append(f'{i}: bad vector length')
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in vals): bad.append(f'{i}: non-finite value')
        if any(not (0.05 <= s <= 5.0) for s in it['scale']): bad.append(f'{i}: scale out of range {it["scale"]}')
        if abs(it['ue_rot_deg'][1]) > 25 or abs(it['ue_rot_deg'][0]) > 25: bad.append(f'{i}: pitch/roll beyond 25 deg')
        if not it.get('folder'): bad.append(f'{i}: no outliner folder')
    if bad: raise InstallError(f'{len(bad)} invalid placements, first: {bad[:5]}')
    if doc['counts']['total'] != len(doc['placements']): raise InstallError('placement count does not match counts.total')


# ------------------------------------------------------------------ import
def import_kit(unreal, pkg, man, force, kit=None):
    if kit is not None and kit['mode'] == 'already_imported':
        return dict(imported=[], skipped=sorted(man['kit_fbx']), mode='already_imported')
    eal = unreal.EditorAssetLibrary; tools = unreal.AssetToolsHelpers.get_asset_tools()
    if not eal.does_directory_exist(MESH_ROOT): eal.make_directory(MESH_ROOT)
    tasks = []; skipped = []
    for name, rec in man['kit_fbx'].items():
        if eal.does_asset_exist(f'{MESH_ROOT}/{name}') and not force: skipped.append(name); continue
        t = unreal.AssetImportTask()
        t.set_editor_property('filename', os.path.join(pkg, rec['path']).replace('\\', '/'))
        t.set_editor_property('destination_path', MESH_ROOT)
        t.set_editor_property('destination_name', name)
        t.set_editor_property('replace_existing', True)
        t.set_editor_property('replace_existing_settings', True)
        t.set_editor_property('automated', True)
        t.set_editor_property('save', False)
        o = unreal.FbxImportUI()
        o.set_editor_property('import_mesh', True)
        o.set_editor_property('import_as_skeletal', False)
        o.set_editor_property('import_animations', False)
        o.set_editor_property('import_materials', True)
        o.set_editor_property('import_textures', True)
        o.set_editor_property('automated_import_should_detect_type', False)
        o.set_editor_property('mesh_type_to_import', unreal.FBXImportType.FBXIT_STATIC_MESH)
        sm = o.static_mesh_import_data
        sm.set_editor_property('combine_meshes', True)
        sm.set_editor_property('auto_generate_collision', False)          # keep the UCX_ hulls only
        sm.set_editor_property('generate_lightmap_u_vs', True)
        sm.set_editor_property('import_uniform_scale', 1.0)
        t.set_editor_property('options', o)
        tasks.append(t)
    if tasks:
        log(f'importing {len(tasks)} FBX (skipped {len(skipped)} existing)')
        tools.import_asset_tasks(tasks)
    missing = [n for n in man['kit_fbx'] if not eal.does_asset_exist(f'{MESH_ROOT}/{n}')]
    if missing: raise InstallError(f'FBX import failed for: {missing}')
    return dict(imported=[t.get_editor_property('destination_name') for t in tasks], skipped=skipped)


# ------------------------------------------------------------------ materials
def recipe_for(name):
    for pref, r in MATERIAL_RECIPES:
        if name.startswith(pref): return r
    return None


def find_material_asset(unreal, name):
    eal = unreal.EditorAssetLibrary
    for root in (MAT_ROOT, MESH_ROOT, '/Game/Ratby/StreetFurniture'):
        p = f'{root}/{name}'
        if eal.does_asset_exist(p): return eal.load_asset(p)
    for p in eal.list_assets('/Game/Ratby/StreetFurniture', recursive=True, include_folder=False):
        if p.split('/')[-1].split('.')[0] == name:
            return eal.load_asset(p)
    return None


def _scalar(mel, mat, unreal, value, x, y):
    n = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, x, y); n.set_editor_property('r', float(value)); return n


def _color(mel, mat, unreal, rgb, x, y):
    n = mel.create_material_expression(mat, unreal.MaterialExpressionConstant3Vector, x, y); n.set_editor_property('constant', unreal.LinearColor(rgb[0], rgb[1], rgb[2], 1.0)); return n


def rebuild_material(unreal, mat, name, rec):
    """Clean node graph from the textures the FBX import created (or a flat colour if the material has none)."""
    mel = unreal.MaterialEditingLibrary
    try: textures = list(mel.get_used_textures(mat))
    except Exception: textures = []
    mel.delete_all_material_expressions(mat)
    P = unreal.MaterialProperty
    kind = rec['kind']
    mat.set_editor_property('two_sided', kind == 'foliage')
    mat.set_editor_property('blend_mode', unreal.BlendMode.BLEND_MASKED if kind == 'foliage' else unreal.BlendMode.BLEND_OPAQUE)
    mat.set_editor_property('shading_model', unreal.MaterialShadingModel.MSM_UNLIT if kind == 'unlit_glass' else unreal.MaterialShadingModel.MSM_DEFAULT_LIT)
    if kind == 'foliage':
        mat.set_editor_property('opacity_mask_clip_value', rec['clip'])
        if not textures: raise InstallError(f'{name}: foliage material has no texture (FBX textures not imported)')
    if kind in ('tex', 'foliage'):
        if not textures: raise InstallError(f'{name}: no texture found after import (expected embedded kit texture)')
        ts = mel.create_material_expression(mat, unreal.MaterialExpressionTextureSample, -600, 0); ts.set_editor_property('texture', textures[0])
        mel.connect_material_property(ts, 'RGB', P.MP_BASE_COLOR)
        if kind == 'foliage': mel.connect_material_property(ts, 'A', P.MP_OPACITY_MASK)
    elif kind == 'const':
        mel.connect_material_property(_color(mel, mat, unreal, rec['color'], -600, 0), '', P.MP_BASE_COLOR)
    elif kind == 'unlit_glass':
        mel.connect_material_property(_color(mel, mat, unreal, rec['color'], -600, 0), '', P.MP_EMISSIVE_COLOR)
    if kind != 'unlit_glass':
        mel.connect_material_property(_scalar(mel, mat, unreal, rec.get('rough', 0.8), -600, 200), '', P.MP_ROUGHNESS)
        mel.connect_material_property(_scalar(mel, mat, unreal, rec.get('metal', 0.0), -600, 300), '', P.MP_METALLIC)
        if 'spec' in rec: mel.connect_material_property(_scalar(mel, mat, unreal, rec['spec'], -600, 400), '', P.MP_SPECULAR)
    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat, False)


def configure_materials(unreal, man, keep):
    eal = unreal.EditorAssetLibrary; report = dict(rebuilt=[], kept=[], assigned=[], unresolved=[])
    names = sorted({m['material'] for rec in man['kit_fbx'].values() for m in rec.get('materials', [])})
    mats = {}
    for n in names:
        mat = find_material_asset(unreal, n)
        if mat is None: report['unresolved'].append(f'{n}: material asset not found after import'); continue
        rec = recipe_for(n)
        if rec is None: report['unresolved'].append(f'{n}: no PBR recipe'); continue
        if keep: report['kept'].append(n)
        else: rebuild_material(unreal, mat, n, rec); report['rebuilt'].append(n)
        mats[n] = mat
    for mesh_name, rec in man['kit_fbx'].items():
        mesh = eal.load_asset(f'{MESH_ROOT}/{mesh_name}')
        slots = list(mesh.static_materials)
        if not slots: report['unresolved'].append(f'{mesh_name}: no material slots')
        for i, sl in enumerate(slots):
            slot = str(sl.material_slot_name); cur = sl.material_interface
            cur_name = cur.get_name() if cur is not None else None
            want = mats.get(slot)
            if want is None:
                report['unresolved'].append(f'{mesh_name}[{i}] slot {slot}: no kit material'); continue
            if cur is None or cur_name != want.get_name() or 'WorldGridMaterial' in (cur_name or ''):
                mesh.set_material(i, want); report['assigned'].append(f'{mesh_name}[{i}]={want.get_name()}')
        eal.save_loaded_asset(mesh, False)
        # re-read and verify
        for i, sl in enumerate(mesh.static_materials):
            mi = sl.material_interface
            if mi is None or 'WorldGridMaterial' in mi.get_name(): report['unresolved'].append(f'{mesh_name}[{i}] still unresolved / WorldGridMaterial')
    if report['unresolved']: raise InstallError('unresolved material slots:\n  ' + '\n  '.join(report['unresolved']))
    return report


# ------------------------------------------------------------------ spawn
def set_tags(actor, wave, unreal):
    mk = (lambda s: unreal.Name(s)) if hasattr(unreal, 'Name') else (lambda s: s)
    actor.set_editor_property('tags', [mk(TAG_ALL), mk(f'{TAG_ALL}_{wave}')])


def spawn_wave(unreal, doc, wave):
    sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    old = sf_actors(unreal, wave)
    log(f'wave {wave}: removing {len(old)} previously installed actors (tag {TAG_ALL}_{wave})')
    for a in old: a.destroy_actor() if hasattr(a, 'destroy_actor') else sub.destroy_actor(a)
    meshes = {}; spawned = []
    eal = unreal.EditorAssetLibrary
    with unreal.ScopedSlowTask(len(doc['placements']), f'Ratby street furniture: {wave}') as task:
        task.make_dialog(True)
        for it in doc['placements']:
            if task.should_cancel(): raise InstallError('cancelled by user - partial wave present, re-run to replace it')
            task.enter_progress_frame(1)
            mesh = meshes.get(it['asset']) or meshes.setdefault(it['asset'], eal.load_asset(f"{MESH_ROOT}/{it['asset']}"))
            if mesh is None: raise InstallError(f"mesh missing {it['asset']}")
            x, y, z = it['ue_loc_cm']; r, p, yw = it['ue_rot_deg']
            a = sub.spawn_actor_from_class(unreal.StaticMeshActor, unreal.Vector(x, y, z), unreal.Rotator(r, p, yw))
            if a is None: raise InstallError(f"spawn failed for {it['id']}")
            comp = a.static_mesh_component
            comp.set_static_mesh(mesh)
            comp.set_mobility(unreal.ComponentMobility.STATIC)
            a.set_actor_scale3d(unreal.Vector(*it['scale']))
            if it['category'] in ('Hedge', 'Bush', 'Grass'): comp.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
            a.set_actor_label(f"SF_{wave}_{it['id']}_{it['asset'].replace('SM_Ratby_', '')}")
            a.set_folder_path(f"{OUTLINER_ROOT}/{wave}/{it['folder']}")
            set_tags(a, wave, unreal)
            spawned.append(a)
    return spawned


# ------------------------------------------------------------------ main
def wave_order(man):
    order = [w for w in man.get('wave_order', []) if w in man['waves']]
    return order + [w for w in man['waves'] if w not in order]


def run_all(args, unreal):
    t0 = time.time(); result = dict(ok=False, args=args, started=time.strftime('%Y-%m-%d %H:%M:%S'), mode='all'); pkg = None
    try:
        if args['wave'] or args['placements']: raise InstallError('--all cannot be combined with --wave / --placements')
        if in_play(unreal): raise InstallError('Play-In-Editor / game world is running - stop Play and run again (refusing to modify the level).')
        pkg = find_pkg(args['pkg']); man = json.load(open(os.path.join(pkg, 'MANIFEST.json'))); order = wave_order(man)
        docs = []
        for w in order:                                   # verify EVERYTHING first - nothing is touched if any wave is bad
            _, doc, pl_path = verify_package(pkg, w, None); validate_placements(man, doc); docs.append(doc)
        kit = resolve_kit(unreal, pkg, man, args['kit'], args['force_import']); result['kit'] = kit
        result.update(pkg=pkg, waves=order, manifest_md5_ok=True, placements_valid={d['wave']: len(d['placements']) for d in docs})
        log(f'--all: {len(order)} waves verified ({sum(len(d["placements"]) for d in docs)} placements); kit: {kit["mode"]}')
        if args['dry_run']:
            result.update(ok=True, dry_run=True); log('dry run complete - nothing changed'); return finish(result, pkg, unreal, 'all', t0)
        result['import'] = import_kit(unreal, kit['root'], man, args['force_import'], kit)
        result['materials'] = configure_materials(unreal, man, args['keep_materials'])
        result['spawned'] = {}
        for doc in docs:
            w = doc['wave']; sp = spawn_wave(unreal, doc, w)
            if len(sf_actors(unreal, w)) != len(doc['placements']): raise InstallError(f'verification: wave {w} tagged actors != placements')
            result['spawned'][w] = len(sp); log(f'wave {w}: {len(sp)} actors in {OUTLINER_ROOT}/{w}/*')
        if not args['no_save']:
            lev = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem); lev.save_current_level()
            unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True); result['saved_level'] = True
        result.update(ok=True, total=sum(result['spawned'].values())); log(f'DONE --all: {result["total"]} actors in {len(order)} waves')
    except Exception as e:
        result.update(ok=False, error=str(e), trace=traceback.format_exc()); log('FAILED: ' + str(e))
    return finish(result, pkg, unreal, 'all', t0)


def run(argv=None, unreal_module=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args['all']:
        unreal = unreal_module
        if unreal is None:
            import unreal as _u; unreal = _u
        return run_all(args, unreal)
    t0 = time.time(); result = dict(ok=False, args=args, started=time.strftime('%Y-%m-%d %H:%M:%S'))
    unreal = unreal_module
    if unreal is None:
        import unreal as _u; unreal = _u
    pkg = None; wave = args['wave'] or 'unknown'
    try:
        if in_play(unreal): raise InstallError('Play-In-Editor / game world is running - stop Play and run again (refusing to modify the level).')
        pkg = find_pkg(args['pkg'])
        man, doc, pl_path = verify_package(pkg, args['wave'], args['placements']); wave = doc['wave']
        kit = resolve_kit(unreal, pkg, man, args['kit'], args['force_import']); result['kit'] = kit; kit_root = kit['root']
        result.update(wave=wave, pkg=pkg, manifest_md5_ok=True, placement_file=os.path.basename(pl_path), placement_md5=man['waves'][wave]['md5'])
        validate_placements(man, doc); result['placements_valid'] = len(doc['placements'])
        log(f'kit: {kit["mode"]} ({kit["root"] or MESH_ROOT}); ' + (f'MD5 OK for {len(man["kit_fbx"])} FBX' if kit['root'] else 'FBX import skipped (meshes already in project)') + f' + {os.path.basename(pl_path)} MD5 OK; {len(doc["placements"])} placements valid')
        if args['dry_run']:
            result.update(ok=True, dry_run=True, counts=doc['counts']); log('dry run complete - nothing changed'); return finish(result, pkg, unreal, wave, t0)
        result['import'] = import_kit(unreal, kit_root, man, args['force_import'], kit)
        result['materials'] = configure_materials(unreal, man, args['keep_materials'])
        spawned = spawn_wave(unreal, doc, wave)
        tagged = sf_actors(unreal, wave)
        if len(tagged) != len(doc['placements']): raise InstallError(f'verification: {len(tagged)} tagged actors != {len(doc["placements"])} placements')
        by_cat = {}
        for it in doc['placements']: by_cat[it['category']] = by_cat.get(it['category'], 0) + 1
        result.update(ok=True, spawned=len(spawned), by_category=by_cat, counts=doc['counts'])
        if not args['no_save']:
            lev = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem); lev.save_current_level()
            unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True); result['saved_level'] = True
        log(f'DONE wave {wave}: {len(spawned)} actors in {OUTLINER_ROOT}/{wave}/*')
    except Exception as e:
        result.update(ok=False, error=str(e), trace=traceback.format_exc()); log('FAILED: ' + str(e))
    return finish(result, pkg, unreal, wave, t0)


def finish(result, pkg, unreal, wave, t0):
    result['seconds'] = round(time.time() - t0, 2)
    name = f'install_street_furniture_{wave}_result.json'
    for d in (script_dir(), pkg, os.getcwd()):
        try:
            if d:
                with open(os.path.join(d, name), 'w') as f: json.dump(result, f, indent=1, default=str)
                result['result_file'] = os.path.join(d, name); break
        except Exception: continue
    if not result.get('ok'): raise InstallError(result.get('error', 'failed'))
    return result


if __name__ == '__main__':
    try: run()
    except InstallError as e: log('ABORTED: ' + str(e))
