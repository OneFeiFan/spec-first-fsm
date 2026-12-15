/** Add to the end of an approved offline Vite/Rollup build. JSON only, never reads environment variables. */
import {createHash} from 'node:crypto'
import {readFileSync, writeFileSync, realpathSync} from 'node:fs'
import {relative, resolve, isAbsolute, sep} from 'node:path'
import {fileURLToPath} from 'node:url'
const sha = body => createHash('sha256').update(body).digest('hex')
export function recordBundle({root, file, builder}) {
  root = realpathSync(root)
  const seen = new Map(), gaps = new Set()
  function local(abs) {
    const name = relative(root, abs).split(sep).join('/')
    if (!name || name==='..' || name.startsWith('../') || isAbsolute(name)
        || /(^|\/)(\.git|\.ssh|\.env[^/]*)(\/|$)/i.test(name)) return null
    return name
  }
  function source(id) {
    if (!isAbsolute(id) || /[?#\0]/.test(id)) return null
    try {
      if (!local(id)) return null
      return local(realpathSync(id))
    } catch {return null}
  }
  return {
    name:'spec-first-local-capture',
    buildStart(){seen.clear(); gaps.clear()},
    load(id) {
      const name = source(id)
      if (name) seen.set(name,sha(readFileSync(resolve(root,name))))
      return null
    },
    writeBundle(options,bundle) {
      if(!options.dir) this.error('Capture requires an output directory')
      const inputs = Object.create(null), outputs = Object.create(null)
      for(const id of this.getModuleIds()) {
        const info=this.getModuleInfo(id), name=source(id)
        if(!info || info.isExternal || !name || !seen.has(name)) {
          gaps.add('含外部、虚拟、缓存或未捕获的输入')
          continue
        }
        const refs=[...info.importedIds,...info.dynamicallyImportedIds].map(source)
        if(refs.includes(null)) gaps.add('模块引用未解析')
        inputs[name]={sha256:seen.get(name),imports:refs.filter(Boolean)}
      }
      for (const item of Object.values(bundle)) {
        const path=n=>local(resolve(options.dir,n))
        const name=path(item.fileName)
        if(!name) {gaps.add('输出超出授权目录');continue}
        if(item.type!=='chunk') {gaps.add('存在未绑定来源的资源文件');continue}
        const ids=Object.keys(item.modules).map(source)
        const refs=[...item.imports,...item.dynamicImports,...item.referencedFiles].map(path)
        if(ids.includes(null)||refs.includes(null)) gaps.add('产物来源或引用缺失')
        const out=outputs[name]={sha256:sha(item.code),imports:refs.filter(Boolean),inputs:ids.filter(Boolean)}
        if(item.isEntry) {
          out.entry=source(item.facadeModuleId)
          if(!out.entry) gaps.add('缺失入口模块')
        }
      }
      const data={format:1,builder:builder+' / rollup '+this.meta.rollupVersion+' / node '+process.version,
        generator:sha(readFileSync(fileURLToPath(import.meta.url))),inputs,outputs,issues:[...gaps]}
      writeFileSync(file,JSON.stringify(data,null,2)+'\n',{flag:'wx'})
    }
  }
}
