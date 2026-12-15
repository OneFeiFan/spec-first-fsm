import {openDraft} from './dist/app.mjs'
const words={批准:'approve',改稿:'edit',发布:'publish'}
const stages={draft:'待审核',fresh:'已批准',live:'已发布'}
const receipts={'approve.accept':'批准当前版本','edit.revise':'修改待审稿','edit.reset':'改稿后重新送审','publish.send':'发布并通知','publish.ack':'已发布，无需再次通知'}
const request=openDraft()
console.log('教学演练 · 一篇待审稿 · 所有通知仅在内存中记录')
let steps=process.argv.slice(2)
if (!steps.length) steps=['批准','改稿','发布','批准','发布','发布']
for (const step of steps) {
  if(!Object.hasOwn(words,step)) throw Error('可选动作有批准、改稿、发布')
  const {after,accepted}=request(words[step])
  console.log(step+' → '+(accepted?receipts[after.last]:'拒绝')+'　当前'+stages[after.state]+'　累计通知 '+after.messages.length+' 次')
}
