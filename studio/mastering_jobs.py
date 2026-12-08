"""One complete mastering transaction; batch stop is checked between songs."""
import copy

from .finishing import prepare_cleanup
from .reference import prepare_reference
from .confirmation import confirm_wav


def prepare_default_master(project, track, reference, *, progress, message, cancel):
    result = copy.deepcopy(track)
    result.master_engine = 'reference'
    result.master_selection = result.reference_label = 'Universal'
    result.reference = reference
    result.source_choice = 'cleaned'
    result.source_cleanup_mode = result.cleanup_mode = 'gentle'
    result.eq_enabled = result.draft_eq_enabled = False
    result.eq_gains = result.draft_eq_gains = [0., 0., 0.]
    message('노이즈 약하게 · 권장')
    source, cleanup = prepare_cleanup(project.path(track.audio), 'gentle', project.root/'cache',
        progress=lambda p: progress(p*.3), cancel=cancel)
    result.source_audio = project.relative(source)
    message('Universal 마스터링')
    mastered, report = prepare_reference(source, project.path(reference), project.root/'cache',
        progress=lambda p: progress(.3+p*.55), cancel=cancel)
    report = dict(report, cleanup=cleanup, eq_gains_db=[0., 0., 0.])
    result.reference_results['Universal'] = {'reference': reference, 'preview': project.relative(mastered)}
    message('WAV 저장 · 음원 확정')
    path, report, reused = confirm_wav(project, result, mastered, report,
        progress=lambda p: progress(.85+p*.15), cancel=cancel)
    return result, path, report, reused
