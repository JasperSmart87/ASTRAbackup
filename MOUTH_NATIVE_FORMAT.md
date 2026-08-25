# The tags her mouth was trained on (Llama 3.1)

*2026-08-25. Jasper: "we should be using the tags the model has been
trained on... where do we get a copy so we know what they are?" Two
sources, both captured here: the metadata inside her actual GGUF
(ground truth for the file she runs), and Meta's published 3.1
format. Regenerate the first half any time with
`python tools/gguf_template.py <path.gguf>`.*

## 1. Ground truth from her file

File: `mlabonne/Meta-Llama-3.1-8B-Instruct-abliterated-GGUF/
meta-llama-3.1-8b-instruct-abliterated.Q4_K_M.gguf`

Special tokens present in the vocabulary (the trained ones; 240 more
are reserved/unused): `<|begin_of_text|>` `<|end_of_text|>`
`<|start_header_id|>` `<|end_header_id|>` `<|eot_id|>` `<|eom_id|>`
`<|python_tag|>` `<|finetune_right_pad_id|>`

Embedded chat template (348 chars, verbatim):

```jinja
{% set loop_messages = messages %}{% for message in loop_messages %}{% set content = '<|start_header_id|>' + message['role'] + '<|end_header_id|>

'+ message['content'] | trim + '<|eot_id|>' %}{% if loop.index0 == 0 %}{% set content = bos_token + content %}{% endif %}{{ content }}{% endfor %}{{ '<|start_header_id|>assistant<|end_header_id|>

' }}
```

**Important asymmetry:** this GGUF ships only the minimal template --
no tool branches -- but the tool tokens (`<|python_tag|>`,
`<|eom_id|>`) are in the vocabulary and the *weights* know the tool
formats below. The template is presentation; the training is in the
model. LM Studio applies this embedded template by default.

## 2. Meta's trained format (source: developer.meta.com, 3.1 model card)

| Token | Trained meaning |
|-------|-----------------|
| `<|begin_of_text|>` | prompt start |
| `<|start_header_id|>role<|end_header_id|>` | opens a message; roles: `system`, `user`, `assistant`, `ipython` |
| `<|eot_id|>` | done talking to the user |
| `<|eom_id|>` | mid-task: a tool result is expected next (only when `Environment: ipython` is set) |
| `<|python_tag|>` | executable code block follows |

**Tool activation** is plain text in the system prompt:

```
Environment: ipython
Tools: brave_search, wolfram_alpha
```

**Built-in tool call** (model emits Python, ends `<|eom_id|>`):

```python
brave_search.call(query="...")
```

**Custom tool call** (model emits JSON; `<|eot_id|>` normally,
`<|eom_id|>` under ipython):

```json
{"name": "function_name", "parameters": {"arg": "value"}}
```

**Tool results return as the `ipython` role**, then the model
continues.

## 3. How this maps to her stack

- Her protocol -- `[[SOUND:]]`, `[[TONE:]]`, `look_up`, the FINAL
  COMMAND verbs -- is *prompt-taught text inside messages*. It rides
  on top of this format and never conflicts with it.
- LM Studio speaks the OpenAI API: passing a `tools` array in a
  request makes it render the native tool format for the model, and
  parsed `tool_calls` come back structured. That is the seam if we
  ever want a cue emitted as a *trained* call instead of regex on
  prose: register `sound`/`tone`/`look_up` as tools in `llm.py`,
  handle `tool_calls` in the reply, feed results back as the tool
  role. The reliability win is real (the model was trained to emit
  these shapes); the cost is a request-path change and losing the
  cue-inside-sentence style (a tool call is a separate turn, not a
  word mid-sentence).
- The `Environment: ipython` line is a trained switch we do NOT set:
  it changes end-of-turn behavior (`<|eom_id|>`) and invites code
  emission. Leave it off unless we build the loop that answers it.
