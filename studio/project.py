from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import uuid
import copy
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

MEDIA_FOLDERS = ('wav_origin', 'wav_mastering', 'sub', 'short_img', 'ply_img', 'short_mov', 'ply_mov')


def safe_name(name: str) -> str:
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .')[:150] or 'untitled'
    if value.upper().split('.')[0] in {'CON', 'PRN', 'AUX', 'NUL', *[f'COM{i}' for i in range(10)], *[f'LPT{i}' for i in range(10)]}:
        value = '_' + value
    return value


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def unique_path(path: Path) -> Path:
    candidate, i = path, 2
    while candidate.exists():
        candidate = path.with_name(f'{path.stem} ({i}){path.suffix}')
        i += 1
    return candidate


@dataclass
class Cue:
    start: float
    end: float
    text: str
    review: bool = False


@dataclass
class Track:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    name: str = ''
    registered_at: str = ''
    audio: str = ''
    image: str = ''
    subtitle: str = ''
    cues: list[Cue] = field(default_factory=list)
    lyrics: str = ''
    preset: str = 'Universal'
    intensity: int = 50
    duration: float = 0
    master: str = ''
    use_master: bool = False
    show_subtitles: bool = True
    master_engine: str = 'basic'
    reference: str = ''
    reference_label: str = ''
    reference_preview: str = ''
    master_selection: str = 'Original'
    reference_results: dict[str, dict[str, str]] = field(default_factory=dict)
    cleanup_mode: str = 'off'
    eq_enabled: bool = False
    eq_gains: list[float] = field(default_factory=lambda: [0., 0., 0.])
    source_choice: str = 'original'
    source_cleanup_mode: str = 'gentle'
    source_audio: str = ''
    master_confirmed: bool = False
    delivery_mode: str = 'keep'
    master_started: bool = False
    fill_lyric_gaps: bool = True
    lyric_gap_seconds: float = 3.
    subtitle_confirmed: str = ''
    subtitle_output: str = ''
    subtitle_skipped: bool = False
    video_profiles: dict = field(default_factory=dict)
    confirmed_report: dict = field(default_factory=dict)
    draft_eq_enabled: bool | None = None
    draft_eq_gains: list[float] | None = None
    files: list[str] = field(default_factory=list)

    def __post_init__(self):
        self.video_profiles = {kind: (profile if isinstance(profile, VideoProfile) else
                                     VideoProfile(**{'settings_initialized': True, **profile}))
                               for kind, profile in self.video_profiles.items()}


@dataclass
class TitleSettings:
    text: str = ''
    font: str = '맑은 고딕'
    font_size_pt: float = 48.
    bold: bool = True
    color: str = '#FFFFFF'
    x: float = 50.
    y: float = 12.
    shadow_size: float = 2.
    shadow_color: str = '#000000'
    outline: float = 2.
    outline_color: str = '#101018'
    italic: bool = False
    band: bool = False                 # 글자 줄 음영(가로 띠)
    band_color: str = '#000000'
    band_opacity: float = .5


@dataclass
class VideoSettings:
    font: str = '맑은 고딕'
    font_size: float = 3.4  # percent of image height
    font_size_pt: float | None = None  # Explicit points; None preserves older layouts.
    color: str = '#FFFFFF'
    shadow_enabled: bool = True
    shadow_color: str = '#000000'
    shadow_size: float = 2.
    neighbor_color: str = '#9CA3AF'
    neighbor_size_offset: float = 3.  # points smaller, 96 dpi output convention
    neighbor_shadow_enabled: bool = True
    neighbor_shadow_color: str = '#000000'
    neighbor_shadow_size: float = 2.
    outline_color: str = '#101018'
    outline: float = 2.2
    bold: bool = True
    x: float = 50
    y: float = 79
    width: float = 80  # Legacy storage; captions always use the centered 80% safe area.
    scale_x: int = 100
    scale_y: int = 100
    lines: int = 2
    neighbors: str = 'current'
    visualizer: str = 'bars'
    visualizer_y: float = 91
    visualizer_color: str = '#A995FF'
    visualizer_thickness: float | None = None  # output pixels; None keeps legacy width
    visualizer_width: float = 70.  # percent of the output canvas, centered
    visualizer_bars: int = 48  # bar count for bars/columns (even, 8–64)
    visualizer_fill: float | None = None  # bar width as percent of its slot; None keeps legacy width
    visualizer_scale: str = 'db'  # 'auto': 40 Hz–16 kHz bands stretched per song and per bar
    visualizer_shadow_size: float = 0.  # output pixels, diagonal offset; zero disables
    visualizer_shadow_color: str = '#000000'
    title: TitleSettings = field(default_factory=TitleSettings)
    subtitle: TitleSettings = field(default_factory=lambda: TitleSettings(font_size_pt=24., y=19.))
    transition: str = 'fade'
    transition_seconds: float = 1.0
    fps: int = 30
    encoder: str = 'auto'
    canvas: str = 'image'

    def __post_init__(self):
        for key in ('title', 'subtitle'):
            if isinstance(getattr(self, key), dict):
                setattr(self, key, TitleSettings(**getattr(self, key)))


