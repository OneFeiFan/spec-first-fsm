/** Execute only locally audited, offline, synchronous constructors in a fresh process. NOT a sandbox. */
import {resolve} from 'node:path'
import {pathToFileURL,fileURLToPath} from 'node:url'
import {createHash} from 'node:crypto'
import {readFileSync,writeFileSync} from 'node:fs'
const [file,protocol,out,expectedHash]=process.argv.slice(2)
const sha=p=>createHash('sha256').update(readFileSync(p)).digest('hex')
const assert=(x,msg)=>{if(!x)throw Error(msg)}
const entry=resolve(file)
assert(expectedHash===sha(entry),'仅可运行已人工核对的准确版本')
const planHash=sha(protocol)
const plan=JSON.parse(readFileSync(protocol,'utf8'))
assert(Number.isInteger(plan.depth)&&plan.depth>=1&&plan.depth<=16,'请限定观察步数')
const names=Object.keys(plan.actions)
const fields=Object.keys(plan.observations)
assert(names.length&&fields.length&&fields.every(k=>!['action','return','throw','__proto__'].includes(k)),'观察项不合法')
let work=1,paths=[[]],last=paths
for(let i=0;i<plan.depth;i++){
  work*=names.length
  assert(work+paths.length<=4096,'切片过大，缩小范围')
  last=last.flatMap(p=>names.map(x=>[...p,x]));paths.push(...last)
}
const scalar=x=>{
  if(x===undefined)return {type:'undefined'}
  if(Array.isArray(x))return Array.from(x,scalar)
  if(x===null||['string','boolean'].includes(typeof x)||Number.isSafeInteger(x)&&!Object.is(x,-0))return x
  throw Error('观察值超出安全整数、字符串、布尔值、空值和数组的范围')
}
const K=(await import(pathToFileURL(entry)))[plan.export]
function probe(target){
  const y={}
  for(const k of fields){
    const key=plan.observations[k]
    assert(key==='@iterable'||key in target,'missing observer '+key)
    y[k]=scalar(key==='@iterable'?[...target]:target[key])
  }
  return y
}
function invoke(o,{call,args}){
  assert(Array.isArray(args)&&typeof o[call]==='function'&&!['constructor','__proto__'].includes(call),'missing callable '+call)
  return o[call](...structuredClone(args))
}
const rows=[]
for(const input of paths){
  const x=new K(...structuredClone(plan.args||[]))
  for(const cmd of plan.setup)scalar(invoke(x,cmd))
  const initial=probe(x),steps=[]
  for(const action of input){
    let result
    try{result=invoke(x,plan.actions[action])}
    catch(e){steps.push({action,throw:String(e),...probe(x)});break}
    steps.push({action,return:scalar(result),...probe(x)})
  }
  rows.push({input,initial,steps})
}
assert(sha(entry)===expectedHash&&sha(protocol)===planHash,'file changed')
const record={entry,sha256:expectedHash,observer:sha(fileURLToPath(import.meta.url)),planHash,
              runtime:[process.version,process.platform,process.arch,sha(process.execPath)],rows}
writeFileSync(out,JSON.stringify(record,null,2)+'\n',{flag:'wx'})
console.log(rows.length,rows.reduce((s,v)=>s+v.steps.length,0))
