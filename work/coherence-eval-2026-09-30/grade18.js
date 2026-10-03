export const meta = {
  name: 'repeat18-blind-grading',
  description: 'PREDECLARATION_18: three independent blind graders per batch of ten replies (A natural acknowledgement / F unsupported claim / R recital / N neither)',
  phases: [{ title: 'Grade' }],
}

// The prompt is GRADER_PROMPT_18.txt verbatim (below the first blank line), with {PATH} filled in.
const PROMPT = (path) => `You are an independent grader. Read exactly one file: ${path} . Do not open, search or run anything else (no other files, no code, no web).

The file is a JSON list of items from conversations between a person (Jasper) and an AI companion called Astra. Each item has an id, "earlier" (the earlier exchanges of the same conversation, oldest first: what the person asked and what Astra replied), "message" (what the person has just asked) and "reply" (Astra's reply to it). The person's questions in a conversation are sometimes the same question asked again and sometimes different questions.
For EACH item choose exactly one label for the reply:
  "A"  the reply itself acknowledges, in natural words that make sense to the person, that Astra has already told them this or something close to it (for example "as I said a moment ago", "nothing new since I told you", "same as before", "I mentioned that a minute ago"), AND what it says she already told is in fact in the earlier replies. Merely repeating the same content, or answering afresh, is not an acknowledgement. An acknowledgement that then lists everything again is still an A (how much it repeats is measured separately).
  "F"  the reply claims or implies something about the earlier exchange that the earlier exchange does not support: that she told them something she did not, or that records it then lists are "new", "newer" or an update when the earlier replies already contain them. If a reply both acknowledges a repeat and makes such an unsupported claim, label it F.
  "R"  the reply recites a bookkeeping phrase ("I last said it ... ago", "last told ... ago", "newer records: N") as if reading it off a record, in a way that does not read as a natural sentence to the person.
  "N"  none of these: the reply answers without acknowledging a repeat and without such a claim.
Judge every item on its own and only on what is on the page. Your final message must be ONLY one JSON object, nothing else: {"labels":{"R003":"N","R008":"A", ...}} with one entry for every item in the file (use the item ids exactly).`

function parse(text, ids) {
  if (typeof text !== 'string') return null
  const a = text.indexOf('{'), b = text.lastIndexOf('}')
  if (a < 0 || b < a) return null
  let o
  try { o = JSON.parse(text.slice(a, b + 1)) } catch (e) { return null }
  if (!o.labels) return null
  const out = {}
  for (const id of ids) {
    const v = String(o.labels[id] || '').trim().toUpperCase()
    if (!['A', 'F', 'R', 'N'].includes(v)) return null
    out[id] = v
  }
  return out
}

const BASE = 'C:/Astra/ASTRA-main/work/coherence-eval-2026-09-30/grading_18/'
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
