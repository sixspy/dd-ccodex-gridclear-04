# 电力现货出清台（22-gridclear）

- **所属领域**：其它垂类行业  
- **子方向**：电力现货市场出清与结算  
- **端口**：`12540:8000`（`docker compose up -d --build`）

## 骨架一句话

交易日申报截止后须先封存边际出清快照，才能回写正式结算电量；未封存出清快照则正式结算电量零增；阻塞管理锁定后才能入账偏差考核。

## H3 备择写路径

| 链路 | 路径甲 | 路径乙 |
| --- | --- | --- |
| 出清快照→结算 | 未封存整笔拒写正式结算 | 影子结算草案待封存后原子升正 |
| 阻塞锁→偏差考核 | 缺阻塞锁整笔拒写考核 | 影子考核草案 |
| 闸门→出清演算 | 未关闸禁跑正式出清 | 试算出清不落正式封存链 |

## gridclear-04 试算快照禁升正封存链（选定甲路径）

- **本枪口径**：试算跑次触封存/升正写口时整笔拒写并同事务回滚，正式封存链零增。不启用乙路径影子试算簿转正，禁两路混用。
- **分账**：`clearing_snapshots.ledger_kind` 区分 `formal_chain`（正式封存链）与 `trial_book`（试算簿）。封存资格三合一：`run_mode='formal'` + `ledger_kind='formal_chain'` + `snapshot_status='pending_seal'`，试算簿永不入选。
- **并发**：`升正` 以 `row_locks` 占位键「试算升正互斥」串行化。争用败方只落 `试算锁争用痕` 审计，不写正式封存位；结束后释放占位键。
- **互斥勾选**：出清看板以「试算模式 / 封存链模式」两个互斥 checkbox 切换，禁滑杆改态；看板分栏展示试算簿与正式封存链，试算快照不冒充可封存绿态。
- **红测**：`tests/gc_f04_trial_seal.py`、`tests/gc_f04_mirage_trial.py`、`tests/gc_f04_race_trial.py`（P6 压迫 120 > 110）。
- **并发脚本**：`python scripts/race_gc_f04_trial_promote.py`（留空默认临时库，不动现网数据）。

## 账号

| 用户名 | 密码 | 角色 |
| --- | --- | --- |
| dispatcher | grid123 | 出清调度 |
| trader | bid123 | 申报员 |
| viewer | view123 | 只读 |

## 一键起栈

```bash
cd projects/22-gridclear
docker compose up -d --build
# 浏览器 http://127.0.0.1:12514
```

## 本地开发

```bash
cd projects/22-gridclear
pip install -r requirements.txt
python -m uvicorn app:app --app-dir backend --reload --port 8000
pytest
python scripts/count_loc.py
```

## 业务模块（后端）

`clearing_engine` · `gates_svc` · `clearing_svc` · `snapshots_svc` · `settlements_svc` · `congestion_svc` · `imbalance_svc` · `market_svc` · `audit_svc` · `locks_svc` · `stubs_scada` · `stubs_cim`

## 前端视图

出清看板 · 申报曲线 · 结算流水 · 阻塞锁 · 偏差考核 · 交易日历 · 机组 · 主体 · 空桩桥 · 操作审计