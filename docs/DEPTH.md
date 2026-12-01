# 业务模块与运行边界

## 功能模块

| 模块 | 业务模块 | 功能 | 核心代码 | 单元测试 |
|---|---|---|---|---|
| M1 | sowing_window | 解析请求、约束与可检索词 | `src/seedpass/sowing_window/interpretation.py` | `tests/test_sowing_window.py` |
| M2 | accession_editions | 按发布时钟选择当前版本 | `src/seedpass/accession_editions/selection.py` | `tests/test_accession_editions.py` |
| M3 | passport_passages | 编制候选与来源证据 | `src/seedpass/passport_passages/ranking_signals.py` | `tests/test_passport_passages.py` |
| M4 | grower_scope | 过滤不符合执行约束的记录 | `src/seedpass/grower_scope/restrictions.py` | `tests/test_grower_scope.py` |
| M5 | lot_confidence | 择优与明确降级 | `src/seedpass/lot_confidence/ordering.py` | `tests/test_lot_confidence.py` |
| M6 | nursery_manifest | 产出操作回执并汇总 | `src/seedpass/nursery_manifest/outcome.py` | `tests/test_nursery_manifest.py` |
| M7 | dispatch_forecast | 统一送达预测与芽率凭证有效期判定 | `src/seedpass/dispatch_forecast/forecast.py` | `tests/test_dispatch_forecast.py` |

## 退化边界

| 边界 | 输入 | 风险 | 处理 | 代码位置 | 测试 |
|---|---|---|---|---|---|
| TRAP-45 | 组合字符、全角符号与 Emoji 混排 | 重写前后无法定位原文 | 保留原文 Unicode 区间 | `src/seedpass/sowing_window/service.py` | `tests/test_sowing_window.py::TestRequest::test_unicode_offsets` |
| TRAP-42 | 未来记录已到达但还未生效 | 提前参与结果 | 在读视图和候选来源按事件时间裁剪 | `src/seedpass/accession_editions/selection.py` | `tests/test_accession_editions.py::TestEdition::test_future_record_is_absent_at_query_time` |
| TRAP-26 | 旧游标与新游标竞争发布 | 覆盖当班变更 | 事务内对比游标并拒绝旧写入 | `src/seedpass/accession_editions/service.py` | `tests/test_accession_editions.py::TestEdition::test_stale_publication_is_rejected` |
| TRAP-54 | 规则或档案切换后复用旧检索结果 | 用旧来源生成新回执 | 当前来源摘要与可见列表共同标识，发布和回滚重算 | `src/seedpass/accession_editions/selection.py` | `tests/test_accession_editions.py::TestEdition::test_version_replay_restores_old_index` |
| TRAP-43 | 召回源空集 | 除零或误发一个兜底条目 | 明确零覆盖与空召回 | `src/seedpass/passport_passages/service.py` | `tests/test_passport_passages.py::TestCandidate::test_empty_corpus_remains_defined` |
| TRAP-23 | 临时限制结束时刻 | 相邻窗口被重复禁用 | 使用半开窗口 | `src/seedpass/grower_scope/contracts.py` | `tests/test_grower_scope.py::TestGate::test_half_open_control_window` |
| TRAP-19 | 全局和单记录限制同时命中 | 规则顺序改变处理结果 | 统一按阶段过滤并对结果归因 | `src/seedpass/grower_scope/service.py` | `tests/test_grower_scope.py::TestGate::test_overlapping_rules_are_order_independent` |
| TRAP-53 | 长短和空查询混合批请求 | 候选统计相互影响 | 独立计算候选和排序证据 | `src/seedpass/nursery_manifest/service.py` | `tests/test_nursery_manifest.py::TestWorkflow::test_online_and_separate_batch_agree` |
| TRAP-61 | 临期批改约发车，凭证在送达时才过期 | 按签发时刻误判为有效，占满候选名额 | 在准入闸按统一送达预测硬拒 `certificate-expired-on-arrival`，不进入召回/排序 | `src/seedpass/dispatch_forecast/forecast.py` | `tests/test_dispatch_forecast.py::TestHardGate::test_expired_on_arrival_never_consumes_candidate_slot` |
| TRAP-62 | 过期批、无证批占满检索名额 | 库里有合规批却转人工 | 硬拒发生在召回预算之前；仅当无任何合规批时才 `manual-review` | `src/seedpass/grower_scope/service.py` | `tests/test_dispatch_forecast.py::TestDispatchWorkflow::test_compliant_match_prevents_manual_review_despite_junk_candidates` |
| TRAP-63 | 临期备选挤占照原定时段可发的种批 | 常规批被挤出候选 | 常规批优先占名额，临期批按 `near_expiry_cap` 限额保留，溢出计 `near-expiry-capped` | `src/seedpass/lot_confidence/ordering.py` | `tests/test_dispatch_forecast.py::TestNearExpiryRetention::test_near_expiry_backups_cannot_crowd_out_regular_lots` |
| TRAP-64 | 借种单填写目的地/片区后越权调运 | 产地或收货地停发未拦截 | 停发规则支持 `origins`/`destinations`/`zones` 维度，目的地维度仅在单据填写目的地时生效 | `src/seedpass/grower_scope/contracts.py` | `tests/test_dispatch_forecast.py::TestHardGate::test_destination_hold_engages_only_when_destination_named` |

## 出圃发单的跨县借种调运规则

- 送达时刻 `estimated_arrival = max(发车窗口起点, 当前时刻) + shipping_seconds`，由 `dispatch_forecast` 统一计算，准入闸、排序与清单签发共用同一结果。
- 芽率凭证（`viability_until`）缺失计 `missing-viability-certificate`；凭证有效期不晚于预计送达计 `certificate-expired-on-arrival`；缺产地、批号或调运许可计 `incomplete-transport-passport`。三类均在检索名额之前硬拒。
- 凭证在送达时仍有效、但剩余有效期不超过 `config.ranking.near_expiry_seconds` 的种批标记为临期批；排序阶段先满足可按原定时段发车的常规批，再用剩余名额按 `near_expiry_cap` 保留临期备选。
- 停发事件除 `zones` 外可声明 `origins`（产地停发）与 `destinations`（收货地停发）。借种单 `context.destination` 或 `context.zone` 命中即拦截发单；未填写目的地时收货地停发不生效，产地停发仍按种批产地生效。

运营员可使用 inspect 查看切换前后的诊断。人工处理、禁售和权限缺失由服务使用同一套查询链路产生。
