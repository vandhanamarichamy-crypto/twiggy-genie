import { Activity, AlertTriangle, CheckCircle2, Clock, Cpu, ShieldCheck, XCircle } from 'lucide-react'
import type { GuardrailEventItem, LatencyBreakdown, ToolTraceItem } from '../types/api'

interface AgentTracePanelProps {
  engineUsed: string | null
  fallbackReason?: string | null
  traces: ToolTraceItem[]
  guardrails: GuardrailEventItem[]
  latency?: LatencyBreakdown | null
}

function fmtMs(ms: number): string {
  return ms >= 1000 ? `${(ms / 1000).toFixed(2)}s` : `${ms.toFixed(0)}ms`
}

export function AgentTracePanel({
  engineUsed,
  fallbackReason,
  traces,
  guardrails,
  latency,
}: AgentTracePanelProps) {
  const isGemini = engineUsed === 'gemini'
  const isFastRouter = engineUsed === 'deterministic_router'

  return (
    <div className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm">
      <div className="flex items-center justify-between gap-2 border-b border-stone-100 pb-3">
        <div className="flex items-center gap-2">
          <Activity className="h-4 w-4 text-[#C8102E] dark:text-[#FF9AAB]" />
          <h3 className="font-display text-sm font-bold text-stone-900">Agent Activity &amp; Traces</h3>
        </div>
        {engineUsed && (
          <span
            className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
              isGemini
                ? 'bg-[#FFF1F3] dark:bg-[#242429] text-[#C8102E] dark:text-[#F0F0F3] ring-1 ring-[#F2CBD2] dark:ring-[#3F3F48]'
                : isFastRouter
                  ? 'bg-emerald-50 text-emerald-800 ring-1 ring-emerald-200'
                  : 'bg-amber-50 text-amber-800 ring-1 ring-amber-200'
            }`}
            title={
              fallbackReason ||
              (isFastRouter ? 'Unambiguous command routed deterministically without LLM call' : 'Active reasoning engine')
            }
          >
            <Cpu className="h-3 w-3" />
            {isGemini ? 'Gemini Flash' : isFastRouter ? 'Fast Router' : 'Deterministic Fallback'}
          </span>
        )}
      </div>

      {!isGemini && !isFastRouter && fallbackReason && (
        <p className="mt-2.5 rounded-lg bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-800">
          {fallbackReason}
        </p>
      )}

      {latency && (
        <div className="mt-3 rounded-xl border border-stone-100 bg-stone-50/90 p-2.5">
          <div className="flex items-center justify-between text-[11px] font-bold text-stone-700">
            <span className="inline-flex items-center gap-1">
              <Clock className="h-3.5 w-3.5 text-[#C8102E]" />
              Latency Breakdown
            </span>
            <span className="font-mono text-stone-900">{fmtMs(latency.total_ms)} total</span>
          </div>
          <div className="mt-2 grid grid-cols-2 gap-1.5 text-[10px] text-stone-600">
            <div className="flex justify-between rounded bg-white px-2 py-1 ring-1 ring-stone-200/60">
              <span>Intent LLM</span>
              <strong className="font-mono text-stone-800">{fmtMs(latency.intent_llm_ms)}</strong>
            </div>
            <div className="flex justify-between rounded bg-white px-2 py-1 ring-1 ring-stone-200/60">
              <span>MCP Tools</span>
              <strong className="font-mono text-[#C8102E] dark:text-[#F0F0F3]">{fmtMs(latency.mcp_tools_ms)}</strong>
            </div>
            <div className="flex justify-between rounded bg-white px-2 py-1 ring-1 ring-stone-200/60">
              <span>Orchestration</span>
              <strong className="font-mono text-stone-800">{fmtMs(latency.orchestration_ms)}</strong>
            </div>
            <div className="flex justify-between rounded bg-white px-2 py-1 ring-1 ring-stone-200/60">
              <span>Reply LLM</span>
              <strong className="font-mono text-emerald-700">
                {latency.reply_polish_skipped ? '0ms (skip)' : fmtMs(latency.reply_llm_ms)}
              </strong>
            </div>
          </div>
          <p className="mt-1.5 text-[10px] text-stone-500">
            Gemini API calls this turn: <strong>{latency.gemini_calls}</strong>
            {latency.reply_polish_skipped ? ' (2nd polish call skipped)' : ''}
            {typeof latency.db_persist_ms === 'number' && latency.db_persist_ms > 0
              ? ` • DB save: ${fmtMs(latency.db_persist_ms)}`
              : ''}
          </p>
        </div>
      )}

      {/* Tool Calls */}
      <div className="mt-3">
        <h4 className="text-[11px] font-bold uppercase tracking-wider text-stone-400">
          Tool Executions ({traces.length})
        </h4>
        {traces.length === 0 ? (
          <p className="mt-1.5 text-xs text-stone-500">
            No tool calls on the last turn yet. Send a message to inspect real MCP tool activity.
          </p>
        ) : (
          <ul className="mt-2 space-y-2">
            {traces.map((t, idx) => {
              const ok = t.status === 'success'
              const isMcp = t.via === 'mcp'
              return (
                <li
                  key={`${t.tool}-${idx}`}
                  className="rounded-xl border border-stone-100 bg-stone-50/80 p-2.5 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    <div className="flex items-center gap-1.5">
                      {ok ? (
                        <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                      ) : (
                        <XCircle className="h-3.5 w-3.5 text-red-600" />
                      )}
                      <code className="font-mono font-semibold text-stone-900">{t.tool}</code>
                    </div>
                    <div className="flex items-center gap-1">
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] font-bold uppercase ${
                          isMcp
                            ? 'bg-[#FFF1F3] dark:bg-[#2C171C] text-[#C8102E] dark:text-[#F0F0F3]'
                            : 'bg-stone-200 text-stone-700'
                        }`}
                      >
                        {isMcp ? 'MCP' : 'REST API'}
                      </span>
                      <span className="text-[10px] text-stone-400">{t.duration_ms.toFixed(0)}ms</span>
                    </div>
                  </div>
                  <p className="mt-1 text-stone-600">{t.summary}</p>
                  {Object.keys(t.arguments || {}).length > 0 && (
                    <pre className="mt-1.5 overflow-x-auto rounded bg-white p-1.5 font-mono text-[10px] text-stone-500 ring-1 ring-stone-200/70">
                      {JSON.stringify(t.arguments)}
                    </pre>
                  )}
                </li>
              )
            })}
          </ul>
        )}
      </div>

      {/* Guardrail Events */}
      <div className="mt-4 border-t border-stone-100 pt-3">
        <h4 className="text-[11px] font-bold uppercase tracking-wider text-stone-400">
          Guardrails ({guardrails.length})
        </h4>
        {guardrails.length === 0 ? (
          <p className="mt-1.5 text-xs text-stone-500">No guardrail events triggered yet.</p>
        ) : (
          <ul className="mt-2 space-y-1.5">
            {guardrails.map((g, idx) => {
              const cls =
                g.status === 'passed'
                  ? 'bg-emerald-50 text-emerald-800 ring-emerald-200'
                  : g.status === 'blocked'
                    ? 'bg-red-50 text-red-800 ring-red-200'
                    : g.status === 'warning'
                      ? 'bg-amber-50 text-amber-800 ring-amber-200'
                      : 'bg-stone-50 text-stone-700 ring-stone-200'
              const Icon = g.status === 'passed' ? ShieldCheck : g.status === 'blocked' ? XCircle : AlertTriangle
              return (
                <li
                  key={`${g.check}-${idx}`}
                  className={`flex items-start gap-1.5 rounded-lg p-2 text-[11px] ring-1 ${cls}`}
                >
                  <Icon className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  <div>
                    <span className="font-semibold">{g.check}:</span> {g.detail}
                  </div>
                </li>
              )
            })}
          </ul>
        )}
      </div>
    </div>
  )
}
