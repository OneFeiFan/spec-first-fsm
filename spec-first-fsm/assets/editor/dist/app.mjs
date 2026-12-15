import { approve } from './approve.mjs';
import { edit } from './edit.mjs';
import { publish } from './publish.mjs';

function openDraft() {
  let doc={state:'draft',last:'none',messages:[]};
  const read=()=>structuredClone(doc);
  return function request(action) {
    const before=read();
    const step=new Map([['approve',approve],['publish',publish],['edit',edit]]).get(action);
    if(!step) throw Error('未知操作')
    const result=step(doc);
    if(result) doc=result;
    return {before,accepted:!!result,after:read()}
  }
}

export { openDraft };
