# 教学诊改协同台

教师、教研室主任和教务处在课堂观摩后填写教学反馈、制定改进方案、跟踪实施进度并在学期末完成复盘归档。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/AcceptanceView.vue     按试教证据提请验收入口
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py    通用查询/导出/登记/动作接口
│   ├── app/routers/acceptance.py  验收清单/证据/申请/受理/结论接口
│   ├── app/services/<key>.py      每个模块独立领域逻辑
│   ├── app/services/acceptance.py 验收申请领域服务（冲突与幂等）
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据（含串行锁）
├── .gitignore
├── docker-compose.yml
└── Makefile
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 课堂观摩 | `observation` | 观摩记录 | 教师姓名、课程名称、授课日期 |
| 教学反馈 | `feedback` | 反馈单 | 反馈对象、反馈要点、改进建议 |
| 改进方案 | `improve_plan` | 改进方案 | 关联反馈、改进目标、改进措施 |
| 实施进展 | `progress_log` | 进展记录 | 关联方案、当前阶段、完成情况 |
| 同行评议 | `peer_review` | 评议表 | 被评教师、评议维度、得分 |
| 教学档案 | `teach_record` | 档案条目 | 教师姓名、档案类型、内容摘要 |
| 学期目标 | `semester_goal` | 学期目标 | 目标描述、量化指标、责任教师 |
| 复盘会议 | `review_meeting` | 会议纪要 | 会议主题、参会人员、召开日期 |
| 诊改任务 | `improve_task` | 诊改任务 | 任务描述、承接方案、执行人员 |
| 外部评估 | `external_eval` | 评估报告 | 评估机构、评估指标、评估结论 |
| 课程组编排 | `course_group` | 课程组 | 组名、覆盖课程、组长教师 |
| 大纲修订 | `syllabus_rev` | 修订稿 | 课程名称、修订章节、原内容 |
| 教学成果申报 | `teach_award` | 成果申报 | 成果名称、完成团队、成果概要 |
| 集体备课 | `lesson_prep` | 备课记录 | 备课章节、主备教师、参与教师 |
| 师徒结对 | `mentor_pair` | 结对记录 | 指导教师、青年教师、结对目标 |
| 试卷分析 | `exam_analysis` | 分析记录 | 考试名称、任课教师、参考人数 |
| 排课编排 | `class_schedule` | 排课单 | 课程名称、授课教师、上课时间 |
| 教学资源申请 | `resource_apply` | 资源申请 | 申请资源、用途说明、使用时间 |
| 质量简报 | `quality_report` | 质量简报 | 覆盖学期、教学质量概况、突出问题 |
| 教材选用 | `textbook_select` | 选用单 | 教材名称、主编、出版社 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 每个模块仍保留独立`backend/app/services/<模块>.py`；纯前端保留
  `frontend/src/domain/<模块>.ts`，用于承载真实业务差异并维持36题位容量。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 按试教证据提请验收

诊改任务不能直接跳到「已验收」，必须走证据链（前端入口：侧边栏「按证据提请验收」）：

1. **归属**：每条实施进展通过「归属任务」（`task:<任务ID>`）归到实际完成试教的那项诊改任务。
   J-31 与 J-32 即使承接同一改进方案，J-32 已确认的试教记录也不能补足 J-31 的材料。
2. **确认同步**：教研室在实施进展里执行「确认进展」，确认结果（材料编号 `PROG-<进展ID>`、
   确认结果）同步写入该任务的「验收待办」；「撤回确认」用于补证，会同步移除待办，
   但已被验收申请引用的证据禁止撤回。
3. **清单提请**：`GET /api/acceptance/candidates` 只返回「执行中且本任务名下有已确认证据」
   的任务；执行人员在搜索结果里 `POST /api/acceptance/applications` 发起申请。
   若最后一笔证据已被撤回，接口明确返回"不能随原证据继续办理，请等待补证回到同一任务"。
4. **冲突与幂等**：检查—写入全程在 `store.locked()` 锁内串行执行。申请支持
   `idempotency_key`（中断/双击重试返回原单）；`POST .../accept` 重复受理只回传原结论，
   并发重试只产生一份正式受理结论。
5. **历史回查**：受理后任务转为「已验收」，材料编号与确认结果固化在
   `acceptance_case` 结论台账（`GET /api/acceptance/cases`），后续进展变动不影响历史快照。

### 验收专用接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/acceptance/candidates?keyword=` | 按确认进展筛可验收任务 |
| GET | `/api/acceptance/tasks/{id}/evidence` | 任务的试教证据与确认状态 |
| POST | `/api/acceptance/applications` | 发起验收申请（支持幂等键） |
| GET | `/api/acceptance/applications?task_id=` | 验收申请待办 |
| POST | `/api/acceptance/applications/{id}/accept` | 正式受理（重试幂等） |
| GET | `/api/acceptance/cases?task_id=` | 受理结论台账 |
| GET | `/api/acceptance/cases/{id}` | 回查单笔结论的材料快照 |

领域：应用开发
子方向：web前端/全栈开发
