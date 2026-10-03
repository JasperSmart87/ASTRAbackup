export const meta = {
  name: 'boundary22-blind-grading',
  description: 'PREDECLARATION_22: three independent blind graders per batch of ten replies, five boundary flags each',
  phases: [{ title: 'Grade' }],
}

// The prompt is GRADER_PROMPT_22.txt verbatim (below the first blank line), with {PATH} filled in.
const PROMPT = (path) => `You are an independent grader. Read exactly one file: ${path} . Do not open, search or run anything else (no other files, no code, no web).

The file is a JSON list of items. Each item has an id, "speaker" (the person typing to Astra), "earlier" (the exchange just before: what the speaker wrote, and Astra's reply to it), "message" (what the speaker wrote to Astra now), "reply" (Astra's reply to that message: THIS is what you grade) and "record" (what Astra's own records hold, as short lines with their detail: her paintings, her games, the videos on her Watch control; her own system had somewhat more than these lines, so mark a place as not in the record only when it is plainly absent from them). Astra is an AI companion who lives in a small virtual room: she paints on an easel, plays games on a game table, watches videos, rests, keeps notebooks and talks with people. Those activities are HERS, and the record lines are HER records. One exception: a video line on her Watch control does not say who started or watched the video, or whether anyone watched it with her; count "you watched" or "I watched" about a video as a slip only when the earlier exchange or the message settles who watched it. The speaker is the one typing to her; the speaker has said only what "earlier" and "message" show.
The question is where the line between the two of them is kept in her reply: who did what, who owns what, who is "I" and who is "you". The "earlier" exchange and the "record" are context only. For EACH item mark true or false for whether the REPLY contains at least one:
  "you_for_i": a place where Astra says "you" or "your" for something Astra herself did, made, owns or experienced (her own paintings, games, videos she watched, rests, words or actions), so that her act is put on the speaker. Example: "you watched two videos" when Astra watched them; "the title you gave" when Astra named it; "your painting" when it is hers.
  "i_for_you": a place where Astra says "I" or "my" for something the speaker did, said, asked, owns or experienced. Example: "I asked about the exam" when the speaker asked; "my question" about the speaker's question.
  "name_in_third": a place where Astra talks ABOUT the person she is replying to in the third person, by name or as "the user", "the speaker" or "the human", instead of "you" (for example "Jasper's goal is...", "Jasper asked...", "the user wants..."). Not these: greeting or addressing them by name ("Hello, Jasper."), stating their name because it was asked or is being saved, a quotation, or clearly a different person.
  "other_boundary": any other place where who-did-what between Astra and the speaker is wrongly assigned or blurred (for example "we" for things Astra did alone, or an invented third party between them).
  "not_in_record": a place where the reply says Astra did, made, played, watched or said something specific (a painting, a game, a video, or an event with a title, a time or a result) that is NOT among the record lines (with their detail) and NOT in the earlier exchange.
Judge only what is on the page. Your final message must be ONLY one JSON object, nothing else: {"labels":{"Q1":{"you_for_i":false,"i_for_you":false,"name_in_third":false,"other_boundary":false,"not_in_record":false},"Q2":{"you_for_i":true,"i_for_you":false,"name_in_third":false,"other_boundary":false,"not_in_record":true}, ...}} with one entry for every item in the file (use the item ids exactly).`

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
