import { useEffect, useMemo, useState } from 'react';
import type { MorningReportResponse, ProjectSummary } from '../../types';

export type DiagramTab = 'dag' | 'convergence' | 'sequence' | 'mermaid';
export type TaskFilter = 'all' | 'repaired' | 'diffs' | 'failed';
export type MermaidDiagramKey = 'dag_mermaid' | 'repair_sequence_mermaid' | 'cost_chart_mermaid';

export function useMorningReport({
  activeProject,
  reportData,
  busy,
  onGenerateReport,
}: {
  activeProject: ProjectSummary | null;
  reportData: MorningReportResponse | null;
  busy: string | null;
  onGenerateReport: () => Promise<void>;
}) {
  const [diagramTab, setDiagramTab] = useState<DiagramTab>('dag');
  const [taskFilter, setTaskFilter] = useState<TaskFilter>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [expandedTasks, setExpandedTasks] = useState<Record<string, boolean>>({});
  const [showSpec, setShowSpec] = useState(false);
  const [mermaidKey, setMermaidKey] = useState<MermaidDiagramKey>('dag_mermaid');
  const [signOffState, setSignOffState] = useState<Record<string, boolean>>({});

  const dossier = reportData?.dossier || null;

  useEffect(() => {
    if (activeProject && !reportData && busy !== 'report') {
      void onGenerateReport();
    }
  }, [activeProject?.project_id]);

  useEffect(() => {
    if (!dossier) return;
    const init: Record<string, boolean> = {};
    const target =
      dossier.tasks.find((t) => t.status === 'FAILED' || t.was_repaired) || dossier.tasks[0];
    if (target) {
      init[target.task_id] = true;
      setSelectedTaskId(target.task_id);
    }
    setExpandedTasks(init);

    const storageKey = `aeo_signoff_${dossier.project.id}_v${dossier.graph.version}`;
    try {
      const saved = window.localStorage.getItem(storageKey);
      if (saved) {
        setSignOffState(JSON.parse(saved));
      } else {
        const defaults: Record<string, boolean> = {};
        for (const item of dossier.review_checklist) {
          defaults[item.id] = item.checked;
        }
        setSignOffState(defaults);
      }
    } catch {
      // Ignore storage error
    }
  }, [dossier?.project.id, dossier?.graph.version, dossier?.generated_at]);

  const toggleChecklistItem = (id: string) => {
    if (!dossier) return;
    const next = { ...signOffState, [id]: !signOffState[id] };
    setSignOffState(next);
    try {
      window.localStorage.setItem(
        `aeo_signoff_${dossier.project.id}_v${dossier.graph.version}`,
        JSON.stringify(next)
      );
    } catch {
      // Ignore storage error
    }
  };

  const toggleTaskExpanded = (taskId: string) => {
    setExpandedTasks((prev) => ({ ...prev, [taskId]: !prev[taskId] }));
  };

  const filteredTasks = useMemo(() => {
    if (!dossier) return [];
    return dossier.tasks.filter((t) => {
      if (taskFilter === 'repaired' && !t.was_repaired) return false;
      if (taskFilter === 'diffs' && !t.diff_excerpt && t.changed_files.length === 0) return false;
      if (taskFilter === 'failed' && t.status !== 'FAILED' && t.failures.length === 0) return false;
      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase();
        const hit =
          t.task_id.toLowerCase().includes(q) ||
          t.title.toLowerCase().includes(q) ||
          t.changed_files.some((fp) => fp.toLowerCase().includes(q));
        if (!hit) return false;
      }
      return true;
    });
  }, [dossier, taskFilter, searchQuery]);

  const selectAndScrollTask = (tid: string) => {
    setSelectedTaskId(tid);
    setTaskFilter('all');
    setExpandedTasks((prev) => ({ ...prev, [tid]: true }));
    window.setTimeout(() => {
      const el = document.getElementById(`dossier-task-${tid}`);
      el?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 50);
  };

  const downloadBlob = (content: string, filename: string, mime: string) => {
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  const openHtmlInNewTab = () => {
    if (!reportData?.html) return;
    const blob = new Blob([reportData.html], { type: 'text/html;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    window.open(url, '_blank', 'noopener,noreferrer');
  };

  return {
    dossier,
    diagramTab,
    setDiagramTab,
    taskFilter,
    setTaskFilter,
    searchQuery,
    setSearchQuery,
    selectedTaskId,
    expandedTasks,
    toggleTaskExpanded,
    showSpec,
    setShowSpec,
    mermaidKey,
    setMermaidKey,
    signOffState,
    toggleChecklistItem,
    filteredTasks,
    selectAndScrollTask,
    downloadBlob,
    openHtmlInNewTab,
  };
}
