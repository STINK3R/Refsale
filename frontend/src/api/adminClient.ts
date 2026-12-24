/**
 * RefSale admin API. The admin's session is an HttpOnly cookie: scripts (ours or
 * anybody's that slipped into a page of this site) cannot read or copy it. The
 * header below is what makes the server look at it, so the shop's own requests
 * in the same browser stay a customer's.
 */
export type AdminWho = { id: number; username: string; display_name: string; is_owner: boolean };
let signedIn = false;

function expired() {
  if (!signedIn) return;
  signedIn = false;
  window.dispatchEvent(new Event('refsale:admin-expired'));
}

export async function adminRequest<T = unknown>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers || {});
  headers.set('X-Admin-Request', '1');
  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
  const res = await fetch(path, { ...init, headers, credentials: 'same-origin' });
  if (res.status === 401 && path !== '/api/admin/login') expired();
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Ошибка сервера (${res.status})`);
  return data as T;
}

/** Who is signed in, or null. */
export async function adminWho(): Promise<AdminWho | null> {
  // The token used to lie here, readable by any script
  localStorage.removeItem('admin_session');
  try {
    const who = await adminRequest<AdminWho>('/api/admin/whoami');
    signedIn = true;
    return who;
  } catch { return null; }
}

export async function adminLogin(username: string, password: string): Promise<AdminWho> {
  await adminRequest('/api/admin/login', { method: 'POST', body: JSON.stringify({ username, password }) });
  const who = await adminWho();
  if (!who) throw new Error('Браузер не сохранил вход. Разрешите cookie для этого сайта.');
  return who;
}

/** Ends the session on the server too, together with the cooperative's and the game's. */
export async function adminLogout() {
  signedIn = false;
  await adminRequest('/api/admin/logout', { method: 'POST' });
}

export async function adminUpload(file: File, prefix = 'admin', options: { removeBg?: boolean } = {}) {
  const form = new FormData();
  form.append('file', file);
  form.append('prefix', prefix);
  // Product photos: the server cuts the background out and saves a transparent PNG
  if (options.removeBg) form.append('remove_bg', '1');
  return adminRequest<{ url: string; background_removed?: boolean; warning?: string }>('/api/admin/upload', { method: 'POST', body: form });
}

/** A file only an admin may fetch (it needs the session): saved through a blob. */
export async function adminDownload(path: string, filename: string) {
  const res = await fetch(path, { headers: { 'X-Admin-Request': '1' }, credentials: 'same-origin' });
  if (res.status === 401) expired();
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.error || `Ошибка сервера (${res.status})`);
  }
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement('a');
  a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
