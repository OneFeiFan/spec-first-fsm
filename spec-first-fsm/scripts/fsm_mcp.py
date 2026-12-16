"""Local stdio endpoint. No network listener, path arguments, or project writes."""
import secrets
import sys
from collections import OrderedDict
from pathlib import Path
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mcp_explore as fsm
from mcp_explore import Alternative, Concept, Model, Name, Text

server = FastMCP(
    'spec-first-fsm',
    instructions=(
        '从原话建立小型候选状态机。base 也是猜想。先找同记录不同后果，再试一个能反驳它的解释。'
        '修改返回新 model_id，旧版仍在。只向负责人问一个会改变决定的问题，不把线索记成事实。'
        '服务仅在本次进程内保留最近 32 份模型。'
    ),
    log_level='WARNING',
)
models: OrderedDict[str, Model] = OrderedDict()
SCOPE = '仅限所列假设和路径。未列转移未知，不代表拒绝。未经业务确认。'
READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
BRANCH = ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                         idempotentHint=False, openWorldHint=False)


def load(token):
    if token not in models:
        raise ValueError('该模型不在本进程的最近 32 份中。用原输入或已取出的快照重新 create_model。')
    return models[token]


def reply(token, **fields):
    return dict(model_id=token, scope=SCOPE, **fields)


def save(m, **fields):
    token = secrets.token_hex(12)
    models[token] = m
    if len(models) > 32:
        models.popitem(last=False)
    return reply(token, **fields)


def revise(model_id, group, name, value=None):
    data = load(model_id).model_dump()
    if value is None:
        if name not in data[group]:
            raise ValueError('该版本没有这项候选，base 不能移除')
        del data[group][name]
    else:
        if data[group].get(name) == value.model_dump():
            raise ValueError('内容没有变化，沿用现有版本即可')
        data[group][name] = value.model_dump()
    return Model.model_validate(data)


@server.tool(annotations=BRANCH)
def create_model(model: Model) -> dict[str, Any]:
    """从原话建模。records 把经历状态名映射到系统当前记录，允许重名记录。steps 写动作和即时结果。assumption 写助手的额外假设。返回 base 的记录冲突和版本号。"""
    return save(model, **fsm.collisions(model, 'base'))


@server.tool(annotations=READ)
def find_indistinguishable_states(model_id: Name, hypothesis: Name = 'base') -> dict[str, Any]:
    """找可达、记录相同、同一串后续动作会产生不同结果的经历。返回冲突、候选极小组合和未经确认的历史线索。"""
    return reply(model_id, **fsm.collisions(load(model_id), hypothesis))


@server.tool(annotations=BRANCH)
def propose_concept(model_id: Name, name: Name, concept: Concept,
                    hypothesis: Name = 'base') -> dict[str, Any]:
    """新增或修订一个候选观察项，给全部状态赋值并注明来源。只有用户明确能取得才标 reported。查看还剩哪些冲突。"""
    m = revise(model_id, 'concepts', name, concept)
    return save(m, **fsm.collisions(m, hypothesis))


@server.tool(annotations=BRANCH)
def compare_hypotheses(model_id: Name, name: Name, alternative: Alternative) -> dict[str, Any]:
    """新增或替换一个候选规则。changes 只覆盖 base 的指定状态和动作，其他转移继承。返回两种做法最早产生不同结果的路径。"""
    m = revise(model_id, 'alternatives', name, alternative)
    return save(m, **fsm.impact(m, 'base', name))


@server.tool(annotations=READ)
def analyze_impact(model_id: Name, right: Name, left: Name = 'base') -> dict[str, Any]:
    """同步遍历两套假设的可达状态对，列出最短分歧、结果不同的边数和单侧未说明的动作。"""
    return reply(model_id, **fsm.impact(load(model_id), left, right))


@server.tool(annotations=READ)
def find_counterexample(model_id: Name, action: Name, expected_result: Text,
                        hypothesis: Name = 'base', record: Text | None = None) -> dict[str, Any]:
    """尝试推翻‘在此记录下做这个动作总会得到指定结果’。省略 record 时查所有可达状态。返回最短反例或未说明的范围。"""
    return reply(model_id, **fsm.counterexample(load(model_id), hypothesis, action, expected_result, record))


@server.tool(annotations=BRANCH)
def remove_assumption(model_id: Name, kind: Literal['concept', 'alternative'],
                      name: Name) -> dict[str, Any]:
    """在新版本撤掉一个候选概念或备选规则，重新列出待解决的冲突和场景。旧版仍可查询。"""
    m = revise(model_id, 'concepts' if kind == 'concept' else 'alternatives', name)
    return save(m, **fsm.pending(m))


@server.tool(annotations=READ)
def get_unresolved(model_id: Name, include_model: bool = False) -> dict[str, Any]:
    """汇总各假设、未区分的经历和覆盖缺口，推荐一个能区分规则的场景。include_model 可取出完整输入，用 create_model 分支重建。"""
    m = load(model_id)
    snapshot = {'model': m.model_dump()} if include_model else {}
    return reply(model_id, **fsm.pending(m), **snapshot)


if __name__ == '__main__':
    server.run(transport='stdio')
