// node tests/js/playlist_math.test.mjs — 여러 곡 합치기 총 길이(서버와 같은 규칙: 전환 = 페이드×2)
import assert from 'node:assert/strict';
import {playlistTotal, playlistStarts, longTime, fadeOf} from '../../webstudio/static/playlist-math.js';
assert.equal(playlistTotal([], 1, 1), 0);
assert.equal(playlistTotal([100], 1, 1), 100);                       // 한 곡: 전환 없음
assert.equal(playlistTotal([100, 200], 1, 1), 300 + 2);              // 전환 1개 × 2초
assert.equal(playlistTotal([100, 200], 2, 1), 600 + 2 * 3);          // 반복 2번: 곡 4개, 전환 3개
assert.equal(playlistTotal([100, 200], 1, 0), 300);                  // 페이드 0: 전환 없음
assert.equal(fadeOf(0.51), 15 / 30);                                  // 30fps 프레임으로 반올림
assert.deepEqual(playlistStarts([100, 200, 50], 1), [0, 102, 304]);
assert.equal(longTime(3723), '1:02:03'); assert.equal(longTime(125), '2:05');
console.log('playlist_math ok');
