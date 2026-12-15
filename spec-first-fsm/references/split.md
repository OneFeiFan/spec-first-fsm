# 两个状态看起来一样，处理结果却不同

先确认引用的材料是不是在谈同一件事。日期不同的规定、转述、故意保留的两套方案、真实的随机结果，都不能强行解释成业务缺字段。需要判断每一笔为什么不同，又有决策前已知的材料时，用 [split_cases.py](../scripts/split_cases.py) 补查。

```powershell
python -I -B -X utf8 scripts/split_cases.py assets/premises/copies.json --out distinctions.json
```

[示例](../assets/premises/copies.json)中，办公室允许员工领资料副本。总量没变，有的人可以再领，有的人不可以。只按眼前是否还有纸判断会漏掉什么？

- basis 说明资料和比较口径，decision 只描述一个结果，stage 为 prior 或 observed。业务先验与实现观察分文件。每条 records 写 id、source、values、outcome。字段含义由 fields 中的 meaning 说明。用标准化的布尔量、整数或短文本。缺失资料请先核对，不给它编一个值。
- use 为 known 的是旧模型已用信息。candidate 是做出该决定之前确实能取得的额外事实。unavailable 是结果才有的字段或此人无权看到的信息。不要把流水号、结果的别名、未来信息或事后读到的代码塞进候选。多看一项事实会改变处理条件时，先把观察动作写进模型。
- 程序找出旧模型中不能区分、结果不同的所有成对例子。在每一对里至少要有一个新增字段不同，才可能解释差别。suggestions 给出能区分全部冲突对、所需字段最少的所有并列组合。essential 为每项保留一对证据。没有足够区分的字段时退出 1，先检查 indistinguishable。退出 3 是未算完。no_witness 表示当前样例之间没有矛盾。
- 无论有几个最小解，都要试着让两个经常一起变化的条件只变其中一个。优先使用已有独立例子。缺证据才增加一组可实现的对照。结果不同就修订，结果未给就作为候选追问。两项相关只在这组资料里成立，不意味着其中任一项是用户授权的必要条件。
