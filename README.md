# Bub Tape Audit · Agent 工具调用记录核对器

一份会话记录里有 3 个工具调用、3 个结果，仍可能有一批少写了一个结果，另一批多写了一个。Bub Tape Audit 逐行检查保存的 JSONL 文件，输出有问题的步骤、行号和批内位置。

## 快速开始

使用 Python 3.10+ 标准库。直接运行以下命令即可复现两份样例和测试。

```bash
python tape_audit.py examples/interleaved.jsonl
python tape_audit.py examples/mismatch.jsonl
python -m unittest -v
```

| 样例 | 调用数 | 结果数 | 已配对 | 缺失 | 多余 | 已配对但结果未知 | 退出码 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [交错写入](examples/interleaved.jsonl) | 3 | 3 | 3 | 0 | 0 | 0 | 0 |
| [错配样例](examples/mismatch.jsonl) | 3 | 3 | 2 | 1 | 1 | 1 | 1 |

在错配样例中，第 1 行的 `step-a` 请求两个工具，第 5 行只返回一个结果。第 4 行的 `step-b` 中，第一个结果标为未知，第二个结果找不到对应调用。

## ✨ 改进点 (My Contributions)

- 将调用核对做成独立的只读 CLI。按 `meta.run_id` 跟踪待配对批次，处理不同步骤交错写入、结果逆序到达和同一 ID 再次发起调用。
- 按数组位置核对每个调用。报告将 `missing_result`、`extra_result` 和 `unknown_result` 分开计数，并给出从 1 开始的文件行号和批内位置。
- 逐行处理损坏数据，保留可读行的诊断，使用退出码区分配对异常与输入错误。报告只包含定位字段和统计值，省略工具参数、消息和结果正文。

## 核对自己的记录

运行 `python tape_audit.py session.jsonl`。建议使用写入已结束的文件快照，正在写入的批次可能暂时缺少结果。

每一行是一个 UTF-8 JSON 对象。以下两行构成一次完整的配对。

```jsonl
{"kind":"tool_call","meta":{"run_id":"r1"},"payload":{"calls":[{"id":"c1","name":"lookup","arguments":"{}"}]}}
{"kind":"tool_result","meta":{"run_id":"r1"},"payload":{"results":["done"]}}
```

每批调用对应同一 `run_id` 下的一批结果，数组位置从前往后对齐。若再次收到同一 ID 的调用，上一批待配对项计为缺失。未标注 `run_id` 的旧工具记录会报告 `missing_run_id`。空白行和其他类型的正常事件会跳过。

`paired` 表示有对应结果槽位。已配对的值若符合 `kind="unknown"` 且 `message` 为字符串的错误结构，会同时计入 `unknown`。有明确错误的结果也可以配对。单凭这些记录无法判断外部操作是否生效，工具本身只读取文件。

| 退出码 | 判定 |
| ---: | --- |
| 0 | 所有可识别的调用与结果配对，未发现异常 |
| 1 | 存在缺失、多余或未知结果 |
| 2 | 文件不可读、参数有误或存在无效行。遇到无效行时仍输出可读部分的报告 |

报告中的 `line` 对缺失项指向调用行，对多余或未知项指向结果行。未知项另带 `call_line`。若结果列表长度不符，位置按已有结果依次对齐，缺失项从尾部计数。仅凭位置无法判定中间哪一项曾被删除，也无法识别等长列表内部的顺序交换。

## 实现与许可

hft25 独立实现，采用 [MIT 许可证](LICENSE)。输入结构参考 Bub 的 [TapeEntry](https://github.com/bubbuild/bub/blob/5d93bcf5c77660c4fc6df8ce8e604a3c454546d5/src/bub/core/tape.py#L90) 和[默认上下文回放规则](https://github.com/bubbuild/bub/blob/5d93bcf5c77660c4fc6df8ce8e604a3c454546d5/src/bub/core/context.py#L23)。
