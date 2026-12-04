"""GB-19 Ratby street furniture REVERT - Unreal Engine 5.8 editor Python (not during Play/PIE).

    py "<pkg>/revert_street_furniture.py" --wave trial_mb_fd     # remove one wave
    py "<pkg>/revert_street_furniture.py" --all                  # remove every wave
    options: --dry-run (list only)  --no-save
Removes ONLY StaticMeshActors tagged Ratby_SF (+ Ratby_SF_<wave>). Houses, roads, ground and every untagged actor are never touched.
Imported meshes/materials/textures under /Game/Ratby/StreetFurniture are left in place (harmless; delete the folder by hand if you want them gone).
"""
import sys, os, json, time, traceback

TAG_ALL = 'Ratby_SF'
LABEL_BLOCK_PREFIXES = ('BC_', 'BG_', 'BM_', 'CL_', 'CP_', 'FD_', 'FDR_', 'FL_', 'HC_', 'MB_', 'WC_', 'WT_', 'House', 'Road', 'Estate')
FOLDER_ROOT = 'Ratby_StreetFurniture'


def log(msg): print('[Ratby_SF revert] ' + str(msg))


class RevertError(RuntimeError):
    pass


def script_dir():
    try: return os.path.dirname(os.path.abspath(__file__))
    except NameError: return os.path.dirname(os.path.abspath(sys.argv[0])) if sys.argv and sys.argv[0] else os.getcwd()


def in_play(unreal):
    try:
        if unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).is_in_play_in_editor(): return True
    except Exception: pass
    try:
        if unreal.EditorLevelLibrary.get_game_world() is not None: return True
    except Exception: pass
    return False


def run(argv=None, unreal_module=None):
    argv = sys.argv[1:] if argv is None else argv
    wave = None; all_waves = False; dry = False; nosave = False
    it = iter(argv)
    for t in it:
        if t == '--wave': wave = next(it)
        elif t == '--all': all_waves = True
        elif t == '--dry-run': dry = True
        elif t == '--no-save': nosave = True
        else: raise RevertError(f'unknown argument {t!r}')
    if bool(wave) == all_waves: raise RevertError('pass exactly one of --wave <name> or --all')
    unreal = unreal_module
    if unreal is None:
        import unreal as _u; unreal = _u
    result = dict(ok=False, wave=wave or 'ALL', dry_run=dry, started=time.strftime('%Y-%m-%d %H:%M:%S'))
    try:
        if in_play(unreal): raise RevertError('Play-In-Editor / game world is running - stop Play and run again.')
        sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
        targets = []; skipped_untouched = 0; per_wave = {}
        for a in sub.get_all_level_actors():
            tags = [str(t) for t in a.tags]
            if TAG_ALL not in tags: continue
            if not isinstance(a, unreal.StaticMeshActor): skipped_untouched += 1; continue
            if a.get_actor_label().startswith(LABEL_BLOCK_PREFIXES): skipped_untouched += 1; continue
            if not str(a.get_folder_path()).startswith(FOLDER_ROOT): skipped_untouched += 1; continue
            waves = [t[len(TAG_ALL) + 1:] for t in tags if t.startswith(TAG_ALL + '_')]
            if wave and wave not in waves: continue
            targets.append(a)
            for w in waves: per_wave[w] = per_wave.get(w, 0) + 1
        log(f'{len(targets)} street-furniture actors to remove {per_wave} (protected/skipped: {skipped_untouched})')
        if not dry:
            for a in targets: sub.destroy_actor(a)
            if not nosave:
                unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).save_current_level()
                unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True); result['saved_level'] = True
            gone = set(id(a) for a in targets)
            left = [a for a in sub.get_all_level_actors() if id(a) in gone]
            if left: raise RevertError(f'{len(left)} tagged actors still present after revert')
        result.update(ok=True, removed=0 if dry else len(targets), matched=len(targets), per_wave=per_wave, protected_skipped=skipped_untouched)
    except Exception as e:
        result.update(ok=False, error=str(e), trace=traceback.format_exc()); log('FAILED: ' + str(e))
    name = f'revert_street_furniture_{wave or "ALL"}_result.json'
    try:
        with open(os.path.join(script_dir(), name), 'w') as f: json.dump(result, f, indent=1)
    except Exception: pass
    if not result['ok']: raise RevertError(result['error'])
    return result


if __name__ == '__main__':
    try: run()
    except RevertError as e: log('ABORTED: ' + str(e))
