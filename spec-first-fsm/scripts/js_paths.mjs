/** Static syntax evidence only. No importing, type execution, or evaluation of the files under review. */
import {readFileSync,writeFileSync} from 'node:fs'
import {resolve,extname} from 'node:path'
import {createHash} from 'node:crypto'
import {createRequire} from 'node:module'
import {fileURLToPath} from 'node:url'
const [compiler,dest,...names]=process.argv.slice(2)
if(!names.length)throw Error('node js_paths.mjs typescript.js result.json file1.js [file2.ts ...]')
const ts=createRequire(import.meta.url)(resolve(compiler))
const K=ts.SyntaxKind
const sha=x=>createHash('sha256').update(x).digest('hex')
function scan(name){
  const buf=readFileSync(name)
  if(!['.mjs','.cjs','.js','.ts','.mts','.cts'].includes(extname(name)))throw Error('需要 JS 或 TS 文件')
  const sf=ts.createSourceFile(name,buf.toString('utf8'),ts.ScriptTarget.Latest,true)
  const pos=n=>{
    const {line,character}=sf.getLineAndCharacterOfPosition(n.getStart(sf))
    return {line:line+1,column:character+1,text:n.getText(sf)}
  }
  const result={file:resolve(name),sha256:sha(buf),imports:[],exports:[],entries:[],unknown:[],
    parseErrors:sf.parseDiagnostics.map(d=>({at:d.start,message:ts.flattenDiagnosticMessageText(d.messageText,' ')}))}
  function entry(n,id,category){
    const info={id,category,...pos(n),paths:[],unknown:[]}
    result.entries.push(info)
    function gap(x,why){info.unknown.push({why,...pos(x)})}
    if(!n.body){gap(n,'no body');return}
    if(n.asteriskToken || n.modifiers?.some(m=>m.kind===K.AsyncKeyword)||n.name && ts.isComputedPropertyName(n.name))
      gap(n,'generator, async or computed entry')
    if(n.parameters.some(p=>p.initializer||!ts.isIdentifier(p.name)))gap(n,'complex parameters')
    function expr(x,list){
      if(!x)return
      if(ts.isCallExpression(x)||ts.isNewExpression(x)){
        const direct=ts.isIdentifier(x.expression)||ts.isPropertyAccessExpression(x.expression)
        if(!direct || ts.isPropertyAccessExpression(x.expression)&&x.expression.expression.kind!==K.ThisKeyword)gap(x,'indirect call')
        if(x.questionDotToken)gap(x,'optional call')
        expr(x.expression,list)
        for(const a of x.arguments||[])expr(a,list)
        list.push({kind:'call',callee:x.expression.getText(sf),...pos(x)})
        return
      }
      if(ts.isBinaryExpression(x)){
        const k=x.operatorToken.kind
        if(k>=K.FirstAssignment&&k<=K.LastAssignment){
          if(k!==K.EqualsToken||!(ts.isIdentifier(x.left)||ts.isPropertyAccessExpression(x.left)))gap(x,'complex assignment')
          expr(x.left,list);expr(x.right,list)
          list.push({kind:'write',target:x.left.getText(sf),value:x.right.getText(sf),...pos(x)})
          return
        }
        if([K.AmpersandAmpersandToken,K.BarBarToken,K.QuestionQuestionToken,K.CommaToken].includes(k))gap(x,'short circuit or sequence')
      }else if(ts.isPostfixUnaryExpression(x)||ts.isPrefixUnaryExpression(x)){
        if([K.PlusPlusToken,K.MinusMinusToken].includes(x.operator)){
          expr(x.operand,list)
          list.push({kind:'write',target:x.operand.getText(sf),value:ts.tokenToString(x.operator),...pos(x)})
          return
        }
      }else if(ts.isPropertyAccessExpression(x)){
        if(x.questionDotToken)gap(x,'optional property')
        expr(x.expression,list);return
      }else if(ts.isAsExpression(x)||ts.isNonNullExpression(x)||ts.isTypeAssertionExpression(x)){
        expr(x.expression,list);return
      }else if(!(ts.isIdentifier(x)||ts.isLiteralExpression(x)||ts.isParenthesizedExpression(x)
          ||ts.isArrayLiteralExpression(x)||ts.isObjectLiteralExpression(x)||ts.isPropertyAssignment(x)
          ||ts.isShorthandPropertyAssignment(x)||[K.NullKeyword,K.TrueKeyword,K.FalseKeyword,K.ThisKeyword].includes(x.kind))){
        gap(x,'unsupported expression '+K[x.kind]);return
      }
      ts.forEachChild(x,c=>{if(c!==x.operatorToken)expr(c,list)})
    }
    function flow(x,paths){
      if(ts.isBlock(x)){
        for(const step of x.statements)paths=flow(step,paths)
        return paths
      }
      const out=[]
      for(const p of paths){
        if(p.end){out.push(p);continue}
        const effects=p.effects
        if(ts.isIfStatement(x)){
          expr(x.expression,effects)
          for(const yes of [true,false]){
            const st=yes?x.thenStatement:x.elseStatement
            const b={guards:[...p.guards,{...pos(x.expression),yes}],effects:[...effects]}
            out.push(...(st?flow(st,[b]):[b]))
          }
        }else{
          if(ts.isVariableStatement(x)){
            for(const d of x.declarationList.declarations){
              if(!ts.isIdentifier(d.name))gap(d,'destructure')
              expr(d.initializer,effects)
              effects.push({kind:'local',target:d.name.getText(sf),...pos(d)})
            }
          }else if(ts.isExpressionStatement(x))expr(x.expression,effects)
          else if(ts.isReturnStatement(x)||ts.isThrowStatement(x)){
            expr(x.expression,effects)
            const value=x.expression?.getText(sf)??'undefined'
            p.end={...pos(x),kind:ts.isThrowStatement(x)?'throw':'return',value,
              rejectionCandidate:ts.isThrowStatement(x)||value==='false'||value==='undefined'||value==='null'}
          }else gap(x,'unsupported statement '+K[x.kind])
          out.push(p)
        }
        if(out.length>256)throw new RangeError('too many syntactic branches')
      }
      return out
    }
    try{
      let paths=[{guards:[],effects:[]}]
      if(ts.isBlock(n.body))paths=flow(n.body,paths)
      else{
        expr(n.body,paths[0].effects)
        paths[0].end={kind:'return',...pos(n.body),value:n.body.getText(sf)}
      }
      for(const x of paths)if(!x.end)x.end={kind:'fallthrough',value:'undefined'}
      info.paths=paths
    }catch(e){if(!(e instanceof RangeError))throw e;gap(n,e.message)}
  }
  for(const n of sf.statements){
    if(n.modifiers?.some(m=>m.kind===K.ExportKeyword))result.exports.push({name:n.name?.text,default:n.modifiers.some(m=>m.kind===K.DefaultKeyword),...pos(n)})
    if(ts.isClassDeclaration(n)){
      if(n.heritageClauses||!n.name)result.unknown.push(pos(n))
      for(const m of n.members){
        if(ts.isConstructorDeclaration(m)||ts.isGetAccessor(m)||ts.isMethodDeclaration(m))
          entry(m,(n.name?.text??'?')+'.'+(m.name?.getText(sf)??'constructor'),K[m.kind])
        else if(!ts.isPropertyDeclaration(m)||m.initializer||ts.isComputedPropertyName(m.name))result.unknown.push(pos(m))
      }
    }else if(ts.isFunctionDeclaration(n))entry(n,n.name?.text??'default','function')
    else if(ts.isVariableStatement(n)){
      for(const x of n.declarationList.declarations){
        if(x.initializer&&(ts.isArrowFunction(x.initializer)||ts.isFunctionExpression(x.initializer)))entry(x.initializer,x.name.getText(sf),'function')
        else result.unknown.push(pos(x))
      }
    }else if(ts.isImportDeclaration(n))result.imports.push({...pos(n),module:n.moduleSpecifier.text})
    else if(ts.isExportDeclaration(n)){
      result.exports.push(pos(n))
      if(n.moduleSpecifier||!n.exportClause)result.unknown.push(pos(n))
    }else if(!ts.isTypeAliasDeclaration(n)&&!ts.isInterfaceDeclaration(n)&&!ts.isEmptyStatement(n))result.unknown.push(pos(n))
  }
  const known=new Set(result.entries.map(f=>f.id))
  for(const f of result.entries){
    if(result.entries.filter(x=>x.id===f.id).length!==1)f.unknown.push({why:'duplicate entry'})
    const owner=f.id.split('.')[0]
    for(const path of f.paths)for(const e of path.effects)if(e.kind==='call'){
      const target=e.callee.replace(/^this\./,owner+'.')
      e.possibleTarget=known.has(target)?target:known.has(target+'.constructor')?target+'.constructor':null
      if(!e.possibleTarget)f.unknown.push({why:'unresolved call',line:e.line,callee:e.callee})
    }
    f.status=f.unknown.length?'partial':'syntax-only'
  }
  result.status=result.parseErrors.length||result.unknown.length||result.imports.length||result.entries.some(f=>f.unknown.length)?'partial':'syntax-only'
  return result
}
const record={compiler:ts.version,compilerHash:sha(readFileSync(compiler)),reader:sha(readFileSync(fileURLToPath(import.meta.url))),
  scope:'syntax only, conditions may be infeasible. References may alias. No inference of business permission.',files:names.map(scan)}
writeFileSync(dest,JSON.stringify(record,null,2)+'\n',{flag:'wx'})
for(const f of record.files)console.log(f.status,f.entries.map(x=>x.id+' '+x.paths.length+(x.unknown.length?'?':'')).join(', '))
if(record.files.some(f=>f.status==='partial'))process.exitCode=3
