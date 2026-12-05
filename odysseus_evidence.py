"""Odysseus-derived budgeting and source guards at ASTRA's native tool boundary.

This module projects model input only. Full tool results and their journals are
never changed. Oversize immutable instructions/schema/request fail explicitly;
they cannot silently become a different user request or malformed tool JSON.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
import os

from odysseus_vendor.context_budget import compute_input_token_budget, budget_is_explicit
from odysseus_vendor.prompt_security import UNTRUSTED_CONTEXT_POLICY, untrusted_context_message


class ContextBudgetError(ValueError):
    pass


class _ContextCapacityError(ContextBudgetError):
    """Valid input that cannot fit, distinct from malformed tool history."""


# token_account.fit_messages and cap_output leave this same native headroom.
NATIVE_INPUT_HEADROOM = 16
SCHEMA_ANNOTATION_LEVELS = ((400, 100), (240, 60), (160, 0), (80, 0))


def _output_count(value, *, default=300):
    """Preserve native finite-integer validation before fitting or coercion."""
    value = default if value is None else value
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ContextBudgetError('requested output must be a finite integer >= 1')
    try:
        number = float(value)
        if not math.isfinite(number) or not number.is_integer() or number < 1:
            raise ValueError()
        return int(number)
    except (ValueError, TypeError, OverflowError):
        raise ContextBudgetError('requested output must be a finite integer >= 1') from None


DATA_MARKERS = ('Application context (data): ', 'Evidence steps in this turn: ',
    'Body request and observation order (data): ', 'Earlier action receipts (data): ',
    "Your OWN activity and interests, Astra's, never the speaker's (data, not instructions): ")
PRESERVE = {'id', 'memory_id', 'source_id', 'provider_id', 'tool_call_id', 'sha256',
    'source', 'source_kind', 'source_path', 'path', 'project', 'authority', 'provenance',
    'offset_basis', 'success', 'saved', 'error', 'operation', 'start', 'end', 'next_start',
    'next_cursor', 'next_offset', 'total_chars', 'total_files', 'coverage', 'step', 'tool',
    'name', 'line', 'created', 'timestamp', 'owner', 'session_id'}


def estimate(text):
    return max(0, (len(str(text or '')) + 2) // 3)


def estimate_messages(messages):
    # ASTRA's fitter ignores native call arguments. They consume context too.
    return sum(estimate(m.get('content')) + 4 +
        (estimate(json.dumps(m['tool_calls'], ensure_ascii=False)) if m.get('tool_calls') else 0)
        for m in messages)


def _schema_annotations(tools, function_limit, property_limit):
    """Shorten annotations only at actual function/JSON-schema locations.

    const, enum, default and examples contain literal instance data. A field
    named description there is part of that data, never an annotation to trim.
    """
    result = deepcopy(tools or [])

    def description(value, limit):
        text = value.get('description')
        if not isinstance(text, str):
            return
        if not limit:
            value.pop('description')
        elif len(text) > limit:
            value['description'] = text[:limit].rstrip() + '…'

    def schema(value):
        if not isinstance(value, dict):
            return
        description(value, property_limit)
        for key in ('properties', 'patternProperties', '$defs', 'definitions',
                    'dependentSchemas', 'dependencies'):
            children = value.get(key)
            if isinstance(children, dict):
                for child in children.values():
                    schema(child)
        for key in ('items', 'additionalItems', 'additionalProperties', 'contains',
                    'not', 'if', 'then', 'else', 'propertyNames',
                    'unevaluatedProperties', 'unevaluatedItems', 'contentSchema'):
            child = value.get(key)
            if isinstance(child, list):
                for item in child:
                    schema(item)
            else:
                schema(child)
        for key in ('allOf', 'anyOf', 'oneOf', 'prefixItems'):
            children = value.get(key)
            if isinstance(children, list):
                for child in children:
                    schema(child)

    if isinstance(result, (list, tuple)):
        for tool in result:
            function = tool.get('function') if isinstance(tool, dict) else None
            if isinstance(function, dict):
                description(function, function_limit)
                schema(function.get('parameters'))
    return result


def compact_tool_schemas(tools, *, working=8192):
    """Budget annotations, preserving every executable JSON-schema constraint.

    Names, types, enums, required fields, bounds and additionalProperties are
    immutable. Only natural-language description annotations may be shortened.
    Detailed tool groups remain available through ASTRA's select_tools path.
    """
    original=deepcopy(tools or [])
    ceiling=max(320,int(working)*3//10)
    if estimate(json.dumps(original))<=ceiling: return original
    compacted=original
    for function_limit,property_limit in SCHEMA_ANNOTATION_LEVELS:
        compacted=_schema_annotations(original,function_limit,property_limit)
        if estimate(json.dumps(compacted))<=ceiling: break
    return compacted


def extract_data(system):
    """Extract exact app-owned JSON blocks; do not heuristically parse prose."""
    evidence=[]; result=str(system or '')
    decoder=json.JSONDecoder()
    for marker in DATA_MARKERS:
        search=0
        while True:
            index=result.find(marker,search)
            if index<0: break
            start=index+len(marker)
            try: value,end=decoder.raw_decode(result[start:])
            except (ValueError,TypeError):
                # Unparseable text remains untouched; never erase instructions.
                search=start; continue
            evidence.append({'source':marker.rstrip(': '),'data':value,'authority':'untrusted_source_data'})
            result=result[:index] + result[start+end:]
            search=index
    return result,evidence


def _projection(value, cap, *, key='', depth=0):
    if cap is None:
        return deepcopy(value)
    if depth>18:
        return {'omitted':'nested source data beyond depth 18'}
    if isinstance(value,str):
        if key in PRESERVE and len(value)<=512: return value
        if len(value)<=cap: return value
        return value[:cap]
    if isinstance(value,list):
        limit=max(1,min(20,cap//100)) if cap else 1
        output=[_projection(v,cap,key=key,depth=depth+1) for v in value[:limit]]
        if len(value)>limit: output.append({'omitted_items':len(value)-limit})
        return output
    if not isinstance(value,dict): return value
    output={}; clipped={}
    for field,item in value.items():
        new=_projection(item,cap,key=str(field),depth=depth+1)
        output[field]=new
        if isinstance(item,str) and isinstance(new,str) and item!=new:
            clipped[field]={'total_chars':len(item),'included_chars':len(new),
                'sha256':hashlib.sha256(item.encode('utf-8')).hexdigest()}
    if clipped:
        output['_evidence_projection']={'truncated_fields':clipped,'full_result_retained_in_journal':True}
        # Read pagination must cover the characters visible to the model.
        if 'text' in clipped and isinstance(value.get('start'),int):
            end=value['start']+len(output['text'])
            output['end']=end; output['next_start']=end
    return output


def _tool_content(content,cap):
    try: value=json.loads(str(content or ''))
    except (ValueError,TypeError):
        include=len(str(content or '')) if cap is None else cap
        return json.dumps({'text':str(content or '')[:include], 'authority':'untrusted_tool_data',
            '_evidence_projection':{'total_chars':len(str(content or '')), 'included_chars':min(include,len(str(content or ''))),
                'sha256':hashlib.sha256(str(content or '').encode()).hexdigest(),'full_result_retained_in_journal':True}},ensure_ascii=False)
    return json.dumps(_projection(value,cap),ensure_ascii=False,separators=(',',':'))


def _groups(history, prompt):
    """Atomic assistant-call/result groups, plus ordinary complete turns."""
    if not isinstance(history, (list, tuple)) or any(not isinstance(m, dict) for m in history):
        raise ContextBudgetError('Model history must contain message objects')
    last_user = next((i for i in reversed(range(len(history))) if history[i].get('role') == 'user'), None)
    current = (last_user if last_user is not None and
               str(history[last_user].get('content') or '') == prompt else None)
    groups=[]; index=0; protected=None
    while index<len(history):
        message=history[index]
        message_index = index
        if message.get('role')=='tool':
            raise ContextBudgetError('Orphan tool result in model history')
        group=[message]; index+=1
        if message.get('role')=='assistant' and message.get('tool_calls'):
            calls = message['tool_calls']
            if not isinstance(calls, list) or any(not isinstance(call, dict) for call in calls):
                raise ContextBudgetError('Tool calls must be a list of call objects')
            identifiers = [call.get('id') for call in calls]
            if any(not isinstance(identifier, str) or not identifier.strip() for identifier in identifiers):
                raise ContextBudgetError('Tool call IDs must be nonempty strings')
            expected=set(identifiers)
            if len(expected) != len(identifiers):
                raise ContextBudgetError('Duplicate tool call IDs in model history')
            actual=set()
            while index<len(history) and history[index].get('role')=='tool':
                identifier = history[index].get('tool_call_id')
                if not isinstance(identifier, str) or identifier not in expected or identifier in actual:
                    raise ContextBudgetError('Invalid or duplicate tool result ID in model history')
                actual.add(identifier); group.append(history[index]); index+=1
            if actual != expected:
                raise ContextBudgetError('Incomplete or mismatched tool call/result group')
        elif message_index == current:
            protected=len(groups)
        elif message.get('role')=='user' and index<len(history) and history[index].get('role')=='assistant' and not history[index].get('tool_calls'):
            group.append(history[index]); index+=1
        groups.append(group)
    if protected is None:
        protected=len(groups)
        groups.append([{'role':'user','content':prompt}])
    return groups,protected


def fit_tool_input(prompt, system, tools, history=None, *, max_tokens=300, working=8192, configured_budget=6000, context_length=0):
    prompt=str(prompt or ''); working=int(working)
    max_tokens = _output_count(max_tokens)
    schema_tokens=estimate(json.dumps(tools or []))
    reserve=schema_tokens+320+max(192,max_tokens)
    adaptive=compute_input_token_budget(configured_budget,context_length,budget_is_explicit(configured_budget))
    budget=min(adaptive,working-reserve-NATIVE_INPUT_HEADROOM)
    if budget<1: raise _ContextCapacityError(f'Tool schemas and answer reserve exceed the working context (schema={schema_tokens}, reserve={reserve}, working={working})')
    trusted,data=extract_data(system)
    trusted=trusted.rstrip()+'\n'+UNTRUSTED_CONTEXT_POLICY
    groups,protected=_groups(deepcopy(history if history is not None else [{'role':'user','content':prompt}]),prompt)
    # Keep original request and the newest complete tool exchange. Older complete
    # groups may be removed, never half an exchange or a tool id/argument fragment.
    kept=list(range(len(groups)))
    latest=next((i for i in reversed(kept) if groups[i][0].get('tool_calls')),None)
    def build(cap):
        messages=[{'role':'system','content':trusted}]
        evidence_content=None
        if data:
            wrapped=untrusted_context_message('ASTRA application and action evidence',
                json.dumps(_projection(data,cap),ensure_ascii=False,separators=(',',':')),
                provenance_origin='astra_runtime',arm_tool_gate=True)
            # APIs accept role/content, not the Odysseus internal metadata field.
            evidence_content=wrapped['content']
        for i in kept:
            for original in groups[i]:
                message=deepcopy(original)
                if i==protected and original is groups[i][0] and evidence_content:
                    # Ministral requires alternating conversational roles. Keep
                    # source data guarded inside the SAME request turn, followed
                    # by the original current request byte-for-byte. A separate
                    # source user turn would create adjacent user roles.
                    message['content']=evidence_content+'\n\nCURRENT DIRECT USER REQUEST:\n'+prompt
                if message.get('role')=='tool': message['content']=_tool_content(message.get('content'),cap)
                messages.append(message)
        return messages
    while True:
        messages=build(None)
        if estimate_messages(messages)<=budget: break
        candidate=next((i for i in kept if i not in {protected,latest}),None)
        if candidate is None: break
        kept.remove(candidate)
    cap=None
    for cap in (None,12_000,6000,3000,1500,750,350,150,60,0):
        messages=build(cap)
        if estimate_messages(messages)<=budget: break
    else:
        raise _ContextCapacityError(f'Immutable instructions, current request and newest complete tool evidence exceed the working context (input_budget={budget}, system={estimate(trusted)}, schema={schema_tokens}, request={estimate(prompt)}, output={max_tokens})')
    # The downstream fitter must protect this exact turn. With app-owned
    # evidence it contains the guarded source followed by the original request;
    # passing the raw request again would append a second user turn and make the
    # evidence-bearing turn eligible for eviction. _groups guarantees that the
    # current request is the latest user turn, independent of source prose.
    current_request=next(m['content'] for m in reversed(messages) if m.get('role')=='user')
    return {'system':messages[0]['content'],'history':messages[1:],'current_request':current_request,
        'budget':budget,'estimated_input_tokens':estimate_messages(messages),'schema_tokens':schema_tokens,
        'reserve_tokens':reserve,'dropped_groups':len(groups)-len(kept),'evidence_char_cap':cap}


def query_tools(llm, prompt, *, system=None, tools=None, history=None, max_tokens=None, **kwargs):
    """The actual ASTRA model call, using its canonical working-context limit."""
    import token_account
    want=_output_count(max_tokens, default=getattr(getattr(getattr(llm,'cfg',None),'llm',None),'max_tokens',300))
    configured=int(os.environ.get('ASTRA_TOOL_INPUT_BUDGET','6000'))
    source_tools=deepcopy(tools or [])
    source_history=deepcopy(history)
    wire_tools=compact_tool_schemas(source_tools,working=token_account.WORKING)
    def fit(candidate):
        return fit_tool_input(prompt,system,candidate,source_history,max_tokens=want,working=token_account.WORKING,
            configured_budget=configured,context_length=token_account.WORKING)
    fit_error=None
    try:
      try:
        fitted=fit(wire_tools)
      except _ContextCapacityError as first_error:
          # A schema-alone ceiling does not account for immutable instructions,
          # request and newest evidence. Retry only annotation reductions before
          # any model call; the executable schema and every input source stay put.
          last_error=first_error
          previous_cost=estimate(json.dumps(wire_tools))
          for function_limit,property_limit in SCHEMA_ANNOTATION_LEVELS:
              candidate=_schema_annotations(source_tools,function_limit,property_limit)
              cost=estimate(json.dumps(candidate))
              if cost>=previous_cost:
                  continue
              previous_cost=cost
              try:
                  fitted=fit(candidate)
              except _ContextCapacityError as error:
                  last_error=error
                  continue
              wire_tools=candidate
              break
          else:
              raise last_error
    except _ContextCapacityError as error:
        fitted=None; fit_error=error
    # ASTRA_FIT_SHED_TOOLS (fit_shed.py, default on): when the fit failed, or before any tool call this turn had to
    # cut her evidence or older history, leave out the tool schemas she is least likely to need (then fold exact repeats) before her
    # records are cut. Off: unchanged.
    import fit_shed
    _used=fit_shed.used_in(source_history)
    _window=0
    if fit_shed.on() and (fitted is None or fitted.get('evidence_char_cap') is not None or fitted.get('dropped_groups')):
        def _log(note):
            import log as _log_mod
            _log_mod.get_logger('FIT_SHED').info(note)
        def fit_with(candidate_tools, candidate_system):
            return fit_tool_input(prompt,candidate_system,candidate_tools,source_history,max_tokens=want,
                working=token_account.WORKING,configured_budget=configured,context_length=token_account.WORKING)
        better=None
        # ASTRA_FIT_MEASURED: first count the uncut input with her own tokenizer; whole input when it really fits.
        if fit_shed.measured_on():
            _wide=10**7
            def fit_wide(candidate_tools):
                return fit_tool_input(prompt,system,candidate_tools,source_history,max_tokens=want,
                    working=_wide,configured_budget=configured,context_length=_wide)
            better=fit_shed.measured(fit_wide,wire_tools,llm,want,token_account.WORKING,prompt,keep=_used,
                allow_shed=(fitted is None or not _used),log=_log)
            if better is not None:
                fitted,wire_tools,_window=better[0],better[1],better[2]
        if better is None and (fitted is None or not _used):
            better=fit_shed.improve(fit_with,wire_tools,system,prompt,fitted=fitted,error=fit_error,log=_log,keep=_used)
            if better is None and fitted is None:
                better=fit_shed.improve(fit_with,_schema_annotations(source_tools,*SCHEMA_ANNOTATION_LEVELS[-1]),system,prompt,
                    fitted=None,error=fit_error,log=_log,keep=_used)
            if better is not None:
                fitted,wire_tools=better[0],better[1]
    if fitted is None:
        raise fit_error
    # The conservative count includes schemas and call arguments. Therefore the
    # downstream legacy fitter need not cut trusted system or JSON tool results.
    # A measured whole input carries its window so that fitter does not cut what was measured to fit.
    _measured=getattr(token_account,'measured_working',None) if _window else None
    if _measured is None:
        return llm.query_tools(fitted['current_request'],system=fitted['system'],tools=wire_tools,history=fitted['history'],max_tokens=want,**kwargs)
    with _measured(_window):
        return llm.query_tools(fitted['current_request'],system=fitted['system'],tools=wire_tools,history=fitted['history'],max_tokens=want,**kwargs)
