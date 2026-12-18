/* Plan 2.4: actual analytics trail shape plus legacy snapshot iterations. */
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const src=fs.readFileSync(__dirname+'/../index.html','utf8');
const start=src.indexOf('let stFilter=');
const end=src.indexOf('// клик върху прогон',start);
assert(start>0&&end>start,'renderStudio block not found');
const run={id:'abc',topic:'trail fixture',domain:'video',status:'passed',final_score:0,
  rounds_used:2,max_rounds:2,threshold:2.8,created_at:'2026-09-18T10:00:00',
  writer_model:'w',critic_model:'c',selected_round:1,artifact_verified:false,
  trail:[{round:1,score:0,passed:0,usage:{critic:{prompt_tokens:null}}},
         {round:2,score:null,passed:0,usage:{critic:{prompt_tokens:1234},writer:{prompt_tokens:10}}}]};
const nodes={};
const ctx={FILTERS:{runs:''},D:{studio:{available:true,runs:[run],totals:{}}},window:{},esc:String,num:String,
  $:id=>nodes[id] ||= {textContent:'',innerHTML:''}};
vm.createContext(ctx);vm.runInContext(src.slice(start,end),ctx);
function draw(){ctx.renderStudio();return nodes['#st-list'].innerHTML;}
run.selected_passed=false;
assert.match(draw(),/Оперативен статус: passed/);
assert.match(draw(),/Текстова оценка: FAIL/,'selected verdict overrides operational passed');
assert.match(draw(),/Рендер валидация: няма данни/);
run.selected_passed=true;run.valid=false;run.reason='unmeasured';
assert.match(draw(),/Текстова оценка: PASS · няма измерване/);
run.reason='critic_starved';assert.match(draw(),/недостатъчен вход към критика/);
run.valid=true;delete run.reason;
assert.match(draw(),/Текстова оценка: PASS/);
run.artifact_verified=true;
assert.match(draw(),/Рендер валидация: няма данни/,'artifact verification is not video validation');
run.artifact_verified=false;run.selected_passed=null;run.status='running';
assert.match(draw(),/Оперативен статус: running/);
assert.match(draw(),/Текстова оценка: —/,'no verdict inferred from score/status');
delete run.selected_passed;delete run.valid;run.status='passed';
run.axes={clarity:0};run.blocking=['clarity'];
let html=draw();
assert.match(html,/clarity<\/span>/,'analytics selected axes visible');
assert.match(html,/color:#F26D6D">0\.0<\/span>/,'selected blocker highlighted and zero retained');
run.axes={};assert(!draw().includes('clarity</span>'),'empty analytics axes authoritative');
delete run.axes;delete run.blocking;
run.iterations=[{round:1,scores:{selected_axis:3},blocking:['selected_axis']},
                {round:2,scores:{wrong_axis:9},blocking:[]}];
html=draw();assert.match(html,/selected_axis<\/span>/,'legacy selected round, not last round');
assert(!html.includes('wrong_axis</span>'));
delete run.iterations;
html=draw();
assert.equal((html.match(/data-round="/g)||[]).length,2,'analytics trail must display both rounds');
assert.match(html,/data-round="1"[\s\S]*?score 0\.0/,'zero remains zero');
assert.match(html,/data-round="2"[\s\S]*?score —/,'null score is unknown');
assert.match(html,/critic — \(няма измерване\)/,'missing critic usage labelled');
assert.match(html,/critic 1234/);assert.match(html,/writer 10/);
assert.equal((html.match(/избран за оценката/g)||[]).length,1);
assert.match(html,/data-round="1"[\s\S]*?избран за оценката/);
assert.match(html,/артефактът не е потвърден/,'selection is not artifact verification');
// Missing/malformed trail falls back, but an explicitly empty trail stays empty.
run.iterations=[{round:3,score_total:0,passed:0,scores:{},usage:{critic:{prompt_tokens:0}}}];
run.trail={};html=draw();assert.match(html,/data-round="3"/);assert.match(html,/score 0\.0/);
assert.match(html,/critic 0 \(няма измерване\)/);
run.trail=[];assert(!draw().includes('data-round="'),'empty primary trail is authoritative');
delete run.trail;html=draw();assert.match(html,/data-round="3"/);
for(const score of [null,undefined,NaN,Infinity,'3',-1]){
  run.iterations[0].score_total=score;assert.match(draw(),/score —/);
}
run.iterations=null;assert(!draw().includes('data-round="'));

/* ---- 2026-09-27, plan 2.4/2.5: blockers, duration, render_target ---------
   These three scenarios are RED against the 2.4-first-atom renderer. They
   close the remaining validity gaps: an earlier round's blocker must never be
   read as the selected round's blocker, an unmeasured duration must never be
   the number 0, and a requested render_target must never look like a render. */
const ALL_BLOCKED=[['hook'],['pacing'],['clearance']];

// (a) A blocker recorded in the FIRST round is displayed separately from the
//     selected round's blocker. The axes row is coloured from the selected
//     round's blocking list only, so without a per-source split an earlier
//     blocker either disappears or gets attributed to the shipped round.
run.trail=[{round:1,score:6.0,passed:0,blocking:['pacing'],
            usage:{critic:{prompt_tokens:5,elapsed_s:3.2},writer:{prompt_tokens:7,elapsed_s:2.5}}},
           {round:2,score:8.4,passed:1,blocking:['hook'],
            usage:{critic:{prompt_tokens:9,elapsed_s:4.1},writer:{prompt_tokens:11,elapsed_s:3.7}}}];
run.selected_round=2;run.axes={pacing:6,hook:8.4};run.blocking=['hook'];run.iterations=null;
html=draw();
function blockerBox(attr){
  const m=html.match(new RegExp('data-blockers="'+attr+'"[^>]*>([\\s\\S]*?)<\\/'+'div>'));
  return m? m[1] : null;
}
let selBox=blockerBox('selected'), earlyBox=blockerBox('earlier');
assert(selBox!==null,'selected-round blockers need their own labelled element');
assert(earlyBox!==null,'blockers from non-selected rounds need their own labelled element');
assert.match(selBox,/hook/,'the selected round blocker is shown on the selected element');
assert(!selBox.includes('pacing'),'a first-round blocker must not be attributed to the selected round');
assert.match(earlyBox,/pacing/,'the first-round blocker is shown on the earlier-rounds element');
assert(!earlyBox.includes('hook'),'the selected-round blocker must not leak into the earlier list');
// No merged blocker list anywhere on the card: the two sources are the only
// places a blocker may appear, so a cross-attribution would show up here.
assert.equal((html.match(/data-blockers="selected"/g)||[]).length,1);
assert.equal((html.match(/data-blockers="earlier"/g)||[]).length,1);
assert.equal((html.match(/<br>blockers:/g)||[]).length,0,'no undifferentiated blocker list');
// The axes row may name an axis, but colouring comes from the selected round.
assert.match(html,/color:#F26D6D">8\.4<\/span>/,'hook is the selected-round blocker and is highlighted');
assert.match(html,/color:#8A8A9B">6\.0<\/span>/,'pacing scored 6 in an earlier round and is not marked as blocking');
// Selected round with no blockers: the earlier element still stands alone.
run.trail[1].blocking=[];run.blocking=[];run.axes={pacing:6};
html=draw();
selBox=blockerBox('selected');earlyBox=blockerBox('earlier');
assert(selBox===null,'no blockers means no invented selected list');
assert.match(earlyBox,/pacing/,'earlier blockers survive an empty selected round');
// Nothing earlier at all -> no earlier element.
run.trail[0].blocking=[];html=draw();
assert(blockerBox('earlier')===null,'no earlier blockers means no earlier element');
// Repeated blocker in two rounds is still attributed per round, not collapsed.
run.trail[0].blocking=['hook'];run.trail[1].blocking=['hook'];run.blocking=['hook'];html=draw();
assert.match(blockerBox('selected'),/hook/);assert.match(blockerBox('earlier'),/hook/);
delete run.axes;delete run.blocking;delete run.selected_round;

// (b) A null duration is a MISSING MEASUREMENT, never the number 0. A 0s round
//     is indistinguishable from an unrecorded one, so it takes the same label.
run.trail=[{round:1,score:7.0,passed:1,duration_s:null,
            usage:{critic:{prompt_tokens:5,elapsed_s:null},writer:{prompt_tokens:7,elapsed_s:null}}}];
run.selected_round=1;
html=draw();
assert.match(html,/data-duration=""/,'an unmeasured duration is exposed as empty metadata, not as a number');
assert.match(html,/duration — \(няма измерване\)/,'a null duration carries the missing-measurement label');
assert(!/data-duration="0(?:\.0+)?"/.test(html),'0 is a number, not a missing measurement');
assert(!/\bduration 0(?:\.0+)?s/.test(html),'the word duration must never be followed by a bare 0');
for(const bad of [null,undefined,NaN,Infinity,-3,'12','',{},[]]){
  run.trail[0].duration_s=bad;
  assert.match(draw(),/duration — \(няма измерване\)/,'non-finite duration '+String(bad)+' is unmeasured');
  assert(!/data-duration="0(?:\.0+)?"/.test(draw()));
}
run.trail[0].duration_s=0;
assert.match(draw(),/duration — \(няма измерване\)/,'0s is not evidence that a round took no time');
assert(!/data-duration="0(?:\.0+)?"/.test(draw()));
run.trail[0].duration_s=12.34;html=draw();
assert.match(html,/data-duration="12\.3"/,'a finite duration is shown as measured');
assert.match(html,/duration 12\.3s/);
// The duration the producer actually records lives in usage[role].elapsed_s.
run.trail[0].duration_s=undefined;
run.trail[0].usage.writer.elapsed_s=1.5;run.trail[0].usage.critic.elapsed_s=2.25;
assert.match(draw(),/duration 3\.8s/,'measured role elapsed_s is summed into the round duration');
run.trail[0].usage.writer.elapsed_s=0;run.trail[0].usage.critic.elapsed_s=0;
assert.match(draw(),/duration — \(няма измерване\)/,'role elapsed 0 does not become a duration');
run.trail[0].usage={critic:{prompt_tokens:5},writer:{prompt_tokens:7}};
html=draw();
assert.match(html,/duration — \(няма измерване\)/);
assert.match(html,/critic 5/);assert.match(html,/writer 7/);

// (c) render_target is a REQUESTED target, never a completed render. No wording
//     on the card may imply that a render happened, whatever the target is.
const COMPLETED_RENDER=[
  /рендериран/i, /рендер\s+готов/i, /готов\s+рендер/i, /рендер\s+завършен/i,
  /рендер\s*:\s*изпълнен/i, /рендерираното\s+видео/i,
  /rendered/i, /render\s+complete/i, /render\s+done/i, /h3\s+готов/i, /veo\s+готов/i];
run.trail=[];run.render_target='h3';run.render_target_source='topic_legacy';
run.selected_round=1;
html=draw();
assert.match(html,/data-render-target="h3"/,'a recorded render target is shown as recorded metadata');
assert.match(html,/цел за рендер: h3/,'the target is worded as a goal, not as a finished render');
assert.match(html,/Рендер валидация: няма данни/,'a target is not render evidence');
for(const w of COMPLETED_RENDER) assert(!w.test(html),'wording must not imply a render happened: '+w);
run.render_target='veo';html=draw();
assert.match(html,/цел за рендер: veo/);
assert.match(html,/Рендер валидация: няма данни/);
for(const w of COMPLETED_RENDER) assert(!w.test(html),'wording must not imply a render happened: '+w);
delete run.render_target;delete run.render_target_source;
html=draw();
assert(!/data-render-target=/.test(html),'an absent target stays absent, never defaulted');
assert(!/цел за рендер/.test(html));
assert.match(html,/Рендер валидация: няма данни/);

console.log('TRAIL PASS: primary/legacy/empty, zero/null/invalid, tokens, exact selection with artifact caveat, per-round blockers, unmeasured duration, render_target as request');
