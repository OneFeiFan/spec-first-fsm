/** Map static JS/TS references between explicitly listed local modules.
 * Evidence of possible control flow, never claims that an unobserved branch ran. */
import {readFileSync,realpathSync,writeFileSync} from 'node:fs'
import {relative,resolve,dirname,extname,sep,isAbsolute} from 'node:path'
import {createHash} from 'node:crypto'
import {createRequire} from 'node:module'
import {fileURLToPath} from 'node:url'
const [compiler,dir,dest,...relpaths]=process.argv.slice(2)
if(!relpaths.length)throw Error('node source_flow.mjs typescript.js directory result.json src/a.js src/b.ts ...')
const ts=createRequire(import.meta.url)(resolve(compiler))
const K=ts.SyntaxKind,root=realpathSync(dir)
const sha=x=>createHash('sha256').update(x).digest('hex')
const norm=f=>resolve(f).split(sep).join('/')
const rel=file=>relative(root,file).split(sep).join('/')
const texts=new Map(),files={}
function get(file){return texts.get(norm(file))}
for(const name of relpaths){
  const abs=realpathSync(resolve(root,name))
  const path=norm(abs),id=rel(abs)
  if(!id||id.startsWith('../')||isAbsolute(id)||!/\.(?:[cm]?[jt]s)$/.test(id)||/(^|\/)\.|\/node_modules\//.test('/'+id)
        ||texts.has(path))throw Error('必须明确列出范围内不重复的 JS/TS 文件')
  const bytes=readFileSync(abs)
  texts.set(path,bytes.toString('utf8'))
  files[id]={hash:sha(bytes),imports:[],exports:{},issues:[]}
}
function local(src,file){
  if(!src.startsWith('.'))return
  const p=norm(resolve(dirname(file),src))
  const choices=[p,p+'.ts',p+'.js',p+'.mjs',p+'.mts',p+'/index.ts',p+'/index.js']
  if(p.endsWith('.js'))choices.push(p.slice(0,-3)+'.ts')
  const hits=choices.filter(k=>texts.has(k))
  return hits.length===1?hits[0]:undefined
}
const opts={allowJs:true,noLib:true,noEmit:true,types:[],target:ts.ScriptTarget.Latest,module:ts.ModuleKind.ESNext}
const host={
  getCurrentDirectory:()=>norm(root),getNewLine:()=>'\n',getDefaultLibFileName:()=>'',
  getCanonicalFileName:x=>norm(x),useCaseSensitiveFileNames:()=>true,writeFile:()=>{throw Error('read-only')},
  fileExists:x=>texts.has(norm(x)),readFile:get,
  getSourceFile:(f,lang)=>get(f)===undefined?undefined:ts.createSourceFile(norm(f),get(f),lang,true),
  resolveModuleNames:(names,from)=>names.map(name=>{
    const x=local(name,from)
    return x?{resolvedFileName:x,extension:extname(x)}:undefined
  })
}
const program=ts.createProgram([...texts.keys()],opts,host)
const checker=program.getTypeChecker()
const modules=program.getSourceFiles()
const position=(n)=>{
  const sf=n.getSourceFile()
  const start=n.getStart(sf)
  const p=sf.getLineAndCharacterOfPosition(start)
  const e=sf.getLineAndCharacterOfPosition(n.end)
  return {file:rel(sf.fileName),line:p.line+1,column:p.character+1,endLine:e.line+1,start,end:n.end}
}
const snippet=n=>n.getText(n.getSourceFile()).slice(0,200)
const idOf=n=>{const p=position(n);return p.file+'#'+p.line+'.'+p.column}
const nodes={},ids=new Map(),reassigned=new Map()
const isBody=n=>ts.isFunctionLike(n)&&!!n.body
const moduleId=file=>file+'#module'
const assignment=n=>ts.isBinaryExpression(n)&&n.operatorToken.kind>=K.FirstAssignment&&n.operatorToken.kind<=K.LastAssignment
const update=n=>(ts.isPrefixUnaryExpression(n)||ts.isPostfixUnaryExpression(n))&&[K.PlusPlusToken,K.MinusMinusToken].includes(n.operator)
// Resolve write targets before following any calls, including in earlier files.
// An assignment to a property of a function does not replace its binding.
function noteWrite(n){
  if(ts.isIdentifier(n)){
    const sym=ts.isShorthandPropertyAssignment(n.parent)?checker.getShorthandAssignmentValueSymbol(n.parent):checker.getSymbolAtLocation(n)
    const decl=symbol(sym)?.valueDeclaration
    if(!decl||!ts.isFunctionDeclaration(decl))return
    if(!reassigned.has(decl))reassigned.set(decl,[])
    reassigned.get(decl).push(position(n))
  }else if(ts.isArrayLiteralExpression(n))n.elements.forEach(noteWrite)
  else if(ts.isObjectLiteralExpression(n))n.properties.forEach(noteWrite)
  else if(ts.isPropertyAssignment(n))noteWrite(n.initializer)
  else if(ts.isShorthandPropertyAssignment(n))noteWrite(n.name)
  else if(ts.isSpreadElement(n)||ts.isSpreadAssignment(n)||ts.isParenthesizedExpression(n)
          ||ts.isAsExpression(n)||ts.isNonNullExpression(n)||ts.isTypeAssertionExpression(n))noteWrite(n.expression)
}
function register(n,parent){
  let owner=parent
  if(assignment(n))noteWrite(n.left)
  else if(update(n))noteWrite(n.operand)
  else if(ts.isForOfStatement(n)||ts.isForInStatement(n))noteWrite(n.initializer)
  if(ts.isSourceFile(n)||isBody(n)){
    owner=ts.isSourceFile(n)?moduleId(rel(n.fileName)):idOf(n)
    if(Object.hasOwn(nodes,owner))throw Error('重复声明位置 '+owner)
    ids.set(n,owner)
    const name=ts.isSourceFile(n)?'(module)':n.name?snippet(n.name):ts.isConstructorDeclaration(n)?'constructor':
      n.parent?.name?snippet(n.parent.name):'(anonymous)'
    nodes[owner]={...position(n),name,parent,calls:[],guards:[],writes:[],ends:[],captures:[],issues:[]}
  }
  ts.forEachChild(n,c=>register(c,owner))
}
for(const f of modules){
  if(!files[rel(f.fileName)])throw Error('unexpected file')
  register(f,null)
}
for(const [decl,writes] of reassigned)if(ids.has(decl))nodes[ids.get(decl)].reassignments=writes
function symbol(sym){
  const visited=new Set()
  while(sym&&sym.flags&ts.SymbolFlags.Alias&&!visited.has(sym)){
    visited.add(sym);sym=checker.getAliasedSymbol(sym)
  }
  return sym
}
function directReference(x){
  return ts.isIdentifier(x)||(ts.isPropertyAccessExpression(x)&&ts.isIdentifier(x.expression)
    &&checker.getSymbolAtLocation(x.expression)?.declarations?.some(ts.isNamespaceImport))
}
function follow(sym,seen=new Set()){
  sym=symbol(sym)
  if(!sym||seen.has(sym))return null
  seen.add(sym)
  const defs=(sym.declarations||[]).filter(n=>ids.has(n)||n.initializer||ts.isClassDeclaration(n))
  if(defs.length!==1)return null
  const n=defs[0]
  if(reassigned.has(n))return null
  if(ids.has(n))return ids.get(n)
  if(ts.isClassDeclaration(n)){
    const ct=n.members.find(ts.isConstructorDeclaration)
    if(ct)return ids.get(ct)
  }
  // Parameter and binding defaults can be replaced by the caller. A const
  // object also leaves the value of its properties open to reassignment.
  if(!ts.isVariableDeclaration(n)||!ts.isVariableDeclarationList(n.parent)
     ||!(n.parent.flags&ts.NodeFlags.Const)||!ts.isIdentifier(n.name))return null
  const x=n.initializer
  if(x&&ids.has(x))return ids.get(x)
  if(x&&directReference(x))return follow(checker.getSymbolAtLocation(x),seen)
  return null
}
function container(n){
  for(let a=n;a;a=a.parent)if(ids.has(a))return ids.get(a)
  return null
}
function describe(n,owner){
  const row=nodes[owner]
  const add=(key,obj)=>row[key].push({...position(n),...obj})
  const gap=why=>add('issues',{why,text:snippet(n)})
  if(ts.isCallExpression(n)||ts.isNewExpression(n)){
    const x=n.expression
    const direct=directReference(x)
    const target=ts.isElementAccessExpression(x)?null:follow(checker.getSymbolAtLocation(x))
    add('calls',{callee:snippet(x),target,resolution:!target?'unresolved':direct?'symbol':'possible',
       optional:!!n.questionDotToken})
    if(!target||!direct||n.questionDotToken)gap(!target?'unresolved-call':'conditional-dispatch')
    for(const a of n.arguments||[]){
      const callback=ids.get(a)||(ts.isIdentifier(a)?follow(checker.getSymbolAtLocation(a)):null)
      if(callback){add('calls',{callee:snippet(a),target:callback,resolution:'argument'});gap('callback-use')}
    }
  }
  if(ts.isIdentifier(n)){
    const decl=symbol(checker.getSymbolAtLocation(n))?.valueDeclaration
    if(decl&&(ts.isVariableDeclaration(decl)||ts.isParameter(decl))&&container(decl)!==owner&&files[rel(decl.getSourceFile().fileName)]){
      add('captures',{name:snippet(n),declaration:position(decl),owner:container(decl)})
    }
  }
  if(ts.isIfStatement(n)||ts.isConditionalExpression(n)||ts.isSwitchStatement(n)){
    add('guards',{condition:snippet(n.expression||n.condition),kind:K[n.kind]})
  }else if(ts.isBinaryExpression(n)){
    const op=n.operatorToken.kind
    if(assignment(n))add('writes',{target:snippet(n.left),value:snippet(n.right),operator:snippet(n.operatorToken)})
    else if([K.AmpersandAmpersandToken,K.BarBarToken,K.QuestionQuestionToken].includes(op))add('guards',{condition:snippet(n.left),kind:K[op]})
  }else if(ts.isDeleteExpression(n))add('writes',{target:snippet(n.expression),operator:'delete'})
  else if(update(n))
    add('writes',{target:snippet(n.operand),operator:ts.tokenToString(n.operator)})
  if(ts.isReturnStatement(n)||ts.isThrowStatement(n)){
    const value=n.expression?snippet(n.expression):'undefined'
    add('ends',{kind:ts.isThrowStatement(n)?'throw':'return',value,checkRejection:ts.isThrowStatement(n)||['undefined','false','null'].includes(value)})
  }
  if(ts.isArrowFunction(n)&&!ts.isBlock(n.body))add('ends',{kind:'implicit',value:snippet(n.body)})
  if(ts.isAwaitExpression(n)||ts.isYieldExpression(n)||ts.isWithStatement(n)||ts.isElementAccessExpression(n)
       ||ts.isIterationStatement(n,false)||ts.isTryStatement(n))gap(K[n.kind])
}
function walk(n,parent){
  const owner=ids.get(n)||parent
  const sf=n.getSourceFile()
  if(ts.isImportDeclaration(n)||ts.isExportDeclaration(n)&&n.moduleSpecifier){
    const name=n.moduleSpecifier.text,x=local(name,sf.fileName)
    files[rel(sf.fileName)].imports.push({name,...position(n),path:x?rel(x):null})
    if(!x)files[rel(sf.fileName)].issues.push('未解析模块 '+name)
  }
  describe(n,owner)
  ts.forEachChild(n,c=>walk(c,owner))
}
for(const f of modules){
  const rec=files[rel(f.fileName)]
  rec.issues.push(...f.parseDiagnostics.map(d=>ts.flattenDiagnosticMessageText(d.messageText,' ')))
  walk(f,null)
  if(f.symbol)for(const e of checker.getExportsOfModule(f.symbol)){
    const name=e.getName()
    const target=follow(e)
    const type=symbol(e)?.declarations?.find(ts.isClassDeclaration)
    if(type){
      if(type.heritageClauses)rec.issues.push('有继承，未穷尽动态分派 '+name)
      for(const method of type.members){
        if(!ids.has(method)||!method.name||ts.isPrivateIdentifier(method.name)||
           method.modifiers?.some(x=>[K.PrivateKeyword,K.ProtectedKeyword].includes(x.kind)))continue
        const alias=name+(method.modifiers?.some(x=>x.kind===K.StaticKeyword)?'.':'.prototype.')+snippet(method.name)
        if(rec.exports[alias])rec.issues.push('同名成员 '+alias)
        rec.exports[alias]={target:ids.get(method),declaredAt:[position(method)],member:true}
      }
    }
    rec.exports[name]={target,declaredAt:(e.declarations||[]).map(position)}
    if(!target)rec.issues.push('非直接函数或未解析导出 '+name)
  }
}

