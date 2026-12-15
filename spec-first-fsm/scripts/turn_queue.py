"""Compile a conditional, bounded queue with a single entitlement and reusable participant identities."""
from pathlib import Path
import argparse,json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from spec_only import keys,require,label,digest
from contrast import read

def eq(x,y):return ['eq',x,y]
def no(x):return ['not',x]
def allof(*items):return ['and',*items] if len(items)>1 else items[0]
def anyof(*items):return ['or',*items] if len(items)>1 else items[0] if items else False
def member(values,field='$phase'):
    return ['one_of',field,*values] if len(values)>1 else eq(field,values[0]) if values else False

def compile_turns(cfg,prior):
    keys(cfg,'title people ticks closed_action origin source resource labels subject inside outside',
         'hold_queue entry_text close_text')
    persons=cfg['people']
    limit=cfg['ticks']
    require(isinstance(persons,list) and all(map(label,persons)) and len(persons)==3 and
            persons[0]==persons[2] and persons[1]!=persons[0],'此模板仅处理甲、乙、甲三轮资格')
    require(type(limit)is int and 1<=limit<=4,'有效期为 1 到 4 个离散时段，超过范围须另建模型')
    hold=cfg.get('hold_queue',False)
    require(type(hold) is bool and cfg['subject'] not in persons and all(map(label,persons+[cfg['subject'],cfg['resource']])),
            '需要写明一个独立的现场申请人、两位排队人和领取对象')
    require(set(cfg['labels'])=={'same','strict','inclusive','lost'} and
            all(map(label,cfg['labels'].values())),'请写清四种策略')
    b=prior['brief']
    require(digest(b)==prior['seal'] and b['name']==cfg['title'] and b['sources']['S']['text']==cfg['source']
            and b['scope']==dict(inside=cfg['inside'],outside=cfg['outside']) and
            b['sources']['P']['assumed'] and b['contact'] in ('exposed','unseen') and
            b['basis']==cfg['origin'] and cfg['closed_action'] in b['sources']['P']['text'],'缺同版先验记录')
    require('Config' in b['sources'] and b['sources']['Config']['assumed'] and
            b['sources']['Config']['text']==digest(cfg),'先验记录必须以 Config 假设绑定完整配置摘要')
    m={k:b[k] for k in ('name','version','scope','questions','sources')}
    rounds=range(1,4)
    active=lambda i,n:f'offer{i}age{n}'
    queued=lambda i:f'queue{i}' if i<=3 else 'exhausted'
    slots=lambda i:[active(i,t) for t in range(limit+2)]
    granted=['used','atBoundary','walkIn']
    ids=[queued(i) for i in rounds]+[x for i in rounds for x in slots(i)]+['exhausted',*granted]
    live=no(eq('$connection','down'))
    unspent=no(member(granted))
    tie=member([active(i,limit) for i in rounds])
    late=member([active(i,limit+1) for i in rounds])
    timely=allof(no(late),anyof(no(tie),eq('$rule','inclusive')))
    m.update(context={},invariants={},state=dict(phase=ids,connection=['online','down','back'],
             open=[True,False],rule=list(cfg['labels'])),
             initial={'from':['S','P'],'test':allof(eq('$phase',queued(1)),eq('$connection','online'),'$open')},
             relations={'R':{'from':['S','P'],'vars':['phase','connection','open','rule'],
                 'meaning':'一项资格，三次可发邀请。等待、被叫、使用和整点领用分开。有效期按离散服务时间推进。每场固定一项核验政策，恢复后能否忘记轮次是待比较的故障。'}},
             operations={},goals={},finite_reason='一项可用资格、三轮、每轮有限时段、一次中断、截止后不能重新开放。使用次数另以检查成功事件的方式审查。')
    if 'Config' in b['sources']:m['relations']['R']['from'].append('Config')
    acts={}
    def op(name,title,guard,changes,post,yes,mode=None):
        accepted={'id':'Do'+name,'from':['R','P'],'when':guard,'decision':'allow','writes':changes,'post':post}
        if mode:accepted['effect']=mode
        m['operations'][name]=[accepted,{'id':'No'+name,'from':['R','P'],'when':no(guard),'decision':'deny'}]
        acts[name]={'op':name,'text':title,'input':{},'reply':{'allow':yes,'deny':'未办理'}}
    def update(name,title,guard,change,yes):
        op(name,title,guard,['phase'],change,yes)
    def move(pairs):
        return anyof(*(allof(member(a),eq('^phase',dest)) for a,dest in pairs))
    def phase(value):return eq('^phase',value)
    active_set=member([x for i in rounds for x in slots(i)])
    update('issue','按顺序发出下一张邀请',allof(live,member([queued(i) for i in rounds])),
           move([([queued(i)],active(i,0)) for i in rounds]),'发出邀请')
    update('tick','服务端时钟前进一格',allof(active_set,no(late)),
           move([([active(i,t)],active(i,t+1)) for i in rounds for t in range(limit+1)]),'时间推进')
    update('expire','处理过号',allof(live,active_set,no(timely)),move([(slots(i),queued(i+1)) for i in rounds]),'资格转入下一阶段')
    for n in rounds:
        allowed=[]
        for i in rounds:
            if i<n or persons[i-1]!=persons[n-1]:continue
            version=True if i==n else anyof(eq('$rule','same'),allof(eq('$rule','lost'),eq('$connection','back')))
            allowed.append(allof(member(slots(i)),version))
        guard=allof(live,timely,anyof(*allowed))
        update('take'+str(n),persons[n-1]+'点击第'+str(n)+'轮邀请里的确认',guard,
               anyof(allof(tie,phase('atBoundary')),allof(no(tie),phase('used'))),'取得'+cfg['resource'])
        update('decline'+str(n),persons[n-1]+'点击第'+str(n)+'轮邀请里的放弃',guard,
               move([(slots(i),queued(i+1)) for i in rounds]),'当前轮资格被放弃')
    available=member(['exhausted']) if hold else member([queued(i) for i in range(1,5)])
    update('scan',cfg.get('entry_text',cfg['subject']+'从现场入口申请'),allof(live,'$open',available),
           phase('walkIn'),'取得'+cfg['resource'])
    op('close',cfg.get('close_text','到报名截止时刻'),'$open',['open'],no('^open'),'不再接受新的现场申请')
    op('crash','设备离线',allof(eq('$connection','online'),unspent),['connection'],eq('^connection','down'),'中断')
    op('resume','恢复连接',no(live),['connection'],eq('^connection','back'),'已恢复')
    op('idle','等候，未安排处理',allof(live,unspent),[],True,'没有进展','same')
    def goal(key,kind,**kwargs):
        m['goals'][key]={'from':['H'+key],'kind':kind,**kwargs}
    def forbid(key,guard,ops,target=True):goal(key,'forbid',when=guard,via=ops,target=target)
    taking=['take'+str(i) for i in rounds]
    previous=member(slots(2)+slots(3))
    forbid('OldConfirm',previous,['take1'])
    forbid('OldDecline',previous,['decline1'])
    forbid('AfterDeadline',late,taking)
    forbid('StopAtTie',tie,taking)
    goal('TakeAtTie','reach',target=member(['atBoundary']))
    goal('Next','recover',where=member([queued(2)]),target=member(slots(2)))
    goal('AfterCrash','recover',where=no(live),target=eq('$connection','back'))
    forbid('Repeat',member(granted),taking+['scan'])
    forbid('Order',member([queued(1)]+slots(1)),['issue'],member(slots(2)+slots(3)))
    if 'Priority' in b['predictions']:
        forbid('Priority',member([queued(i) for i in rounds]),['scan'])
    return m,acts

if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('config',type=Path)
    cli.add_argument('prior',type=Path)
    cli.add_argument('--out',type=Path,required=True)
    a=cli.parse_args()
    try:
        cfg=read(a.config)
        model,events=compile_turns(cfg,read(a.prior))
        a.out.mkdir(parents=True,exist_ok=False)
        for key,value in [('model',model),('actions',events),('configuration',{'input':digest(cfg),'prior_bound':'Config' in model['sources']})]:
            (a.out/(key+'.json')).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        print('conditional only',len(model['state']['phase']),'stages',len(events),'events')
    except (KeyError,TypeError,ValueError,AttributeError,IndexError,OSError) as exc:sys.exit('模板输入无效。'+str(exc))
