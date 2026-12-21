import { invoke } from "@tauri-apps/api/core";
import { open, save } from "@tauri-apps/plugin-dialog";
import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { confirmedList, observed } from "./draft";
import "./style.css";

type Fields = Record<string, { value: unknown; provenance: string; evidence_ref?: string }>;
type Snapshot = {
  schema_version: number; snapshot_id: string; run_id: string; captured_at: string;
  game_context: { theme_id: string; region: string; game_version: string; difficulty_id: string; pack_version: string; ruleset_version: string };
  decision_kind: string; fields: Fields;
};
type Pack = {
  theme_id: string; region: string; game_version: string; data_version: string; ruleset_version: string;
  completeness: Record<string, string>; difficulties: string[];
  entries: Record<string, { label: string; kind: string; description: string }>;
  sources: { source_id: string; reference: string; redistribution: string }[];
};
type Candidate = { candidate_id: string; label: string; description: string; resource_delta: Record<string, number> };
type Result = {
  candidates: { decision_kind: string; candidates: Candidate[]; excluded: Record<string, string[]> };
  recommendation: { decision_id: string; status: string; preferred_candidate_id: string | null; reasons: string[]; evidence_refs: string[] };
  model_run: { provider: string; response: { model: string; usage: { input_tokens: number; output_tokens: number } } | null } | null;
};
type Run = { run_id: string; context: Snapshot["game_context"]; started_at: string };
type History = { run: Run; events: { seq: number; type: string; ref: string; payload: unknown }[] };
type Status = { providers: Record<string, boolean>; models: Record<string, string>; ocr_available: boolean };
type AutomationStatus = {
  platform: string; elevated: boolean; found: boolean; foreground: boolean;
  title?: string; process_id?: number; width?: number; height?: number;
};
type AutomationCapture = { size: [number, number]; preview: string; window: { title: string; width: number; height: number } };
type MaaStatus = {
  available: boolean; root: string; running: boolean; state: string; pid: number;
  message: string; task_id?: number | null; stop_requested: boolean;
};
type AutomationStep = {
  state: string; action: string; reason?: string; operator?: string;
  [key: string]: unknown;
};
type Draft = {
  preview?: string;
  size: [number, number]; status: string; fields: Record<string, { value: number; confidence: number }>;
  options: { option: { instance_id: string; target_id: string }; label: string; confidence: number }[];
  text: { text: string; confidence: number }[];
};

const pages = ["总览", "当前战局", "自动控制", "策略", "知识库", "历史", "评估", "设置"] as const;
type Page = typeof pages[number];
const fieldLabels: Record<string, string> = { floor: "楼层", life: "生命", hope: "希望", ingots: "源石锭", squad_capacity: "编队容量" };
const statusLabels: Record<string, string> = {
  NEEDS_REVIEW: "待复核", RECOMMENDED: "已推荐", INSUFFICIENT_DATA: "资料不足",
  MODEL_UNAVAILABLE: "模型不可用", INVALID_CANDIDATES: "无合法候选",
};
const call = <T,>(method: string, params: Record<string, unknown> = {}) =>
  invoke<T>("core_call", { method, params });
const pretty = (value: unknown) => JSON.stringify(value, null, 2);
const optionKinds: Record<string, string> = { route: 'node', recruit: 'operator', collectible: 'collectible' };

