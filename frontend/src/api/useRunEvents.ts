import { useEffect, useRef } from 'react';
import { api, errorText } from './client';
import { AgentProgress, isActive, Run, RunStatus, Section } from './ai';

export function useRunEvents(runId: string | undefined, active: boolean, attempt: number,
  setRun: React.Dispatch<React.SetStateAction<Run | null>>, refresh: () => void,
  setConnection: (message: string) => void) {
  const callbacks = useRef({ refresh, setConnection });
  useEffect(() => { callbacks.current = { refresh, setConnection }; }, [refresh, setConnection]);
  useEffect(() => {
    if (!runId || !active) return;
    const path = '/agent/runs/' + runId;
    const connection = new EventSource('/api/v1' + path + '/events');
    let stopped = false;
    let poll: number | undefined;
    const finish = (run: Run) => {
      if (stopped) return;
      setRun((before) => before?.id === runId ? run : before);
      if (!isActive(run)) {
        connection.close();
        if (poll !== undefined) window.clearInterval(poll);
        callbacks.current.setConnection('');
        callbacks.current.refresh();
      }
    };
    const fallback = async () => {
      try {
        finish(await api<Run>(path));
      } catch (error) {
        if (!stopped) callbacks.current.setConnection(errorText(error));
      }
    };
    connection.onopen = () => {
      callbacks.current.setConnection('');
      if (poll !== undefined) {
        window.clearInterval(poll);
        poll = undefined;
      }
    };
    connection.addEventListener('progress', (event: MessageEvent<string>) => {
      const { step } = JSON.parse(event.data) as { step: string };
      setRun((before) => before?.id === runId ? { ...before, status: 'running', step } : before);
    });
    connection.addEventListener('agent', (event: MessageEvent<string>) => {
      const progress = JSON.parse(event.data) as AgentProgress;
      setRun((before) => {
        if (before?.id !== runId) return before;
        const agents = new Map(before.agents?.map((agent) => [agent.agent_name, agent]));
        agents.set(progress.agent_name, progress);
        return { ...before, agents: [...agents.values()] };
      });
    });
    connection.addEventListener('status', (event: MessageEvent<string>) => {
      const { status } = JSON.parse(event.data) as { status: RunStatus };
      // The terminal snapshot applies access checks and arrives as the done event.
      if (status === 'running') setRun((before) => before?.id === runId ? { ...before, status } : before);
    });
    connection.addEventListener('section', (event: MessageEvent<string>) => {
      const data = JSON.parse(event.data) as { index: number; section: Section };
      setRun((before) => {
        if (before?.id !== runId) return before;
        const result = before.result ?? { query: '', sections: [] };
        const sections = [...result.sections];
        sections[data.index] = data.section;
        return { ...before, result: { ...result, sections } };
      });
    });
    connection.addEventListener('done', (event: MessageEvent<string>) => finish(JSON.parse(event.data) as Run));
    connection.addEventListener('error', (event) => {
      if (event instanceof MessageEvent) {
        const detail = JSON.parse(String(event.data)) as { code: string; message: string };
        callbacks.current.setConnection(detail.message);
        if (detail.code === 'SESSION_REQUIRED') {
          connection.close();
          window.dispatchEvent(new Event('session-expired'));
          return;
        }
      } else {
        callbacks.current.setConnection('事件连接已中断，正在恢复执行状态。');
      }
      if (poll === undefined) {
        void fallback();
        poll = window.setInterval(() => void fallback(), 3000);
      }
    });
    return () => {
      stopped = true;
      connection.close();
      if (poll !== undefined) window.clearInterval(poll);
    };
  }, [runId, active, attempt, setRun]);
}

