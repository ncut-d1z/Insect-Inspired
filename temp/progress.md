# 当前研究进度

## RUN-0015 续研

最近有效检查点为 CP-0015。RUN-0015 已从 CP-0016 归档的增量继续。原队列首批 128 篇已登记，新增 2,301 篇规范文献和 7,875 条引文边。首批回读时的下一篇为 Wang2017b。各批次计数和最新续研位置见[队列索引](reports/RUN-0015-next-frontier.json)，[首批回读](validation/run15-canonical-00001-00128-readback.json)保留提交号和文件 SHA-256。按索引恢复完整工单列表可运行 `python -B scripts/run15_resume.py --materialize /tmp/run15-frontier.json`。

## CP-0016

2026-11-29T13:31:24.648707Z。CP-0016 已按实际预算到期归档，最近有效检查点为 CP-0015。下一游标为 Yang2003。[阶段报告](reports/P3-P6-CP0016.md)

## CP-0015

2026-11-29T05:43:43.118644Z。P3–P6 继续开放。下一游标为 Marusic2002。[研究与缺口](reports/P3-P6-CP0015.md)

## CP-0014

2026-11-29 07:03 UTC+8。已通过数据验收，P3–P6 持续开放。已入库 2,620 篇母文献的检索进度，下一游标为 `TempWR11c9dcfcbbeaf4c3a9cbea`。[本轮研究及缺口](reports/P3-P6-CP0014.md) · [检查点](snapshots/checkpoints/CP-0014.json)

## CP-0013

2026-11-28T18:20:30.577807Z。CP-0013 待完成验收，最近通过验收的是 CP-0012。P3–P6 继续开放。已查原队列 2,620 篇，原有版本疑义 65 条已复核，32 条待核实。[阶段报告](reports/P3-P6-CP0013.md) · [检查点](snapshots/checkpoints/CP-0013.json)

## CP-0012

2026-11-28T11:02:49.832828Z。P3–P6 部分完成。累计 7,821 篇、37,207 条边和 63 条合格主张。下一批待展开 2,620 篇。

[阶段报告](reports/P3-P6-CP0012.md) · [检查点](snapshots/checkpoints/CP-0012.json) · [远端回读](validation/cp12-post-push.json)

## CP-0011

SCOPE-0001 / RUN-0009 / CP-0011，已通过检查点验收。P3–P6 部分完成，递归闭包仍开放。

5,177 条 Work、5,226 个 Version、31,932 条引文边、63 条合格主张。新增 79 篇书目，3 篇摘要概述，新增合格科学主张 0 条。未解析引文出现项 124,353 条，未结任务 131,884 个。

[阶段报告](reports/P3-P6-CP0011.md) · [检查点](snapshots/checkpoints/CP-0011.json) · [后置同步凭据](validation/cp11-post-push.json)
