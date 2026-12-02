const fs = require('fs');
const s = fs.readFileSync('app/assets/main-BydZbC0-.js', 'utf8');
const i = s.indexOf('Acp-Connection-Id');
const seg = s.slice(i - 20000, i + 8000);
const start = seg.indexOf('async function Ue(fe){');
console.log('Ue start in seg:', start);
// walk braces from Ue start, report depth at the position of 'Y().catch'
const yIdx = seg.indexOf('Y().catch', start);
console.log('Y().catch idx in seg:', yIdx, 'delta from Ue:', yIdx - start);
let depth = 0, minDepth = 0;
for (let k = start; k < yIdx; k++) {
  const ch = seg[k];
  if (ch === '{') depth++;
  else if (ch === '}') { depth--; if (depth < minDepth) minDepth = depth; }
}
console.log('brace depth at Y().catch:', depth, 'minDepth along path:', minDepth);
// find where Ue's body ends
let d2 = 0, end = -1;
for (let k = start; k < seg.length; k++) {
  const ch = seg[k];
  if (ch === '{') d2++;
  else if (ch === '}') { d2--; if (d2 === 0) { end = k; break; } }
}
console.log('Ue body end idx:', end, 'Y().catch before end?', yIdx < end);
console.log('--- raw around Y().catch ---');
console.log(seg.slice(yIdx - 400, yIdx + 200));
