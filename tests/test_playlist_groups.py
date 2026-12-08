import copy
import json

import pytest
from PySide6.QtCore import Qt
from studio.project import Project
from studio.playlist_groups import save_group, record_export
from test_project_workflow import editor
from test_production import complete
from PIL import Image


def test_groups_are_independent_and_exports_keep_composition(tmp_path):
    project = Project.create(tmp_path, 'groups')
    options = dict(name='아침', tracks=['a', 'b', 'a'], loops=2, fade_seconds=.3)
    group = save_group(project, options)
    created = group['created']
    record_export(project, options, project.root/'ply_mov'/'first.mp4', group['id'])
    options['tracks'].pop()
    save_group(project, options, group['id'])
    assert group['outputs'][0]['options']['tracks'] == ['a', 'b', 'a']
    second = save_group(project, dict(options, name='저녁'), new=True)
    second['options']['tracks'].reverse()
    assert group['options']['tracks'] == ['a', 'b']
    assert group['created'] == created
    with pytest.raises(ValueError):
        save_group(project, options, new=True)
    project.save()
    restored = Project.load(project.root)
    assert restored.playlist_groups == project.playlist_groups


def test_legacy_output_recipes_recover_named_groups(tmp_path):
    project = Project.create(tmp_path, 'legacy')
    for date, ids, suffix in [('2026-10-01T10:00:00', ['a', 'b'], '1001_1000'),
                               ('2026-10-02T10:00:00', ['b', 'a', 'b'], '1002_1000')]:
        path = project.root/'ply_mov'/f'아침_{suffix}.mp4'
        path.with_suffix('.recipe.json').write_text(json.dumps(dict(
            loops=2, fade_seconds=.5, tracks=[{'id': key} for key in ids*2])), encoding='utf-8')
        project.outputs.append(dict(kind='playlist', path=project.relative(path), created=date))
    project.save()
    path = project.root/'project.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    del data['playlist_groups']
    path.write_text(json.dumps(data), encoding='utf-8')
    before = path.read_bytes()
    restored = Project.load(project.root, read_only=True)
    assert path.read_bytes() == before
    group, = restored.playlist_groups
    assert group['name'] == '아침' and group['created'] == '2026-10-01T10:00:00'
    assert group['options']['tracks'] == ['b', 'a', 'b']
    assert group['options']['loops'] == 2 and len(group['outputs']) == 2


def test_ui_load_edit_save_as_and_dates(editor, tmp_path):
    window, settle, app = editor
    ids = [track.id for track in window.project.tracks]
    window.load_playlist_options(dict(name='아침', tracks=ids, loops=2, fade_seconds=.5), '')
    group = window.save_playlist_group()
    original = copy.deepcopy(group)
    window.playlist_order.setCurrentRow(0)
    window.remove_playlist()
    assert group == original
    other = window.save_playlist_group(new=True, name='저녁')
    assert other['options']['tracks'] == [ids[1]] and group == original
    table = window.playlist_groups_table
    for row in range(table.rowCount()):
        if table.item(row, 0).data(Qt.ItemDataRole.UserRole) == group['id']:
            table.selectRow(row)
            assert table.item(row, 1).text() == group['created'][:16].replace('T', ' ')
    window.load_playlist_group()
    assert window.project.playlist == original['options']
    assert window.playlist_order.count() == 2
    window.tabs.setCurrentIndex(3)
    for size in [(1420, 980), (1100, 780)]:
        window.resize(*size)
        window.show()
        for index in [1, 2]:
            window.production_tabs.setCurrentIndex(index)
            app.processEvents()
            window.grab().save(str(tmp_path/f'groups-{size[0]}-{index}.png'))


def test_ui_render_versions_and_load_original_composition(editor, tmp_path):
    window, settle, app = editor
    image = tmp_path/'cover.png'
    Image.new('RGB', (320, 180), '#608090').save(image)
    for track in window.project.tracks:
        complete(window.project, track, image, skip=True)
    ids = [track.id for track in window.project.tracks]
    window.load_playlist_options(dict(name='완성 목록', tracks=ids, loops=1, fade_seconds=.1), '')
    window.start_playlist()
    settle()
    group, = window.project.playlist_groups
    created = group['created']
    first = window.project.path(group['outputs'][0]['path'])
    assert first.is_file() and first.with_suffix('.srt').is_file()
    window.playlist_order.setCurrentRow(0)
    window.remove_playlist()
    window.start_playlist()
    settle()
    assert len(group['outputs']) == 2 and group['created'] == created
    assert first.is_file() and group['outputs'][0]['path'] != group['outputs'][1]['path']
    window.refresh_playlist_groups()
    window.playlist_groups_table.selectRow(0)
    assert '제작 완료' in window.playlist_groups_table.item(0, 4).text()
    window.playlist_group_outputs.setCurrentRow(1)
    window.load_playlist_output_options()
    assert window.project.playlist['tracks'] == ids
    assert group['options']['tracks'] == [ids[1]]
    copied = window.save_playlist_group(new=True, name='원본 구성 복사')
    assert copied['options']['tracks'] == ids and not copied['outputs']
    assert Project.load(window.project.root).playlist_groups == window.project.playlist_groups