@dataclass
class VideoProfile:
    image: str = ''
    show_subtitles: bool = True
    settings: VideoSettings = field(default_factory=VideoSettings)
    confirmed: str = ''
    settings_initialized: bool = False
    preview_layout: bool = True
    confirmed_at: str = ''

    def __post_init__(self):
        if isinstance(self.settings, dict):
            self.settings = VideoSettings(**self.settings)


def ensure_profiles(track, legacy=None):
    for kind, canvas in (('shorts', '1080x1920'), ('playlist', '1920x1080')):
        if kind not in track.video_profiles:
            settings = copy.deepcopy(legacy) if legacy else VideoSettings(canvas=canvas)
            track.video_profiles[kind] = VideoProfile(track.image, track.show_subtitles, settings)
    return track.video_profiles


def track_files(track):
    """All managed files used by this song, including previous input choices."""
    paths = set(track.files)
    paths.update((track.audio, track.image, track.subtitle, track.master, track.reference,
                  track.reference_preview, track.source_audio, track.subtitle_output))
    paths.update(profile.image for profile in track.video_profiles.values())
    for entry in track.reference_results.values():
        paths.update(entry.get(key, '') for key in ('reference', 'preview', 'master'))
    return paths - {''}


def track_from_record(record, legacy=None):
    record = copy.deepcopy(record)
    record['cues'] = [Cue(**cue) for cue in record.get('cues', [])]
    track = Track(**record)
    ensure_profiles(track, legacy)
    if 'master_selection' not in record and track.master_engine == 'reference' and track.use_master:
        track.master_selection = track.reference_label or 'Original'
    if 'source_choice' not in record:
        track.source_choice = 'cleaned' if track.cleanup_mode != 'off' and track.master_selection != 'Original' else 'original'
        track.source_cleanup_mode = track.cleanup_mode if track.cleanup_mode != 'off' else 'gentle'
    if 'master_confirmed' not in record:
        track.master_confirmed = bool(track.master)
    if 'master_started' not in record:
        track.master_started = bool(track.master or track.master_confirmed or track.reference_results
                                    or track.source_choice == 'cleaned' or track.eq_enabled)
    if track.source_choice not in ('original', 'cleaned'):
        raise ValueError('지원하지 않는 마스터링 입력 음원입니다.')
    return track


