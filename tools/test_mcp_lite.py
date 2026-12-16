"""Targeted graph checks and one real MCP stdio conversation, no LLM needed."""
import asyncio
import json
from pathlib import Path
import sys
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'spec-first-fsm'
sys.path.insert(0, str(SKILL / 'scripts'))
import mcp_explore as f

EXAMPLE = json.loads((SKILL / 'assets/mcp/ticket.json').read_text(encoding='utf8'))
STEP = dict(source='已出馆', action='验票', target='在馆', result='放行')
CONCEPT = dict(values={'新票': '否', '在馆': '是', '已出馆': '是'}, source='假设可读取入馆记录')


class GraphChecks(unittest.TestCase):
    def test_common_suffix_and_unreachable(self):
        def edge(s, a, t, r='ok'):
            return dict(source=s, action=a, target=t, result=r)
        states = dict(i='start', p='X', q='X', a='Y', b='Z', hidden='X')
        edges = [edge('i', 'L', 'p'), edge('i', 'R', 'q'), edge('p', 'go', 'a'),
                 edge('q', 'go', 'b'), edge('p', 'loop', 'p'), edge('q', 'loop', 'q'),
                 edge('a', 'see', 'a', 'red'), edge('b', 'see', 'b', 'blue'),
                 edge('hidden', 'go', 'a', 'unreachable')]
        m = f.Model(initial='i', records=states, steps=edges, assumption='A', requirement='R')
        result = f.collisions(m, 'base')
        self.assertEqual(result['witness']['continuation'], ['go', 'see'])
        self.assertEqual(result['unreachable'], ['hidden'])
        self.assertEqual(result['collisions'], 1)
        self.assertEqual(f.counterexample(m, 'base', 'go', 'ok', 'X')['status'], 'holds_on_listed_paths')
        self.assertEqual(f.counterexample(m, 'base', 'go', 'ok', 'unknown')['status'], 'incomplete')

    def test_one_sided_action_is_not_denial(self):
        alt = dict(assumption='可换票', changes=[dict(STEP, action='换票')])
        m = f.Model(**EXAMPLE, alternatives={'A': alt})
        out = f.impact(m, 'base', 'A')
        self.assertEqual(out['status'], 'incomplete')
        self.assertEqual(out['first_gap']['missing'], 'left')
        self.assertIsNone(f.pending(m)['suggested_case'])

    def test_history_hint_must_survive_all_paths(self):
        graph = {'s': {'pay': ('a', 'ok'), 'gift': ('a', 'ok')}, 'a': {}}
        self.assertEqual(f.history_candidates(graph, 's', [('s', 'a')]), [])

    def test_impact_checks_changed_target_after_equal_output(self):
        alt = dict(assumption='离场即恢复资格',
                   changes=[dict(source='在馆', action='离馆', target='新票', result='离场')])
        m = f.Model(**EXAMPLE, alternatives={'A': alt})
        self.assertEqual(f.impact(m, 'base', 'A')['witness']['actions'], ['验票', '离馆', '验票'])

    def test_incomplete_and_conflicting_inputs(self):
        for model in [dict(EXAMPLE, steps=EXAMPLE['steps'] + [STEP]),
                      dict(EXAMPLE, initial='无此状态'),
                      dict(EXAMPLE, records={'新票': 'a', ' 新票': 'b'}),
                      dict(EXAMPLE, concepts={'x': dict(CONCEPT, values={'新票': '否'})}),
                      dict(EXAMPLE, alternatives={'base': dict(assumption='替换', changes=[STEP])}),
                      dict(EXAMPLE, steps=[dict(STEP, target='未知')])]:
            with self.assertRaises(ValueError):
                f.Model(**model)

    def test_multiple_minimal_explanations(self):
        keys = f.keys_for([['a', 'b'], ['a', 'c']], ['a', 'b', 'c'])
        self.assertEqual(keys, [['a'], ['b', 'c']])


def parameters(installed):
    if installed:
        import tomllib
        conf = tomllib.loads((Path.home() / '.codex/config.toml').read_text(encoding='utf8'))
        entry = conf['mcp_servers']['spec-first-fsm']
        assert entry.get('enabled', True)
        assert Path(entry['args'][-1]).resolve() == Path.home() / '.codex/skills/spec-first-fsm/scripts/fsm_mcp.py'
        assert Path(entry['command']).resolve() == Path(sys.executable).resolve()
        assert entry['args'][:-1] == ['-I', '-B', '-X', 'utf8']
        return StdioServerParameters(command=entry['command'], args=entry['args'])
    return StdioServerParameters(command=sys.executable,
                                 args=['-I', '-B', '-X', 'utf8', str(SKILL / 'scripts/fsm_mcp.py')])


async def conversation(installed):
    async with stdio_client(parameters(installed)) as (reader, writer):
        async with ClientSession(reader, writer) as client:
            await client.initialize()
            tools = {tool.name for tool in (await client.list_tools()).tools}
            seen = set()

            async def call(tool, **args):
                seen.add(tool)
                res = await client.call_tool(tool, args)
                assert not res.isError, res.content
                return res.structuredContent

            first = await call('create_model', model=EXAMPLE)
            original = first['model_id']
            assert first['status'] == 'missing_concept'
            assert any(h['action'] == '验票' and h['predicate'] == 'ever' for h in first['history_hints'])
            false = await call('find_counterexample', model_id=original, record='门外',
                               action='验票', expected_result='放行')
            assert false['actions'] == ['验票', '离馆', '验票'] and false['actual'] == '拒绝'
            check = await call('propose_concept', model_id=original, name='曾入馆', concept=CONCEPT)
            assert check['status'] == 'needs_evidence' and check['reported_keys'] == []
            known = await call('propose_concept', model_id=check['model_id'], name='曾入馆',
                               concept=dict(CONCEPT, availability='reported', source='合成例子设有闸机入场记录'))
            assert known['reported_keys'] == [['曾入馆']] and known['unresolved_pairs'] == 0
            alt = await call('compare_hypotheses', model_id=known['model_id'], name='允许再入',
                             alternative=dict(assumption='可重复入馆', changes=[STEP]))
            branch = alt['model_id']
            assert alt['witness']['results'] == ['拒绝', '放行']
            same = await call('analyze_impact', model_id=branch, right='允许再入')
            assert same['witness'] == alt['witness'] and same['differing_edges'] == 1
            split = await call('find_indistinguishable_states', model_id=branch, hypothesis='允许再入')
            assert split['collisions'] == 0
            before = await call('get_unresolved', model_id=branch, include_model=True)
            assert before['suggested_case']['actions'] == false['actions']
            assert before['model']['requirement'] == EXAMPLE['requirement']
            after = await call('remove_assumption', model_id=branch, kind='concept', name='曾入馆')
            assert after['checks']['base']['unresolved_pairs'] == 1
            snapshot = await call('create_model', model=before['model'])
            assert snapshot['unresolved_pairs'] == 0
            review = await call('get_unresolved', model_id=original)
            assert not review['differences'] and review['checks']['base']['unresolved_pairs'] == 1
            invalid = await client.call_tool('get_unresolved', {'model_id': 'missing'})
            assert invalid.isError
            assert seen == tools and len(seen) == 8
            print('MCP stdio OK', len(seen), 'tools', first['status'], check['status'], known['status'],
                  json.dumps(before['suggested_case'], ensure_ascii=False))


if __name__ == '__main__':
    if '--stdio' in sys.argv:
        asyncio.run(asyncio.wait_for(conversation('--installed' in sys.argv), 35))
    else:
        unittest.main()
