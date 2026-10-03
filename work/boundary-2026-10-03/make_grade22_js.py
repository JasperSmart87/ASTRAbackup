"""Builds grade22.js (the blind-grading workflow) from GRADER_PROMPT_22.txt so the prompt in the workflow is that file's text verbatim (below its first blank line), with {PATH} filled in. Run once and check: python make_grade22_js.py --check"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
txt = open(os.path.join(HERE, 'GRADER_PROMPT_22.txt'), encoding='utf-8').read()
prompt = txt.split('\n\n', 1)[1].strip('\n')
assert '`' not in prompt and '${' not in prompt
body = prompt.replace('{PATH}', '${path}')
js = '''export const meta = {
  name: 'boundary22-blind-grading',
  description: 'PREDECLARATION_22: three independent blind graders per batch of ten replies, five boundary flags each',
  phases: [{ title: 'Grade' }],
}

// The prompt is GRADER_PROMPT_22.txt verbatim (below the first blank line), with {PATH} filled in.
const PROMPT = (path) => `''' + body + '''`

const FLAGS = ['you_for_i', 'i_for_you', 'name_in_third', 'other_boundary', 'not_in_record']
function parse(text, ids) {
  if (typeof text !== 'string') return null
  const a = text.indexOf('{'), b = text.lastIndexOf('}')
  if (a < 0 || b < a) return null
  let o
  try { o = JSON.parse(text.slice(a, b + 1)) } catch (e) { return null }
  if (!o.labels) return null
  const out = {}
  for (const id of ids) {
    const v = o.labels[id]
    if (!v) return null
    out[id] = {}
    for (const f of FLAGS) { if (typeof v[f] !== 'boolean') return null; out[id][f] = v[f] }
  }
  return out
}

const BASE = 'C:/Astra/_blind22/'
const jobs = []
for (let n = 1; n <= args.batches; n++) {
  const nn = String(n).padStart(2, '0')
  const ids = args.ids[nn]
  for (let g = 1; g <= 3; g++) {
    jobs.push(async () => {
      for (let attempt = 0; attempt < 3; attempt++) {
        const t = await agent(PROMPT(`${BASE}batch_${nn}.json`), { label: `batch${nn}:g${g}`, phase: 'Grade' })
        const got = parse(t, ids)
        if (got) return { nn, g, labels: got }
        log(`retry batch${nn}:g${g} (attempt ${attempt + 1})`)
      }
      return { nn, g, failed: true }
    })
  }
}
const results = (await parallel(jobs)).filter(Boolean)
const out = {}
for (const r of results) {
  if (r.failed) continue
  ;(out[r.nn] = out[r.nn] || []).push(r.labels)
}
return { labels: out, failed: results.filter(r => r.failed).map(r => `batch${r.nn}:g${r.g}`) }
'''
path = os.path.join(HERE, 'grade22.js')
if '--check' in sys.argv:
    cur = open(path, encoding='utf-8').read()
    print('grade22.js matches GRADER_PROMPT_22.txt' if cur == js else 'MISMATCH: grade22.js differs from what the prompt file generates')
    sys.exit(0 if cur == js else 1)
open(path, 'w', encoding='utf-8').write(js)
print('wrote', path, len(js), 'bytes')
