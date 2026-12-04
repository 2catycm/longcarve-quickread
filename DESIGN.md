# 量子波动速读 · quickread

> 一个国王搜集天下书，编成四部；四部压成一部；一部压成一章；一章压成一句；最后压成一个字。
> 这个故事的问题不是"一个字"太狠，而是**中间每一级都没有留下谁删了什么**。

## 1. 为什么"再总结一遍"是错的

最直觉的实现是把摘要喂给下一轮摘要。这条路有三处结构性缺陷：

1. **误差复合。** 第 k 级看到的不是原文，是第 k−1 级的模型输出。每级的幻觉、丢主语、换措辞都被下一级当作事实。
2. **不可回溯。** 第 5 级出现一句错话，你无法判断它是原文、是第 2 级的曲解，还是第 4 级的编造。
3. **没有不变量。** 没有任何量在层级之间必须遵守，所以"压缩"与"重写"无法区分。

本插件的替代方案只有一条：**一次解析，多次投影（parse once, project many）**。同一份 discourse 结构上做单调裁剪，每一级是上一级的子集，误差不复合。

## 2. 这套裁剪的理论来源（四层，按"最深刻"排序）

**结构层 —— RST 与意图结构。** Mann & Thompson (1988) 的修辞结构理论把文本组织成 nucleus（承担作者主意的部分）与 satellite（支撑、例证、让步）。Marcu (2000) 把"RST 树上的 summarization"形式化为约束满足问题，结论是：**删除 satellite 是有理论的压缩，删除 nucleus 是改写**。Grosz & Sidner (1986) 进一步说明话语结构服务于意图结构，attention 状态决定什么可以省略。Hobbs (1985) 给出连贯性的关系解释。

> 这正是本插件 L1 的唯一规则：nucleus 保留，satellite 降级但**不删除**（它留在树里，可以被 expand 找回）。所以"删了什么"始终是一个可枚举的事实。

**关系层 —— PDTB。** Prasad et al. (2018, PDTB 3.0) 证明段落间的关系是可枚举的有限集合（Temporal / Contingency / Comparison / Expansion 四个 sense 类，向下细分），并且显式连接词与隐式关系可以分别标注。关系有限，才可能被"压缩成标签"——L2 不做文本压缩，它把一串 nucleus 变成 `[contrast×3]` 这样的**关系运行段**，相同的相邻关系合并成一段。这是把"这一段在论证什么"从句子级提升到论证级，而不是删句。


**实现边界：只做显式关系。** L2 只在有显式连接词（because、however、therefore 等）或标点信号时给 PDTB sense；没有显式标记的相邻 nucleus 一律记 `continuation`，不猜隐式关系。隐式关系标注（PDTB 的 implicit relations）是独立的计算语言学问题，需要标注数据和模型；本插件不声称解决它。读者若需要隐式关系，应 `expand` 回原文，或接一个独立的 implicit-relation annotator。代价是英文段落可能得到大量 `continuation`（#88：`07_related_work` 的 L1 保留率 95.9%），但每个标签仍对应一个可审计的显式信号，不是模型猜测。

**目标函数 —— Information Bottleneck 与 MDL。** Tishby, Pereira & Bialek (1999) 把压缩写成 `min I(X;T) − β·I(T;Y)`：T 是压缩表示，X 是原文，Y 是任务相关变量。这条式子的价值在于它说清了"压到多少算够"：**β 是读者的耐心，不是文本的属性**。Rissanen 的 MDL 给出互补视角：一个好摘要 = 更短的码 + 更短的"用码重建"的描述。

于是"只剩一个字"不是终点，而是 β→∞ 的**退化边界**：此时 I(X;T) 极小，I(T;Y) 也一起塌掉——寓言的教训恰恰是"极限不可取"，而不是"极限最优雅"。

**边界层 —— 事实一致性。** 近年 factuality 工作（如 SummaC 一类的 NLI 式一致性检验）反复证明：摘要的主要失败模式不是"不够简洁"，而是"简洁得不像原文"。本插件的应对是把"不发明"变成默认：所有层级默认 **extractive**，文本永远是原文的切片拼接；一旦接入 LLM 改写，节点必须标 `generative: true`，并且 `expand` 仍然指向其来源字节——生成式是可选的一层天花板，不是地基。

## 3. 六条不变量（可机检，写在 `check` 里）

| 不变量 | 含义 | 违反的后果 |
| --- | --- | --- |
| **可溯** | 每个节点的 `src` 是原文区间，`text` 能在区间里找到 | 出现无法定源的句子 |
| **单调** | 层级越高，覆盖的源字节只减不增 | 高层"凭空多出"内容 |
| **核保留** | satellite 只降级不删除，仍可 expand | 论证被悄悄改写 |
| **关系闭合** | L2 的每个运行段覆盖其全部 nucleus | 关系标签覆盖不到它声称的范围 |
| **幂等** | 同一输入两次运行的 sha 相同 | 结果不可复现、diff 无意义 |
| **默认不发明** | 除标记 `generative` 的节点外，输出词必须是原文词 | 幻觉冒充摘要 |

