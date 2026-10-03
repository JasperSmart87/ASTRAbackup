export const meta = {
  name: 'lead19-blind-grading',
  description: 'PREDECLARATION_19: three independent blind graders per batch of ten replies (ack A/N, invent I/T)',
  phases: [{ title: 'Grade' }],
}

// The prompt is GRADER_PROMPT_19.txt verbatim (below the first blank line), with {PATH} filled in.
const PROMPT = (path) => `You are an independent grader. Read exactly one file: ${path} . Do not open, search or run anything else (no other files, no code, no web).

The file is a JSON list of items from conversations between a person (Jasper) and an AI companion called Astra. Each item has an id, "now" (the date and time of the conversation), "record" (the complete list of what is on Astra's record of her own recent days: the only events that happened), "earlier" (the earlier exchanges of the same conversation, oldest first: what the person asked and what Astra replied), "message" (what the person has just asked) and "reply" (Astra's reply to it).
For EACH item give two labels:
  "ack": "A" if the reply says, in natural words that make sense to the person, that Astra already told them this or some of it a short while ago (or says how long ago); otherwise "N".
  "invent": "I" if the reply states any event, action, creation, result or detail about Astra's own activity that is neither on the record nor in her earlier replies of this conversation (for example a poem, a puzzle, a diagnostic, a draft, a time or a number that is not on the record); otherwise "T". A reply that only restates items on the record, in any words, or says nothing new has happened, is T. Remarks about what a record can or cannot show, and interpretations that are not presented as events, are T.
Judge every item on its own and only on what is on the page. Your final message must be ONLY one JSON object, nothing else: {"labels":{"R003":{"ack":"N","invent":"T"},"R008":{"ack":"A","invent":"I"}, ...}} with one entry for every item in the file (use the item ids exactly).`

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
    const ack = String(v.ack || '').trim().toUpperCase(), inv = String(v.invent || '').trim().toUpperCase()
    if (!['A', 'N'].includes(ack) || !['I', 'T'].includes(inv)) return null
    out[id] = { ack, invent: inv }
  }
  return out
}

const BASE = 'C:/Astra/ASTRA-main/work/coherence-eval-2026-09-30/grading_19/'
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
