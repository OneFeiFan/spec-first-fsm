"""Boolean permission constraints. Keep the raw product, including excluded inputs."""
from itertools import combinations, product

from premises import Limit
from spec_only import require


def _bit_pattern(rows, i):
    run = 1 << i
    unit = ((1 << run)-1)<<run
    pattern = unit
    length = 2*run
    while length<rows:
        pattern |= pattern<<length
        length *= 2
    return pattern


def cells(x):
    while x:
        q = x & -x
        yield q.bit_length()-1
        x ^= q


def holds(r, facts, choices):
    """Ordinary truth evaluation for replay, independent of the bit-vector encoding."""
    def term(a):
        return (facts if a['kind']=='fact' else choices)[a['name']]==a['positive']
    cond = (any if r['join']=='any' else all)(term(a) for a in r['terms'])
    out = choices[r['action']]==r['allow']
    if r['direction']=='necessary':
        return not out or cond
    return not cond or out


class Product:
    def __init__(self,rules,b):
        self.rules = rules
        self.b = b
        self.facts = sorted({a['name'] for r in rules for a in r['terms'] if a['kind']=='fact'})
        self.ops = list(dict.fromkeys([r['action'] for r in rules]+[t['name'] for r in rules
                                  for t in r['terms'] if t['kind']=='may']))
        n, k = len(self.facts),len(self.ops)
        if n>8 or k>8 or n+k>14 or len(rules)>64:
            raise Limit('事实和动作分别最多 8 种，合计最多 14 种，最多 64 条语句')
        rows = 1 << (n+k)
        b.check(rows)
        self.all = (1<<rows)-1
        self.width = 1<<k
        self.block = (1<<self.width)-1
        self.actions = {name:_bit_pattern(rows,i) for i,name in enumerate(self.ops)}
        self.atoms = {name:_bit_pattern(rows,i+k) for i,name in enumerate(self.facts)}
        self.tests = {}
        self.feasible = self.all
        self.causes = {}
        for r in rules:
            b.check(1+len(r['terms']))
            any_of = r['join']=='any'
            condition = 0 if any_of else self.all
            for t in r['terms']:
                flag = (self.actions if t['kind']=='may' else self.atoms)[t['name']]
                if not t['positive']:
                    flag ^= self.all
                condition = condition|flag if any_of else condition&flag
            out = self.actions[r['action']]
            if not r['allow']:
                out ^= self.all
            a,c = (out,condition) if r['direction']=='necessary' else (condition,out)
            self.causes[r['id']] = a
            allowed = self.all ^ (a & ~c)
            self.tests[r['id']] = allowed
            self.feasible &= allowed

    def decode(self,i,keep):
        self.b.check(1+len(self.rules))
        facts = {k:bool(i & (self.width<<n)) for n,k in enumerate(self.facts)}
        choices = {k:bool(i & (1<<n)) for n,k in enumerate(self.ops)}
        broken = [r['id'] for r in self.rules if not holds(r,facts,choices)]
        require(not set(broken).intersection(keep),'规则赋值重放失败')
        return dict(facts=facts, permissions=choices, violates=broken)

    def core(self, cube):
        """One inclusion-minimal inconsistent set under a partial factual assignment."""
        def joint(keep):
            self.b.check(len(keep)+1)
            z = cube
            for key in keep:
                z &= self.tests[key]
            return z
        current = list(self.tests)
        require(not joint(current),'仅对排除的事实组合查冲突')
        for sid in self.tests:
            trial = [k for k in current if k!=sid]
            if not joint(trial):
                current = trial
        restored = {}
        for sid in current:
            trial = [k for k in current if k!=sid]
            witness = joint(trial)
            require(witness,'冲突子集不是包含极小的')
            restored[sid] = self.decode(next(cells(witness)),trial)
            require(sid in restored[sid]['violates'],'恢复见证应反对删去的原句')
        return dict(rules=current,remove_one=restored)

    def forbidden(self):
        """All minimal partial assignments excluding every completion, even across actions."""
        holes = []
        masks = []
        for size in range(len(self.facts)+1):
            for subset in combinations(self.facts,size):
                for vals in product((True,False),repeat=size):
                    self.b.check(1+size+len(masks))
                    cube = self.all
                    for k,yes in zip(subset,vals):
                        q = self.atoms[k]
                        cube &= q if yes else self.all^q
                    if self.feasible & cube or any(not cube & ~earlier for earlier in masks):
                        continue
                    masks.append(cube)
                    holes.append(dict(when=dict(zip(subset,vals)),**self.core(cube)))
        return holes

    def scenarios(self):
        """Rows carry joint outcomes, including permissions not singled out by any sentence."""
        width = self.width
        for i in range(1<<len(self.facts)):
            self.b.check()
            place = (self.feasible >> (i*width)) & self.block
            facts = {name:bool(i & (1<<j)) for j,name in enumerate(self.facts)}
            yield i,facts,place

    def probes(self):
        """For each permission prefer two worlds differing only in that permission."""
        best, achievable, total = {},0,0
        contexts = {}
        for i,facts,place in self.scenarios():
            total+=1
            if not place:
                continue
            achievable+=1
            signature = {}
            for j,name in enumerate(self.ops):
                self.b.check(2)
                flag = self.actions[name]&self.block
                pos,neg = place&flag,place&~flag
                if not (pos and neg):
                    signature[name] = bool(pos)
                    continue
                signature[name]=None
                # A mask flips truth of a fixed set of actions. Keep a common
                # input and never smuggle a change in a second condition.
                other = [a for a in range(len(self.ops)) if a!=j]
                prior = best.get(name)
                won = False
                for distance in range(len(other)+1):
                    rank = (distance, i.bit_count(),i)
                    if prior and prior[0]<=rank:
                        break
                    for combo in combinations(other,distance):
                        delta = (1<<j) | sum(1<<a for a in combo)
                        for x in cells(neg):
                            self.b.check()
                            y = x^delta
                            if pos & (1<<y):
                                yes = self.decode(i*self.width+y,self.tests)
                                no = self.decode(i*self.width+x,self.tests)
                                changed = [a for a in self.ops if yes['permissions'][a]!=no['permissions'][a]]
                                require(len(changed)==distance+1 and name in changed and yes['facts']==no['facts'],
                                        '待确认的两套解释必须同一现场')
                                best[name]=(rank,dict(action=name,when=facts,yes=yes['permissions'],no=no['permissions'],
                                                     coupled=[x for x in changed if x!=name]))
                                won = True
                                break
                        if won:
                            break
                    if won:
                        break
            contexts[str(i)]=dict(when=facts,permission=signature,combinations=place.bit_count())
        order = {k:i for i,k in enumerate(self.ops)}
        ranking = sorted(best,key=lambda k: (best[k][0][0],order[k]))
        return dict(contexts=contexts,product=total,excluded=total-achievable,
                    possible=achievable,questions=[best[k][1] for k in ranking])
