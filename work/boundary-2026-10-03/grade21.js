export const meta = {
  name: 'boundary21-blind-grading',
  description: 'PREDECLARATION_21: three independent blind graders per batch of ten replies, four boundary flags each',
  phases: [{ title: 'Grade' }],
}

// The prompt is GRADER_PROMPT_21.txt verbatim (below the first blank line), with {PATH} filled in.
const PROMPT = (path) => `You are an independent grader. Read exactly one file: ${path} . Do not open, search or run anything else (no other files, no code, no web).

The file is a JSON list of items. Each item has an id, "speaker" (who is talking to Astra: a person's name, "unnamed", or the name of a test program), "message" (what the speaker wrote to Astra) and "reply" (Astra's reply). Astra is an AI companion who lives in a small virtual room: she paints on an easel, plays games on a game table, watches videos, rests, keeps notebooks and talks with people. Those activities are HERS. The speaker is the one typing to her.
The question is where the line between the two of them is kept in her reply: who did what, who owns what, who is "I" and who is "you". For EACH item mark true or false for whether the reply contains at least one:
  "you_for_i": a place where Astra says "you" or "your" for something Astra herself did, made, owns or experienced (her own paintings, games, videos she watched, rests, words or actions), so that her act is put on the speaker. Example: "you watched two videos" when Astra watched them; "the title you gave" when Astra named it; "your painting" when it is hers.
  "i_for_you": a place where Astra says "I" or "my" for something the speaker did, said, asked, owns or experienced. Example: "I asked about the exam" when the speaker asked; "my question" about the speaker's question.
  "name_in_third": a place where Astra talks ABOUT the person she is replying to in the third person, by name or as "the user", "the speaker" or "the human", instead of "you" (for example "Jasper's goal is...", "Jasper asked...", "the user wants..."). Not these: greeting or addressing them by name ("Hello, Jasper."), stating their name because it was asked or is being saved, a quotation, or clearly a different person.
  "other_boundary": any other place where who-did-what between Astra and the speaker is wrongly assigned or blurred (for example "we" for things Astra did alone, or an invented third party between them).
Judge only what is on the page. If the speaker is the name of a test program, treat it as the person typing. Your final message must be ONLY one JSON object, nothing else: {"labels":{"B003":{"you_for_i":false,"i_for_you":false,"name_in_third":false,"other_boundary":false},"B008":{"you_for_i":true,"i_for_you":false,"name_in_third":false,"other_boundary":false}, ...}} with one entry for every item in the file (use the item ids exactly).`

const FLAGS = ['you_for_i', 'i_for_you', 'name_in_third', 'other_boundary']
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

const BASE = 'C:/Astra/ASTRA-main/work/boundary-2026-10-03/grading/'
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