class Project:
    """Portable folder: all referenced media live inside it. No source is moved."""
    def __init__(self, root: Path, name: str = '새 프로젝트', *, read_only=False):
        self.root = Path(root).resolve()
        self.name = name
        self.tracks: list[Track] = []
        self.archived_tracks: list[Track] = []
        self.deleted_track_ids: set[str] = set()
        self.video = VideoSettings()
        self.assets: dict[str, dict] = {}
        self.outputs: list[dict] = []
        self.playlist = {'tracks': [], 'loops': 1, 'fade_seconds': 1., 'name': '내 플레이리스트'}
        self.playlist_groups = []
        self.playlist_group_id = ''
        self.created = datetime.now().astimezone().isoformat()
        if not read_only:
            for folder in (*MEDIA_FOLDERS, 'cache', 'history'):
                (self.root / folder).mkdir(parents=True, exist_ok=True)

    @property
    def all_tracks(self):
        return self.tracks + self.archived_tracks

    def activate(self, track_id):
        track = next(t for t in self.all_tracks if t.id == track_id)
        if not any(t.id == track_id for t in self.tracks):
            self.archived_tracks[:] = [t for t in self.archived_tracks if t.id != track_id]
            self.tracks.append(track)
        return track

    def replace_active_tracks(self, tracks):
        incoming = list({t.id: t for t in tracks if t.id not in self.deleted_track_ids}.values())
        incoming_ids = {t.id for t in incoming}
        self.archived_tracks = [t for t in self.all_tracks if t.id not in incoming_ids]
        self.tracks = incoming

    @classmethod
    def create(cls, library: Path, name: str):
        project = cls(unique_path(Path(library) / safe_name(name)), name)
        project.save()
        return project

    def path(self, relative: str) -> Path:
        p = (self.root / relative).resolve()
        if not p.is_relative_to(self.root):
            raise ValueError('프로젝트 폴더 밖의 파일은 사용할 수 없습니다.')
        return p

    def relative(self, path: Path) -> str:
        return Path(path).resolve().relative_to(self.root).as_posix()

    def import_file(self, source: str | Path, *, folder=None) -> str:
        source = Path(source).resolve()
        if not source.is_file():
            raise FileNotFoundError(str(source))
        if folder is None:
            extension = source.suffix.lower()
            folder = ('sub' if extension in ('.srt', '.txt', '.ass', '.vtt') else
                      'short_img' if extension in ('.png', '.jpg', '.jpeg', '.webp', '.bmp') else
                      'wav_origin')
        if folder not in (*MEDIA_FOLDERS, 'cache/references'):
            raise ValueError('지원하지 않는 보관 폴더입니다.')
        digest = file_hash(source)
        for relative, meta in self.assets.items():
            if (Path(relative).parent.as_posix() == folder and meta['sha256'] == digest
                    and self.path(relative).is_file()):
                return relative
        (self.root/folder).mkdir(parents=True, exist_ok=True)
        target = unique_path(self.root / folder / safe_name(source.name))
        temp = target.with_name(target.name + '.copying')
        try:
            shutil.copy2(source, temp)
            if file_hash(temp) != digest:
                raise IOError('원본 복사 검증 실패')
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
        relative = self.relative(target)
        self.assets[relative] = {'sha256': digest, 'original_path': str(source), 'bytes': target.stat().st_size}
        self.assets[relative]['imported_at'] = datetime.now().astimezone().isoformat()
        return relative

    def save(self):
        for track in self.all_tracks:
            track.files = sorted(track_files(track))
        target = self.root / 'project.json'
        value = {'version': 1, 'name': self.name, 'created': self.created,
                 'updated': datetime.now().astimezone().isoformat(),
                 'tracks': [asdict(t) for t in self.tracks], 'video': asdict(self.video),
                 'assets': self.assets, 'outputs': self.outputs}
        value['archived_tracks'] = [asdict(t) for t in self.archived_tracks]
        value['deleted_track_ids'] = sorted(self.deleted_track_ids)
        value['playlist'] = self.playlist
        value['playlist_groups'] = self.playlist_groups
        value['playlist_group_id'] = self.playlist_group_id
        tmp = target.with_suffix('.tmp')
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
        if target.exists():
            shutil.copy2(target, self.root / 'history' / 'project.previous.json')
        os.replace(tmp, target)

    def snapshot(self, reason='edit'):
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        target = self.root / 'project.json'
        if target.exists():
            shutil.copy2(target, self.root / 'history' / f'{stamp}-{safe_name(reason)}.json')

    def reset_workspace(self):
        """Clear only the active list. Song records and media stay in the library."""
        self.save()
        self.snapshot('before-project-reset')
        self.replace_active_tracks([])
        self.save()

    @classmethod
    def load(cls, path: str | Path, *, read_only=False):
        path = Path(path)
        if path.is_dir():
            path /= 'project.json'
        value = json.loads(path.read_text(encoding='utf-8'))
        if value.get('version') != 1:
            raise ValueError('지원하지 않는 프로젝트 버전입니다.')
        project = cls(path.parent, value['name'], read_only=read_only)
        project.created = value.get('created', project.created)
        project.video = VideoSettings(**value.get('video', {}))
        project.assets = value.get('assets', {})
        project.outputs = value.get('outputs', [])
        project.playlist.update(value.get('playlist', {}))
        project.playlist_groups = value.get('playlist_groups', [])
        project.playlist_group_id = value.get('playlist_group_id', '')
        project.deleted_track_ids = set(value.get('deleted_track_ids', []))
        seen = set(project.deleted_track_ids)
        def collect(records, destination):
            for record in records:
                if record.get('id') in seen:
                    continue
                track = track_from_record(record, project.video)
                for relative in track_files(track):
                    project.path(relative)
                destination.append(track)
                seen.add(track.id)
        collect(value.get('tracks', []), project.tracks)
        collect(value.get('archived_tracks', []), project.archived_tracks)
        # Older resets removed songs from the editable list but kept snapshots.
        # Index those once; explicit deletion tombstones always take precedence.
        if 'archived_tracks' not in value:
            for snapshot in sorted((project.root/'history').glob('*.json'),
                                   key=lambda p: p.stat().st_mtime, reverse=True):
                try:
                    previous = json.loads(snapshot.read_text(encoding='utf-8'))
                    collect(previous.get('tracks', []), project.archived_tracks)
                except (OSError, ValueError, TypeError, KeyError):
                    continue
        if 'playlist_groups' not in value:
            from .playlist_groups import migrate_groups
            migrate_groups(project)
        return project

    def verify_assets(self) -> list[str]:
        issues = []
        for relative, meta in self.assets.items():
            path = self.path(relative)
            if not path.is_file():
                issues.append(f'없음: {relative}')
            elif file_hash(path) != meta['sha256']:
                issues.append(f'내용 변경: {relative}')
        return issues

    def record_output(self, path: Path, kind: str, settings: dict, *, replace=False):
        if replace:
            self.outputs[:] = [o for o in self.outputs if not
                               (o['path'] == self.relative(path) and o['kind'] == kind)]
        self.outputs.append({'path': self.relative(path), 'kind': kind,
                             'created': datetime.now().astimezone().isoformat(), 'settings': settings})
        self.save()