`quickread check` 会逐条验证可溯、单调、默认不发明；其余三条由测试覆盖。

## 4. 层级定义

```
L0  源块（标题 / 段落 / 列表项），带字节偏移。段落以空行结尾，不以换行结尾
L1  段内句子：nucleus 保留，satellite 标记降级（证据、解释、冗余重述）
L2  相邻 nucleus 的关系标签（PDTB sense），连续同 sense 合并为运行段；每个 nucleus 只属于一段
L3  每节只留本节的主张运行段（标题词命中 / 结论句 / 首句），比例预算 25%（至少 2）
L4  每节取一条主张（spine 里第一条可回溯句子），按原序拼接
L5  标题：源文中出现过的最高频实词（仍为原文 token）
```

L4 之所以按**原序**拼接而不是按分数排序：论证的顺序本身携带信息（因果、让步、反驳），打乱顺序就是换了一个论证。

每一级只投影**下一级**，不跨级。`tests/test_host_corpus.py` 在真论文上验证这一点：它会在任何输入上失败，而不是只在样例上通过。

## 4b. 真语料第二轮：五个只有真稿才打得出来的 bug

样例全绿说明不了什么。把梯子指向 `longcarve-report` 的 9 个 section 之后，一次找出五个结构性缺陷，每一个都是"不变量检查 + 单调性测试"抓到的，不是靠读摘要时的感觉：

1. **段落是按行切的。** LaTeX 作者习惯一句一行，于是"段落"等于一个句子，L1 的 RST 判定根本没有可判的余地——L1 在 9 个真实 section 上的保留率是 91–98%，也就是没压缩。段落必须以空行结尾，这是一条排版事实，不是模型判断。
2. **关系运行段带边界重复。** 新建运行段时同时塞进"上一个 nucleus"和"当前"，导致每个边界句出现在两段里，L2 会比 L1 更长。
3. **L3 投影 L1 而非 L2。** 与早先 L4-from-L1 同一类错误：跨级投影让上一级覆盖量反超下一级，单调性违例。修法同一条——每一级只投影下一级。
4. **joiner 凭空造宽度。** 拼接时插入的空格是原文没有的字符，足以让 L2 测量上比 L1 长一个字节级；关系标签曾经被渲染成 `[sense×N] … → …`，那是改写而非摘录，可溯性检查直接判死。关系是**标签**，正文必须逐字拼接。
5. **L4 复述半篇稿子。** 按 spine 取 5 个节点等于把 L3 的 78% 又抄了一遍，读起来像第二稿；改为每节只取一条主张（spine 的第一个可回溯句子），07_related_work 从 2818 字符降到 482。

现在 `07_related_work.tex`（12438 字节）的阶梯是：21250 → 10408 → 7799 → 3618 → 482 → 26（非空白字符，含标题行）。每一级都 `check` 通过。


## 5. 与 LongCarve 的关系

摘要不是文档，是**派生卡片**，因此必须带两样东西：`derived_from`（指向源节点）与 `validated_against`（源文件的 blob sha）。源文件一变，所有下游层级立刻 `stale`——这与 `design/agent-channels.md` 里"摘要是有 staleness 的派生视图，不是原文"是同一条规则。把 quickread 的输出写进卡片时，应当只写引用与该级的 sha，不写"最终结论"，否则卡片会变成第二个真相源。

## 6. 反模式

- **L1 就用 LLM 摘要。** 后面每一级都建在幻觉上，且不可回溯。
- **把压缩率当 KPI。** 压得越狠越像寓言里的那个国王：只剩一个字，也没人知道对不对。
- **层级不记 sha。** 无法判断"这条摘要是对哪一版原文成立的"。
- **让模型兼任分段与关系判定。** 分段、偏移、单调性是确定性工作，应当由代码固化；模型只处理"这句话是 nucleus 还是 satellite"这类真歧义。这是自动快慢架构：规则吃高频，模型吃新颖。

## 7. 参考文献

- Mann, W. C. & Thompson, S. A. (1988). Rhetorical Structure Theory: Toward a functional theory of text organization. *Text* 8(3).
- Marcu, D. (2000). *The Theory and Practice of Discourse Parsing and Summarization*. MIT Press.
- Grosz, B. & Sidner, C. (1986). Attention, intentions, and the structure of discourse. *Computational Linguistics* 12(3).
- Hobbs, J. (1985). On the coherence and structure of discourse. CSLI Report 85-37.
- Prasad, R. et al. (2018). The Penn Discourse Treebank 3.0 Annotation Manual. LREC.
- Tishby, N., Pereira, F. & Bialek, W. (1999). The information bottleneck method. *Allerton*.
- Rissanen, J. (1978). Modeling by shortest data description. *Automatica* 14(5).
- Hearst, M. (1997). TextTiling: Segmenting text into multi-paragraph subtopic passages. *Computational Linguistics* 23(1).
