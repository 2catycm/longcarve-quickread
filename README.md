# 观澜 · 量子波动速读（quickread）

把一篇长文压成一条**能一路回溯到原文**的阶梯，而不是把摘要再总结几遍。

```bash
longcarve-quickread ladder paper.md          # 六层，带每层覆盖率的报告
longcarve-quickread ladder paper.md --level 2 # 只看某层
longcarve-quickread check paper.md           # 不变量机检；违例 exit 1
longcarve-quickread expand paper.md L1:L0:b2:s0   # 某个节点背后的原文
```

## 它压成什么

```
L0 源块（段落以空行结尾，不以换行结尾）→ L1 段内核心句（nucleus 保留，satellite 标注降级）
        → L2 段落间关系（PDTB sense），连续同关系合并成运行段，每个 nucleus 只属于一段
        → L3 每节只剩本节主张（比例预算 25%，至少 2 段）
        → L4 每节一条主张，按原序拼接
        → L5 标题（仍是原文 token）
```

`ladder` 会打印每层覆盖了源文多少字节：

```
L0  nodes=  7  chars=   801  covers= 38.6% of source
L1  nodes= 15  chars=   385  covers= 36.4% of source
L2  nodes=  9  chars=   597  covers= 28.3% of source
L3  nodes=  2  chars=   181  covers= 16.7% of source
L4  nodes=  1  chars=   184  covers= 16.3% of source
L5  nodes=  1  chars=   31  covers=  0.0% of source
```

覆盖率只减不增，`check` 会验证这一点；一旦高层"凭空多出"内容，它直接失败。

## 在真论文上跑

样例全绿说明不了什么，所以测试里有一组会指向真实语料：

```bash
QUICKREAD_HOST=/path/to/latex/project python3 -m pytest -q tests/test_host_corpus.py
```

它只断言三条对任何输入都必须成立的性质——可溯、单调、默认摘录。没有语料时它
**大声 skip**，不会假装通过。第二节那五个结构性 bug（段落按行切、运行段边界重复、
L3 跨级投影、拼接凭空造宽度、摘要复述 spine）全是这组测试第一次指到真稿时打出来的。

## 三个设计决定

1. **一次解析，多次投影。** 不是 re-summarize：所有层级都是同一份 discourse 结构上的裁剪，误差不复合。
2. **默认 extractive。** 输出的每个字都来自原文切片，所以"这是不是原文说的"永远可查。接入 LLM 改写时必须标 `generative: true`，并保留 `src`。
3. **satellite 只降级不删除。** 举例、解释、让步这些句子被移出主干但仍然存在，`expand` 能立刻找回来——删了什么因此是可枚举的事实。

理论依据、六条不变量与反模式见 [DESIGN.md](DESIGN.md)。

## 安装

```bash
make plugin-install PLUGIN=quickread     # 在 LongCarve 项目里
```

插件登记在 `plugins/catalog.json`，数据仍归宿主仓（本插件不写任何项目文件）。

## 测试

```bash
python3 -m unittest discover -s tests
```

10 个用例，覆盖可溯性、单调性、satellite 不丢、幂等、默认不发明、关系覆盖与 CLI 契约。