function App() {
  const [page, setPage] = useState<Page>("总览");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [status, setStatus] = useState<Status>();
  const [runs, setRuns] = useState<Run[]>([]);
  const [history, setHistory] = useState<History>();
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [pack, setPack] = useState<Pack>();
  const [packPath, setPackPath] = useState("");
  const [analysis, setAnalysis] = useState<Result>();
  const [choice, setChoice] = useState("");
  const [outcome, setOutcome] = useState("");
  const [provider, setProvider] = useState("mock");
  const [model, setModel] = useState("");
  const [online, setOnline] = useState(false);
  const [language, setLanguage] = useState("eng");
  const [decisionKind, setDecisionKind] = useState("route");
  const [draft, setDraft] = useState<Draft>();
  const [draftValues, setDraftValues] = useState<Record<string, string>>({});
  const [draftTargets, setDraftTargets] = useState<string[]>([]);
  const [draftVouchers, setDraftVouchers] = useState<string[]>([]);
  const [draftSquad, setDraftSquad] = useState<string[]>([]);
  const [emptyTargets, setEmptyTargets] = useState(false);
  const [emptyVouchers, setEmptyVouchers] = useState(false);
  const [emptySquad, setEmptySquad] = useState(false);
  const [draftNode, setDraftNode] = useState("");
  const [draftDifficulty, setDraftDifficulty] = useState("");
  const [reviewed, setReviewed] = useState(false);
  const [evaluation, setEvaluation] = useState<Record<string, unknown>>();
  const [runInput, setRunInput] = useState("");
  const [automation, setAutomation] = useState<AutomationStatus>();
  const [automationCapture, setAutomationCapture] = useState<AutomationCapture>();
  const [maaStatus, setMaaStatus] = useState<MaaStatus>();
  const [targetOperator, setTargetOperator] = useState("维什戴尔");
  const [automationSteps, setAutomationSteps] = useState<AutomationStep[]>([]);
  const [autoRunning, setAutoRunning] = useState(false);
  const autoStop = useRef(false);

  const run = async (task: () => Promise<void>) => {
    setBusy(true);
    setNotice("");
    try { await task(); } catch (error) { setNotice(String(error)); }
    finally { setBusy(false); }
  };

  const refresh = async () => {
    setStatus(await call<Status>("status"));
    setRuns(await call<Run[]>("list_runs"));
    setAutomation(await call<AutomationStatus>("automation_status"));
    setMaaStatus(await call<MaaStatus>("automation_maa_status"));
  };
  useEffect(() => { void run(refresh); }, []);
  useEffect(() => {
    if (page !== "自动控制") return;
    let active = true;
    const poll = async () => {
      try {
        const next = await call<MaaStatus>("automation_maa_status");
        if (active) setMaaStatus(next);
      } catch {
        // A running core request already reports its own error.
      }
    };
    const timer = window.setInterval(() => { void poll(); }, 1500);
    return () => { active = false; window.clearInterval(timer); };
  }, [page]);

  const pickPack = () => run(async () => {
    const path = await open({ filters: [{ name: "JSON", extensions: ["json"] }] });
    if (typeof path !== "string") return;
    const selected = await call<Pack>("load_pack", { pack_path: path });
    setPack(selected);
    setPackPath(path);
    setDraft(undefined);
    setReviewed(false);
    setDraftDifficulty(selected.difficulties[0] ?? "");
    setDraftTargets([]);
    setDraftVouchers([]);
    setDraftSquad([]);
    setDraftNode("");
  });

  const importState = () => run(async () => {
    const path = await open({ filters: [{ name: "JSON", extensions: ["json"] }] });
    if (typeof path !== "string") return;
    setSnapshot(await call<Snapshot>("import_state", { path }));
    setAnalysis(undefined);
    setChoice("");
    setRuns(await call<Run[]>("list_runs"));
  });

  const inspect = () => run(async () => {
    const path = await open({ filters: [{ name: "PNG / JPEG", extensions: ["png", "jpg", "jpeg"] }] });
    if (typeof path !== "string") return;
    const result = await call<Draft>("inspect_image", { path, language, include_preview: true, ...(packPath ? { pack_path: packPath } : {}) });
    setDraft(result);
    setReviewed(false);
    setDraftTargets(result.options.map(({ option }) => option.target_id)
      .filter(id => pack?.entries[id]?.kind === optionKinds[decisionKind]));
    setDraftVouchers([]);
    setDraftSquad([]);
    setEmptyTargets(false);
    setEmptyVouchers(false);
    setEmptySquad(false);
    setDraftNode('');
    setDraftValues(Object.fromEntries(Object.entries(result.fields).map(([key, value]) => [key, String(value.value)])));
  });

  const saveDraft = () => run(async () => {
    if (!pack || !draft || !reviewed || !draftDifficulty) return;
    const runId = runInput.trim() || crypto.randomUUID();
    const fields: Fields = {};
    const lists = {
      options: confirmedList(draftTargets.map((target_id, index) => ({ target_id, instance_id: "manual." + index })), emptyTargets),
      vouchers: confirmedList(draftVouchers, emptyVouchers),
      squad: confirmedList(draftSquad, emptySquad),
    };
    for (const [key, value] of Object.entries(lists)) if (value) fields[key] = value;
    for (const [key, value] of Object.entries(draftValues)) if (value.trim()) fields[key] = observed(Number(value));
    if (draftNode) fields.current_node = observed(draftNode);
    const state: Snapshot = {
      schema_version: 1, snapshot_id: crypto.randomUUID(), run_id: runId, captured_at: new Date().toISOString(),
      game_context: { theme_id: pack.theme_id, region: pack.region, game_version: pack.game_version,
        difficulty_id: draftDifficulty, pack_version: pack.data_version, ruleset_version: pack.ruleset_version },
      decision_kind: decisionKind, fields,
    };
    setSnapshot(await call<Snapshot>("import_state", { state }));
    setAnalysis(undefined);
    setChoice("");
    setDraft(undefined);
    setRuns(await call<Run[]>("list_runs"));
  });

  const handleAnalyze = () => run(async () => {
    if (!snapshot || !packPath) return;
    const result = await call<Result>("analyze", { snapshot_id: snapshot.snapshot_id, pack_path: packPath,
      provider, model: model.trim() || undefined, online });
    setAnalysis(result);
    setChoice("");
    setPage("策略");
  });

  const loadHistory = (runId: string) => run(async () => {
    setHistory(await call<History>("history", { run_id: runId }));
    setPage("历史");
  });

  const startDemo = () => run(async () => {
    const result = await call<History>("demo");
    setHistory(result);
    setRuns(await call<Run[]>("list_runs"));
    setPage("历史");
  });

  const focusGame = () => run(async () => {
    const result = await call<AutomationStatus & { focused: boolean }>("automation_focus");
    setAutomation(await call<AutomationStatus>("automation_status"));
    if (!result.focused) throw new Error("游戏窗口未能切到前台");
  });

  const captureGame = () => run(async () => {
    const focused = await call<AutomationStatus & { focused: boolean }>("automation_focus");
    if (!focused.focused) throw new Error("游戏窗口未能切到前台");
    setAutomationCapture(await call<AutomationCapture>("automation_capture"));
    setAutomation(await call<AutomationStatus>("automation_status"));
  });

  const observeGame = () => run(async () => {
    const focused = await call<AutomationStatus & { focused: boolean }>("automation_focus");
    if (!focused.focused) throw new Error("游戏窗口未能切到前台");
    const result = await call<Draft>("automation_observe", {
      language, include_preview: true, ...(packPath ? { pack_path: packPath } : {}),
    });
    setDraft(result);
    setAutomationCapture({ size: result.size, preview: result.preview ?? "", window: { title: "明日方舟", width: result.size[0], height: result.size[1] } });
    setAutomation(await call<AutomationStatus>("automation_status"));
  });

  const advanceGame = () => run(async () => {
    const operator = targetOperator.trim();
    if (!operator) throw new Error("请填写优先招募干员");
    autoStop.current = false;
    setAutoRunning(true);
    const steps: AutomationStep[] = [];
    let unknownWaits = 0;
    try {
      for (let index = 0; index < 300 && !autoStop.current; index += 1) {
        const focused = await call<AutomationStatus & { focused: boolean }>("automation_focus");
        if (!focused.focused) throw new Error("游戏窗口未能切到前台");
        const step = await call<AutomationStep>("automation_advance", {
          language, target_operator: operator,
        });
        steps.push(step);
        setAutomationSteps([...steps]);
        if (
          step.action === "stopped"
          && step.state === "unknown"
          && step.reason === "screen_not_recognized"
          && unknownWaits < 4
        ) {
          unknownWaits += 1;
          await new Promise(resolve => setTimeout(resolve, 2000));
          continue;
        }
        if (step.action === "stopped") break;
        unknownWaits = 0;
        await new Promise(resolve => setTimeout(resolve, step.action === "recruited" ? 1400 : 700));
      }
    } finally {
      setAutoRunning(false);
    }
    const focused = await call<AutomationStatus & { focused: boolean }>("automation_focus");
    if (focused.focused) setAutomationCapture(await call<AutomationCapture>("automation_capture"));
    setAutomation(await call<AutomationStatus>("automation_status"));
  });
  const startMaa = () => run(async () => {
    const result = await call<MaaStatus>("automation_maa_start", {
      theme: "Phantom", mode: 0, squad: "后勤分队", roles: "稳扎稳打",
      core_char: targetOperator.trim(), starts_count: 1, difficulty: 0,
    });
    setMaaStatus(result);
  });
  const stopMaa = () => run(async () => {
    setMaaStatus(await call<MaaStatus>("automation_maa_stop"));
  });

  const entries = Object.entries(pack?.entries ?? {});
  const selectEntities = (kind: string, values: string[], update: (values: string[]) => void) => (
    <select multiple value={values} onChange={(event) => update(Array.from(event.currentTarget.selectedOptions, option => option.value))}>
      {entries.filter(([, entry]) => entry.kind === kind).map(([id, entry]) => <option key={id} value={id}>{entry.label}</option>)}
    </select>
  );

  return <div className="shell">
    <aside><div className="brand"><span className="mark" />Arknights AI</div>
      <nav>{pages.map((item) => <button key={item} className={item === page ? "active" : ""} onClick={() => setPage(item)}>{item}</button>)}</nav>
      <div className="connection"><i />{provider === "mock" ? "离线模拟" : provider === "opencode" ? "OpenCode Jev" : "TypeSafe Jev"}</div>
    </aside>
    <main>
      <header><h1>{page}</h1>{snapshot && <span className="tag">{snapshot.game_context.region === "synthetic" ? "合成数据" : snapshot.game_context.region}</span>}</header>
      {notice && <p className="warning" role="alert">{notice}</p>}
      {busy && <p className="loading" role="status">处理中…</p>}
      {page === "总览" && <>
        <div className="actions"><button className="primary" disabled={busy} onClick={startDemo}>运行离线演示</button><button onClick={() => setPage("当前战局")}>导入战局</button></div>
        <div className="metrics">{[["主题", snapshot?.game_context.theme_id], ["楼层", snapshot?.fields.floor?.value], ["生命", snapshot?.fields.life?.value], ["希望", snapshot?.fields.hope?.value], ["干员", Array.isArray(snapshot?.fields.squad?.value) ? snapshot.fields.squad.value.length : undefined], ["收藏品", Array.isArray(snapshot?.fields.collectibles?.value) ? snapshot.fields.collectibles.value.length : undefined]].map(([label, value]) => <section key={String(label)}><span>{String(label)}</span><strong>{value == null ? "—" : String(value)}</strong></section>)}</div>
        <section><h2>当前建议</h2><p>{analysis ? statusLabels[analysis.recommendation.status] : "暂无建议"}</p></section>
        <section><h2>最近战局</h2>{runs.length === 0 && <p className="muted">暂无记录</p>}{runs.slice(0, 5).map((entry) => <button className="row" key={entry.run_id} disabled={busy} onClick={() => loadHistory(entry.run_id)}><span>{entry.context.theme_id}</span><span>{new Date(entry.started_at).toLocaleString()}</span></button>)}</section>
      </>}
      {page === "当前战局" && <>
        <section><h2>输入资料</h2><div className="actions"><button disabled={busy} onClick={pickPack}>选择主题包</button><button disabled={busy} onClick={importState}>导入状态 JSON</button><button disabled={busy} onClick={inspect}>导入截图</button></div>
          <p className="muted">主题包 {pack ? pack.theme_id + " / " + pack.data_version : "未选择"} · 快照 {snapshot?.snapshot_id ?? "未导入"}</p></section>
        {draft && <section onChange={() => setReviewed(false)}><h2>截图校对</h2><p className={draft.status === "ok" ? "muted" : "warning"}>{draft.size.join(" × ")} · {draft.status === "ok" ? "识别结果待确认" : "OCR 不可用，可手工填写"}</p>
          {draft.preview && <details open><summary>截图预览</summary><img className="screenshot-preview" src={draft.preview} alt="本次导入的待校对截图" /></details>}
          <div className="form-grid">{Object.entries(fieldLabels).map(([key, title]) => <label key={key}>{title}{draft.fields[key] && <small> OCR {Math.round(draft.fields[key].confidence * 100)}%</small>}<input type="number" min="0" value={draftValues[key] ?? ""} onChange={event => setDraftValues({ ...draftValues, [key]: event.currentTarget.value })} /></label>)}</div>
          {pack && <><div className="form-grid">
            <label>决策场景<select value={decisionKind} onChange={event => { setDecisionKind(event.currentTarget.value); setDraftTargets([]); setEmptyTargets(false); }}><option value="route">路线</option><option value="recruit">招募</option><option value="collectible">收藏品</option></select></label>
            <label>难度<select value={draftDifficulty} onChange={event => setDraftDifficulty(event.currentTarget.value)}>{pack.difficulties.map(value => <option key={value}>{value}</option>)}</select></label>
            <label>当前节点<select value={draftNode} onChange={event => setDraftNode(event.currentTarget.value)}><option value="">未知</option>{entries.filter(([, entry]) => entry.kind === "node").map(([id, entry]) => <option key={id} value={id}>{entry.label}</option>)}</select></label>
            <label>屏幕选项 {selectEntities(optionKinds[decisionKind], draftTargets, values => { setDraftTargets(values); setEmptyTargets(false); })}</label>
            <label>已招募干员 {selectEntities("operator", draftSquad, values => { setDraftSquad(values); setEmptySquad(false); })}</label>
            <label>持有招募券 {selectEntities("voucher", draftVouchers, values => { setDraftVouchers(values); setEmptyVouchers(false); })}</label>
            <label>战局 ID（可留空）<input value={runInput} onChange={event => setRunInput(event.currentTarget.value)} /></label>
          </div>
          <p className="muted">未选且未确认为空的列表将保存为未知。</p>
          <label className="check"><input type="checkbox" checked={emptyTargets && !draftTargets.length} disabled={!!draftTargets.length} onChange={event => setEmptyTargets(event.currentTarget.checked)} />确认屏幕无选项</label>
          <label className="check"><input type="checkbox" checked={emptySquad && !draftSquad.length} disabled={!!draftSquad.length} onChange={event => setEmptySquad(event.currentTarget.checked)} />确认尚未招募干员</label>
          <label className="check"><input type="checkbox" checked={emptyVouchers && !draftVouchers.length} disabled={!!draftVouchers.length} onChange={event => setEmptyVouchers(event.currentTarget.checked)} />确认没有招募券</label>
          <label className="check"><input type="checkbox" checked={reviewed} onChange={event => { event.stopPropagation(); setReviewed(event.currentTarget.checked); }} />已核对填写的字段和选项。</label><button className="primary" disabled={busy || !reviewed} onClick={saveDraft}>保存已确认状态</button></>}
          {draft.text.length > 0 && <details><summary>OCR 文本</summary><pre>{draft.text.map(row => row.text).join("\n")}</pre></details>}
        </section>}
        {snapshot && <section><h2>已保存状态</h2><div className="actions"><button className="primary" disabled={busy || !packPath || (provider !== "mock" && !online)} onClick={handleAnalyze}>生成建议</button></div><details><summary>查看字段和证据</summary><pre>{pretty(snapshot)}</pre></details></section>}
      </>}
      {page === "自动控制" && <>
        <section><h2>自动控制台</h2><div className="actions">
          <button disabled={busy} onClick={() => run(refresh)}>刷新状态</button>
          <button disabled={busy || maaStatus?.running} onClick={focusGame}>聚焦游戏</button>
          <button disabled={busy || maaStatus?.running} onClick={captureGame}>自动截屏</button>
          <button className="primary" disabled={busy || maaStatus?.running} onClick={observeGame}>读取画面</button>
        </div>
          <p className="muted">平台 {automation?.platform ?? "—"} · 管理员 {automation?.elevated ? "是" : "否"} · 游戏 {automation?.found ? "已连接" : "未找到"} · 前台 {automation?.foreground ? "是" : "否"}</p>
          {automation?.found && <p className="muted">PID {automation.process_id} · {automation.title} · {automation.width} × {automation.height}</p>}
          <div className="form-grid"><label>优先招募干员<input value={targetOperator} onChange={event => setTargetOperator(event.currentTarget.value)} /></label></div>
          <h2>全自动肉鸽（MAA 后端）</h2>
          <p className="muted">
            MAA {maaStatus?.available ? `已找到 · ${maaStatus.root}` : "未找到"} ·
            {maaStatus ? ` 状态 ${maaStatus.state} · PID ${maaStatus.pid || "—"}` : " 状态 —"}
          </p>
          {maaStatus?.message && <p className="muted">{maaStatus.message}</p>}
          <div className="actions">
            <button className="primary" disabled={busy || !maaStatus?.available || maaStatus?.running} onClick={startMaa}>全自动执行</button>
            <button disabled={busy || !maaStatus?.running} onClick={stopMaa}>停止全自动</button>
          </div>
          <h2>内置开局推进</h2>
          <div className="actions">
            <button disabled={busy || maaStatus?.running} onClick={advanceGame}>内置自动推进</button>
            <button disabled={!autoRunning} onClick={() => { autoStop.current = true; }}>停止自动执行</button>
          </div>
        </section>
        {automationCapture?.preview && <section><h2>当前游戏画面</h2><img className="screenshot-preview" src={automationCapture.preview} alt="自动截取的游戏画面" /></section>}
        {automationSteps.length > 0 && <section><h2>自动执行记录</h2><pre>{pretty(automationSteps)}</pre></section>}
        {draft && <section><h2>自动读取结果</h2><p className="muted">{draft.size.join(" × ")} · {draft.status === "ok" ? "OCR 已读取，仍需规则校验" : draft.status}</p>
          <pre>{pretty({ fields: draft.fields, options: draft.options, text: draft.text.map(row => row.text) })}</pre></section>}
      </>}
      {page === "策略" && <>{analysis ? <>
        <section><h2>{statusLabels[analysis.recommendation.status] ?? analysis.recommendation.status}</h2><p className="muted">{analysis.model_run?.provider === "mock" ? "Mock 模型 · 合成判断" : analysis.model_run?.response?.model ?? "规则判断"}</p><p>{analysis.recommendation.reasons.join(" · ")}</p>{analysis.recommendation.evidence_refs.length > 0 && <p className="muted">{analysis.recommendation.evidence_refs.join(" · ")}</p>}</section>
        {analysis.candidates.candidates.map(candidate => <section className={analysis.recommendation.preferred_candidate_id === candidate.candidate_id ? "preferred" : ""} key={candidate.candidate_id}>
          <h2>{candidate.label}</h2><p>{candidate.description || candidate.candidate_id}</p><p className="muted">希望 {candidate.resource_delta.hope} · 源石锭 {candidate.resource_delta.ingots}</p>
          <button disabled={busy || !!choice} onClick={() => run(async () => { await call("record_choice", { decision_id: analysis.recommendation.decision_id, candidate_id: candidate.candidate_id }); setChoice(candidate.label); })}>记录实际选择</button></section>)}
        {choice && <p className="tag">实际选择 {choice}</p>}
        {snapshot && <section><h2>观察结果</h2><div className="actions"><input value={outcome} onChange={event => setOutcome(event.currentTarget.value)} placeholder="手工记录结果" />{[false, true].map(final => <button key={String(final)} disabled={busy || !outcome.trim()} onClick={() => run(async () => { await call("record_outcome", { run_id: snapshot.run_id, decision_id: analysis.recommendation.decision_id, result: outcome.trim(), final }); setOutcome(""); setNotice("已记录结果"); })}>{final ? "保存为结局" : "保存结果"}</button>)}</div></section>}
      </> : <section><p>先在当前战局导入状态并生成建议。</p></section>}</>}
      {page === "知识库" && <section><div className="actions"><button disabled={busy} onClick={pickPack}>选择主题包</button></div>{pack ? <><h2>{pack.theme_id}</h2><p>{pack.region} · 游戏 {pack.game_version} · 数据 {pack.data_version}</p><p>{Object.entries(pack.completeness).map(([key, value]) => key + " / " + value).join(" · ")}</p><ul>{pack.sources.map(source => <li key={source.source_id}>{source.reference} · {source.redistribution}</li>)}</ul><details><summary>实体列表</summary>{entries.map(([id, entry]) => <p key={id}>{entry.label} · {entry.kind} · {entry.description}</p>)}</details></> : <p className="muted">暂无主题包</p>}</section>}
      {page === "历史" && <><section>{runs.length ? runs.map(entry => <button className="row" key={entry.run_id} disabled={busy} onClick={() => loadHistory(entry.run_id)}><span>{entry.context.theme_id}</span><span>{new Date(entry.started_at).toLocaleString()}</span></button>) : <p>暂无战局</p>}</section>
        {history && <section><h2>{history.run.context.theme_id}</h2><p className="muted">{history.run.run_id}</p><div className="actions"><button disabled={busy} onClick={() => run(async () => { const path = await save({ defaultPath: "arknights-run.json", filters: [{ name: "JSON", extensions: ["json"] }] }); if (path) { await call("export", { path, run_id: history.run.run_id }); setNotice("已导出战局"); } })}>导出 JSON</button><button disabled={busy} onClick={() => run(async () => { setEvaluation(await call("evaluate", { run_id: history.run.run_id })); setPage("评估"); })}>查看评估</button></div>
          {history.events.map(event => <details key={event.seq}><summary>{event.seq} · {event.type}</summary><pre>{pretty(event.payload)}</pre></details>)}
          {history.events.length >= 100 && <button disabled={busy} onClick={() => run(async () => { const next = await call<History>("history", { run_id: history.run.run_id, after: history.events.at(-1)?.seq }); setHistory({ ...history, events: [...history.events, ...next.events] }); if (!next.events.length) setNotice("已显示全部记录"); })}>加载更多</button>}</section>}</>}
      {page === "评估" && <section><h2>记录统计</h2>{evaluation ? <><p className="muted">一致率来自已记录选择。合成演示数据不能证明策略质量。</p><pre>{pretty(evaluation)}</pre></> : <p>从历史选择战局查看统计。</p>}</section>}
      {page === "设置" && <section><div className="form-grid">
        <label>模型服务<select value={provider} onChange={event => { setProvider(event.currentTarget.value); setModel(""); setOnline(false); }}><option value="mock">离线 Mock</option><option value="opencode">OpenCode System One</option><option value="typesafe">TypeSafe System One</option></select></label>
        <label>模型 ID<input value={model} placeholder={status?.models[provider] ?? "指定模型"} onChange={event => setModel(event.currentTarget.value)} /></label>
        <label>OCR 语言<select value={language} onChange={event => setLanguage(event.currentTarget.value)}><option value="eng">英语</option><option value="chi_sim">简体中文</option><option value="eng+chi_sim">中英混合</option></select></label>
      </div><p className="muted">OpenCode 凭据 {status?.providers.opencode ? "已配置" : "缺失"} · TypeSafe 凭据 {status?.providers.typesafe ? "已配置" : "缺失"} · OCR {status?.ocr_available ? "就绪" : "未安装"}</p>
      {provider !== "mock" && <label className="check"><input type="checkbox" checked={online} onChange={event => setOnline(event.currentTarget.checked)} />允许发送已确认的主题、难度、资源、队伍角色和候选描述。</label>}<button disabled={busy} onClick={() => run(refresh)}>刷新可用性</button></section>}
    </main>
  </div>;
}

createRoot(document.getElementById("root")!).render(<App />);
