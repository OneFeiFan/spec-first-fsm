/** Attach V8 coverage to an audited local ESM build, in this process only.
 * No ports or external connections. Client decides what work to run. */
import {Session} from 'node:inspector'
import {readFileSync,realpathSync} from 'node:fs'
import {fileURLToPath,pathToFileURL} from 'node:url'
import {createHash} from 'node:crypto'
import {resolve} from 'node:path'
const hash=f=>createHash('sha256').update(readFileSync(f)).digest('hex')
export async function recorder(modulePath,pinned){
  const file=realpathSync(resolve(modulePath))
  if(!pinned||hash(file)!==pinned)throw Error('先核对本地模块版本')
  const url=pathToFileURL(file).href
  const session=new Session()
  session.connect()
  const post=(k,p={})=>new Promise((yes,no)=>session.post(k,p,(e,r)=>e?no(e):yes(r)))
  await post('Profiler.enable')
  await post('Profiler.startPreciseCoverage',{callCount:true,detailed:true,allowTriggeredUpdates:false})
  const records=[]
  async function checkpoint(tag){
    const {result}=await post('Profiler.takePreciseCoverage')
    const xs=result.filter(r=>r.url===url)
    if(xs.length>1)throw Error('重复脚本标识')
    const functions=(xs[0]?.functions||[]).filter(f=>f.ranges[0].count>0).map(f=>({
      name:f.functionName,blockCoverage:f.isBlockCoverage,spans:f.ranges.map(r=>[r.startOffset,r.endOffset,r.count])}))
    records.push({tag,functions})
  }
  async function finish(){
    await post('Profiler.stopPreciseCoverage')
    await post('Profiler.disable')
    session.disconnect()
    if(hash(file)!==pinned||!records.some(x=>x.functions.length))throw Error('缺匹配运行证据')
    return {runtime:[process.version,process.platform,process.arch,hash(process.execPath)],file,sha256:pinned,
       collector:hash(fileURLToPath(import.meta.url)),records}
  }
  return {url,checkpoint,finish}
}
