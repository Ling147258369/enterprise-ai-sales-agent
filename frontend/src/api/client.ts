export type Row = { id: string; version: number; [key: string]: string | number | boolean | null | undefined };
export type User = Row & {
  display_name: string;
  role: 'sales' | 'manager' | 'admin';
  csrf_token?: string;
};
export type Page = { items: Row[]; next_cursor: string | null };

let csrf = '';

export function setCsrf(value: string) {
  csrf = value;
}

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

export function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === 'VERSION_CONFLICT') return '记录已由其他人更新。请重新加载后再提交。';
    if (error.code === 'SESSION_REQUIRED') return '登录已失效，请重新登录。';
    return error.message;
  }
  return '无法连接服务，请检查网络和后端状态。';
}

export async function api<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const multipart = body instanceof FormData;
  const response = await fetch('/api/v1' + path, {
    method,
    credentials: 'same-origin',
    headers: {
      ...(multipart ? {} : { 'Content-Type': 'application/json' }),
      ...(method === 'GET' ? {} : { 'X-CSRF-Token': csrf }),
    },
    ...(body === undefined ? {} : { body: multipart ? body : JSON.stringify(body) }),
  });
  const result = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401 && path !== '/auth/login' && path !== '/auth/me') {
      window.dispatchEvent(new Event('session-expired'));
    }
    throw new ApiError(response.status, result?.error?.code ?? 'UNKNOWN', result?.error?.message ?? '服务请求失败，请重试。');
  }
  if (!result || !('data' in result)) throw new Error('Invalid API response');
  return result.data as T;
}

const shanghaiTime = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  dateStyle: 'medium',
  timeStyle: 'short',
});

export function localTime(value: unknown) {
  if (!value) return '—';
  const date = typeof value === 'number' ? new Date(value) : new Date(String(value));
  return Number.isNaN(date.getTime()) ? '—' : shanghaiTime.format(date);
}

export const stages: Record<string, string> = {
  needs_confirmed: '需求确认',
  solution: '方案沟通',
  negotiation: '商务谈判',
  won: '已成交',
  lost: '已失败',
};
export const statuses: Record<string, string> = {
  open: '待处理',
  in_progress: '进行中',
  done: '已完成',
  cancelled: '已取消',
};
