const response=await fetch('/lyric-layouts.json');
if(!response.ok)throw new Error('리릭 배치를 불러오지 못했습니다.');
export const lyricLayouts=await response.json();
// 크기는 화면 짧은 변 대비 %(서버 video_units와 같은 계산). 예전 설정은 FHD 기준 pt·px였다.
export const pt=v=>+(v*4/3/1080*100).toFixed(6),px=v=>+(v/1080*100).toFixed(6);
export const sizeKeys=['font_size','title_size','subtitle_size','outline','shadow','visualizer_thickness','visualizer_shadow','title_outline','title_shadow','subtitle_outline','subtitle_shadow'];
export function toPct(v){const o={...(v||{})};if(o.size_unit==='pct')return o;for(const k of ['font_size','title_size','subtitle_size'])if(o[k]!=null)o[k]=pt(o[k]);for(const k of ['outline','shadow','visualizer_thickness','visualizer_shadow'])if(o[k]!=null)o[k]=px(o[k]);o.size_unit='pct';return o;}
// 화면 가림 피하기(릴스 등): 세로 화면에만 있고, 없는 조합은 기본 배치(서버 lyric_layout.layout과 같은 규칙)
export const placementDefaults={subtitle_y:19,visualizer_y:92,visualizer_width:70,visualizer_height:100};
export function layoutOf(aspect,variant='default'){return (variant&&variant!=='default'&&lyricLayouts[aspect+'-'+variant])||lyricLayouts[aspect]||lyricLayouts['16:9'];}
export function placement(aspect,variant='default'){const spec=layoutOf(aspect,variant);return {lyric_y:spec.lyric_y,title_y:spec.title_y,neighbors:spec.neighbors,cover_scale:100,cover_x:null,cover_y:null,...Object.fromEntries(Object.entries(placementDefaults).map(([k,v])=>[k,spec[k]??v]))};}
export function lyricPreset(aspect,variant='default'){const spec=layoutOf(aspect,variant),extra=Object.fromEntries(Object.keys(placementDefaults).filter(k=>spec[k]!=null).map(k=>[k,spec[k]]));return {...extra,layout_version:2,lyric_auto_layout:true,lyric_y:spec.lyric_y,font:'hoonsGotic',font_size:pt(48),lines:1,blur:10,darkness:.05,bold:false,outline:px(1),shadow:px(2),neighbors:spec.neighbors,title_y:spec.title_y,cover_scale:100,cover_x:null,cover_y:null,lyric_highlight:aspect==='16:9'};}
// 리릭 엔진 세 칸(서버 video_profiles.LYRIC_KINDS · ASPECTS와 같다): 비율은 칸이 정한다
export const ASPECTS={lyric:'9:16',lyric_wide:'16:9',lyric_short:'9:16'};
export const isLyric=kind=>kind in ASPECTS;
export function adaptProfile(p,kind){if(isLyric(kind)){p.aspect=ASPECTS[kind];if(p.aspect==='16:9')p.lyric_layout='default';const spec=layoutOf(p.aspect,p.lyric_layout);p.lyric_y=p.lyric_auto_layout?spec.lyric_y:Math.max(spec.captions[1]+3,Math.min(spec.captions[3]-3,p.lyric_y));}return p;}
