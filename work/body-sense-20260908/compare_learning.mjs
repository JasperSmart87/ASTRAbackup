import {BodySchema as Before} from './body_schema_before.mjs';
import {BodySchema as After} from '../../static/js/astra_body_schema.mjs';
import {writeFileSync} from 'node:fs';
const state = (effort, name='standing') => ({effort, tone:0, strain:{},
  fatigue:{}, posture:{name}, support:{margin:.5,xcomMargin:.5,contactCount:2}});
function train(m, effort, posture, completed=true) {
  const p=state(effort,posture);
  m.begin('rest',p);
  for(let i=0;i<30;i++)m.observe(1/60,p,{unanswered:0});
  m.end(completed);
}
function evaluate(Type) {
  const m=new Type();
  for(let i=0;i<16;i++)train(m,.8,'standing');
  const old=m.affords('rest',state(.1),{energy:.9}).cost;
  for(let i=0;i<16;i++)train(m,.05,'lying');
  const newCost=m.affords('rest',state(.1),{energy:.9}).cost;
  const legacy=new Type({model:{cost:{wave:{effort:.2,count:10000}}}});
  const missing=new Type();train(missing,NaN,'standing');
  const interrupted=new Type();train(interrupted,.01,'standing',false);
  return {
    standing_estimate_before_lying_trials:old,
    standing_estimate_after_lying_trials:newCost,
    standing_estimate_preserved:old===newCost,
    lying_blocks_standing_action:!new Type().affords('wave',state(.1,'lying'),{energy:.9}).possible,
    confidence_from_legacy_count_alone:legacy.affords('wave',state(.1),{energy:.9}).confidence,
    learned_missing_sensor_trials:missing.cost.rest.count,
    learned_interrupted_trials:interrupted.cost.rest.count,
  };
}
const report={kind:'Controlled synthetic-input regression comparison',
  before:evaluate(Before),after:evaluate(After)};
writeFileSync(new URL('./learning-comparison.json',import.meta.url),JSON.stringify(report,null,2));
console.log(JSON.stringify(report,null,2));