function trace(start,affected,reachable,open){
  const todo=[start]
  while(todo.length){
    const id=todo.pop()
    if(reachable.has(id))continue
    const fn=nodes[id]
    reachable.add(id)
    affected.add(fn.file)
    for(const e of fn.calls)if(e.target)todo.push(e.target)
    for(const variable of fn.captures)affected.add(variable.declaration.file)
    if(fn.issues.length)open.push(id)
  }
}
for(const [file,row] of Object.entries(files))for(const point of Object.values(row.exports)){
  if(!point.target)continue
  const affected=new Set([file]),reachable=new Set(),open=[]
  trace(point.target,affected,reachable,open)
  // Module evaluation can call helpers and load side-effect imports. Keep its
  // possible calls separate from the work of invoking the exported function.
  const initial=new Set(),initialOpen=[]
  for(const path of affected){
    for(const imp of files[path].imports)if(imp.path)affected.add(imp.path)
    trace(moduleId(path),affected,initial,initialOpen)
  }
  point.functions=[...reachable].sort()
  point.modules=[...affected].sort()
  point.review=open
  point.initialization={functions:[...initial].filter(id=>nodes[id].parent!==null).sort(),review:initialOpen}
  point.status=open.length||initialOpen.length||point.modules.some(f=>files[f].issues.length)?'partial':'static-only'
}
const data={compiler:ts.version,typescript:sha(readFileSync(compiler)),mapper:sha(readFileSync(fileURLToPath(import.meta.url))),
  scope:'Symbols and possible effects only. Branch feasibility, runtime dispatch and side effects require separate evidence.',
  files,nodes}
writeFileSync(dest,JSON.stringify(data,null,2)+'\n',{flag:'wx'})
console.log('modules',Object.keys(files).length,'functions',Object.keys(nodes).length-modules.length,
  'unresolved calls',Object.values(nodes).flatMap(n=>n.calls.filter(x=>!x.target)).length)
if(Object.values(files).some(x=>x.issues.length)||Object.values(nodes).some(x=>x.issues.length))process.exitCode=3
