import type { RefObject } from 'react';
import { ArrowDownToLine, Terminal } from 'lucide-react';
import { PanelHeader, StatusPill } from '../../components/ui';
import type { OrchestrationStreamEvent, RunState } from '../../types';
import type { StreamIoEntry } from './useExecutionStream';

export function LiveIoConsole({
  viewMode,
  autoScroll,
  runState,
  events,
  inputEntries,
  outputEntries,
  inputScrollRef,
  outputScrollRef,
  onViewModeChange,
  onToggleAutoScroll,
}: {
  viewMode: 'split' | 'raw';
  autoScroll: boolean;
  runState: RunState | null;
  events: OrchestrationStreamEvent[];
  inputEntries: StreamIoEntry[];
  outputEntries: StreamIoEntry[];
  inputScrollRef: RefObject<HTMLDivElement | null>;
  outputScrollRef: RefObject<HTMLDivElement | null>;
  onViewModeChange: (m: 'split' | 'raw') => void;
  onToggleAutoScroll: () => void;
}) {
  return (
    <section className="aeo-panel xl:col-span-8">
      <PanelHeader
        icon={<Terminal className="w-4 h-4" />}
        title="Live Input / Output Console (Real-Time SSE)"
        subtitle="Live prompts, CLI commands & tool specs (left) paired with streamed model output, diffs & stdout/stderr (right)."
        right={
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-[5px] border border-[#242834] overflow-hidden">
              <button
                type="button"
                onClick={() => onViewModeChange('split')}
                className={`px-2 py-1 text-[11px] font-medium ${
                  viewMode === 'split' ? 'bg-[#1b1e28] text-[#f4f4f5]' : 'bg-[#07080a] text-[#8a909e]'
                }`}
              >
                Split Live I/O
              </button>
              <button
                type="button"
                onClick={() => onViewModeChange('raw')}
                className={`px-2 py-1 text-[11px] font-mono-data ${
                  viewMode === 'raw' ? 'bg-[#1b1e28] text-[#f4f4f5]' : 'bg-[#07080a] text-[#8a909e]'
                }`}
              >
                Raw SSE JSON
              </button>
            </div>
            <button
              type="button"
              onClick={onToggleAutoScroll}
              className={`px-2 py-1 rounded-[5px] border text-[11px] inline-flex items-center gap-1 ${
                autoScroll
                  ? 'border-[#22c55e]/35 bg-[#22c55e]/10 text-[#86efac]'
                  : 'border-[#242834] bg-[#07080a] text-[#8a909e]'
              }`}
            >
              <ArrowDownToLine className="w-3 h-3" />
              <span>Follow</span>
            </button>
            <StatusPill label={runState?.is_running ? 'STREAMING LIVE' : 'IDLE'} tone={runState?.is_running ? 'info' : 'neutral'} dot />
          </div>
        }
      />

      {viewMode === 'split' ? (
        <div className="p-3 grid grid-cols-1 lg:grid-cols-2 gap-3">
          <div className="border border-[#1d2028] rounded-[5px] bg-[#07080a] flex flex-col">
            <div className="px-3 py-2 border-b border-[#1d2028] flex items-center justify-between">
              <span className="font-mono-data text-[11px] font-semibold tracking-wider text-[#93c5fd]">
                LIVE INPUT STREAM (Prompts / Stdin / Commands)
              </span>
              <span className="px-1.5 py-0.5 rounded bg-[#13151d] border border-[#242834] font-mono-data text-[10px] text-[#93c5fd]">
                {inputEntries.length}
              </span>
            </div>
            <div ref={inputScrollRef} className="p-2.5 space-y-2 h-[440px] overflow-y-auto">
              {inputEntries.length === 0 ? (
                <div className="p-6 text-center text-[11.5px] text-[#7f8594]">
                  Waiting for prompt, tool input, or verification command...
                </div>
              ) : (
                inputEntries.map((item) => (
                  <div key={item.id} className="rounded border border-[#1a1d26] bg-[#050507] p-2.5 space-y-1">
                    <div className="flex items-center justify-between gap-2 text-[10.5px] font-mono-data">
                      <span className="px-1.5 py-0.5 rounded bg-[#172554]/40 border border-[#3b82f6]/35 text-[#93c5fd] uppercase">
                        {item.channel}
                      </span>
                      <span className="text-[#7f8594]">{item.timestamp.slice(11, 19)} UTC</span>
                    </div>
                    <pre className="font-mono-data text-[11px] text-[#e4e4e7] whitespace-pre-wrap break-words m-0">
                      {item.text}
                    </pre>
                  </div>
                ))
              )}
            </div>
          </div>

          <div className="border border-[#1d2028] rounded-[5px] bg-[#07080a] flex flex-col">
            <div className="px-3 py-2 border-b border-[#1d2028] flex items-center justify-between">
              <span className="font-mono-data text-[11px] font-semibold tracking-wider text-[#86efac]">
                LIVE OUTPUT STREAM (Model / Diffs / Stdout / Stderr)
              </span>
              <span className="px-1.5 py-0.5 rounded bg-[#13151d] border border-[#242834] font-mono-data text-[10px] text-[#86efac]">
                {outputEntries.length}
              </span>
            </div>
            <div ref={outputScrollRef} className="p-2.5 space-y-2 h-[440px] overflow-y-auto">
              {outputEntries.length === 0 ? (
                <div className="p-6 text-center text-[11.5px] text-[#7f8594]">
                  Waiting for live model tokens, file writes, or test output...
                </div>
              ) : (
                outputEntries.map((item) => {
                  const isStderr = item.channel === 'stderr' || item.channel === 'task_failed';
                  const isDiff = item.channel === 'file_diff';
                  return (
                    <div key={item.id} className="rounded border border-[#1a1d26] bg-[#050507] p-2.5 space-y-1">
                      <div className="flex items-center justify-between gap-2 text-[10.5px] font-mono-data">
                        <span
                          className={`px-1.5 py-0.5 rounded border uppercase ${
                            isStderr
                              ? 'bg-[#ef4444]/10 border-[#ef4444]/35 text-[#fca5a5]'
                              : isDiff
                                ? 'bg-[#22c55e]/10 border-[#22c55e]/35 text-[#86efac]'
                                : 'bg-[#13151d] border-[#272b38] text-[#c4c7d0]'
                          }`}
                        >
                          {item.channel}
                        </span>
                        <span className="text-[#7f8594]">{item.timestamp.slice(11, 19)} UTC</span>
                      </div>
                      <pre
                        className={`font-mono-data text-[11px] whitespace-pre-wrap break-words m-0 ${
                          isStderr ? 'text-[#fca5a5]' : isDiff ? 'text-[#86efac]' : 'text-[#d4d4d8]'
                        }`}
                      >
                        {item.text}
                      </pre>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>
      ) : (
        <div className="p-3 space-y-2 max-h-[500px] overflow-y-auto">
          {events.length === 0 ? (
            <div className="aeo-well p-6 text-center text-[12px] text-[#8a909e]">
              No live SSE events emitted for this session yet. Start or resume plan execution to stream tool loops in real time.
            </div>
          ) : (
            events.map((ev) => (
              <div key={ev.event_id} className="aeo-well p-3 space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="px-1.5 py-0.5 rounded bg-[#13151d] border border-[#242834] font-mono-data text-[10.5px] text-[#8a909e]">
                      #{ev.event_id}
                    </span>
                    <span className="font-mono-data text-[11.5px] font-semibold text-[#f4f4f5] truncate">
                      [{ev.event_type.toUpperCase()}] {ev.task_id || ev.project_id}
                    </span>
                  </div>
                  <span className="font-mono-data text-[10.5px] text-[#8a909e] shrink-0">
                    {ev.timestamp.slice(11, 19)} UTC
                  </span>
                </div>
                {Object.keys(ev.payload || {}).length > 0 && (
                  <pre className="p-2 rounded bg-[#050507] border border-[#161820] font-mono-data text-[11px] text-[#c4c7d0] overflow-x-auto whitespace-pre-wrap">
                    {JSON.stringify(ev.payload, null, 2)}
                  </pre>
                )}
              </div>
            ))
          )}
        </div>
      )}
    </section>
  );
}
