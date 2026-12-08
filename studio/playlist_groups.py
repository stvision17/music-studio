"""Named playlist compositions, separate from the mutable editing draft."""
import copy
import json
import re
import uuid
from datetime import datetime


def options_copy(options):
    return {key: copy.deepcopy(options[key]) for key in ('name', 'tracks', 'loops', 'fade_seconds')}


def save_group(project, options, group_id='', *, new=False):
    options = options_copy(options)
    options['name'] = options['name'].strip()
    if not options['name'] or not options['tracks']:
        raise ValueError('플레이리스트 이름과 음원 목록을 입력하세요.')
    existing = next((g for g in project.playlist_groups if g['name'].casefold() == options['name'].casefold()), None)
    if existing and (new or existing['id'] != group_id):
        raise ValueError('같은 이름의 플레이리스트가 있습니다. 보관함에서 불러오거나 다른 이름으로 저장하세요.')
    now = datetime.now().astimezone().isoformat()
    # Changing the name creates an independent group, never renames the source.
    group = existing
    if group is None:
        group = {'id': uuid.uuid4().hex[:12], 'name': options['name'], 'created': now, 'outputs': []}
        project.playlist_groups.append(group)
    group.update(options=options, updated=now)
    return group


def record_export(project, options, path, group_id=''):
    if not group_id:
        existing = next((g for g in project.playlist_groups if g['name'].casefold() == options['name'].casefold()), None)
        group_id = existing['id'] if existing else ''
    group = save_group(project, options, group_id)
    group['outputs'].append({'path': project.relative(path), 'created': datetime.now().astimezone().isoformat(),
                             'options': options_copy(options)})
    return group


def migrate_groups(project):
    """Recover pre-feature rendered lists from their immutable recipe sidecars."""
    for output in sorted(project.outputs, key=lambda item: item.get('created', '')):
        if output.get('kind') != 'playlist': continue
        try:
            path = project.path(output['path'])
            recipe = json.loads(path.with_suffix('.recipe.json').read_text(encoding='utf-8'))
            loops = max(1, int(recipe.get('loops', 1)))
            ids = [t['id'] for t in recipe['tracks']]
            if len(ids) % loops: loops = 1
            name = recipe.get('playlist_name') or re.sub(r'_\d{4}_\d{4}(?: \(\d+\))?$', '', path.stem)
            options = {'name': name, 'tracks': ids[:len(ids)//loops], 'loops': loops,
                       'fade_seconds': recipe.get('fade_seconds', 1.)}
            group = record_export(project, options, path)
            date = output.get('created') or project.created
            group['outputs'][-1]['created'] = date
            group['created'] = min(date, group['created'])
            group['updated'] = max(o['created'] for o in group['outputs'])
        except (OSError, ValueError, KeyError, TypeError, ZeroDivisionError):
            continue
    if project.playlist.get('tracks'):
        match = next((g for g in project.playlist_groups if g['options'] == project.playlist), None)
        if match:
            project.playlist_group_id = match['id']
        elif not any(g['name'].casefold() == project.playlist['name'].casefold() for g in project.playlist_groups):
            group = save_group(project, project.playlist)
            group['created'] = project.created
            project.playlist_group_id = group['id']
