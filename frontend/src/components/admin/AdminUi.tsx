/* eslint-disable react-refresh/only-export-components -- Shared primitives and hooks are exported from this internal admin UI module. */
import { useEffect, useState } from 'react';
import { Image as ImageIcon, LoaderCircle, Upload, X } from 'lucide-react';
import { adminUpload } from '../../api/adminClient';

export const adminCard = 'bg-card border-2 border-ink rounded-[20px] shadow-[0_4px_0_#111]';
export const adminInput = 'w-full min-w-0 h-11 rounded-ctl-sm border-2 border-ink/15 bg-white px-3.5 text-[13px] text-ink outline-none focus:border-ink focus:ring-2 focus:ring-sun/70';
export const adminArea = 'w-full min-w-0 rounded-ctl-sm border-2 border-ink/15 bg-white px-3.5 py-3 text-[13px] text-ink outline-none focus:border-ink focus:ring-2 focus:ring-sun/70';
export const adminPrimary = 'inline-flex items-center justify-center gap-2 min-h-10 rounded-ctl-sm border-2 border-ink bg-sun px-4 py-2 text-[12px] font-bold text-ink hover:bg-accent-strong disabled:opacity-50 disabled:cursor-wait cursor-pointer transition-colors';
export const adminSecondary = 'inline-flex items-center justify-center gap-2 min-h-10 rounded-ctl-sm border-2 border-ink/15 bg-white px-4 py-2 text-[12px] font-bold text-ink hover:border-ink hover:bg-surface disabled:opacity-50 cursor-pointer transition-colors';
export const adminDanger = 'inline-flex items-center justify-center gap-2 min-h-10 rounded-ctl-sm border-2 border-[#B4232A] bg-[#FDE2E2] px-4 py-2 text-[12px] font-bold text-[#9A1C24] hover:bg-[#FAD4D5] cursor-pointer transition-colors';

export function useAdminTab(count: number) {
  const [tab, setTab] = useState(0);
  useEffect(() => {
    const onTab = (event: Event) => {
      const index = Number((event as CustomEvent).detail);
      if (Number.isInteger(index) && index >= 0 && index < count) setTab(index);
    };
    window.addEventListener('refsale:admin-tab', onTab);
    return () => window.removeEventListener('refsale:admin-tab', onTab);
  }, [count]);
  return [tab, setTab] as const;
}

/** Closes an admin window or side panel with Escape. */
export function useEscape(onClose: () => void) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
}

export function AdminTitle({ kicker, title, detail, action }: { kicker?: string; title: string; detail?: string; action?: React.ReactNode }) {
  return <div className="flex items-end justify-between gap-4 flex-wrap mb-5">
    <div><div className="text-[10px] uppercase tracking-[0.15em] font-bold text-muted">{kicker || 'Управление'}</div><h1 className="font-display text-[25px] sm:text-[30px] mt-1">{title}</h1>{detail && <p className="text-[12px] text-muted mt-1">{detail}</p>}</div>
    {action}
  </div>;
}

export function AdminBadge({ children, tone = 'default' }: { children: React.ReactNode; tone?: 'default' | 'green' | 'red' | 'blue' | 'purple' | 'amber' }) {
  const colors = { default: 'bg-surface text-ink border-ink/15', green: 'bg-[#DDF5E5] text-[#13723A] border-[#9ED6B0]', red: 'bg-[#FDE2E2] text-[#B4232A] border-[#F2A9AC]', blue: 'bg-[#DCEBFF] text-[#1B5BB0] border-[#9DC3F0]', purple: 'bg-[#EDE4FF] text-[#6326C9] border-[#C4B0F5]', amber: 'bg-[#FFF1C7] text-[#8A5A00] border-[#F0CF72]' };
  return <span className={`inline-flex items-center rounded-full border px-2.5 py-1 text-[10px] leading-none font-bold ${colors[tone]}`}>{children}</span>;
}

export function AdminEmpty({ children = 'Здесь пока нет данных' }: { children?: React.ReactNode }) {
  return <div className={`${adminCard} p-8 text-center text-[13px] text-muted`}>{children}</div>;
}

export function dateLabel(value?: string | null) {
  if (!value) return '—';
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit' });
}

export function priceLabel(value: unknown) {
  const n = Number(value);
  return Number.isFinite(n) ? `${n.toLocaleString('ru-RU')} ₽` : '—';
}

/**
 * A picture for the admin forms (a brand's logo, a category's cover): a
 * preview, «Загрузить» to pick a file from the device, «Убрать» to clear it.
 * The file goes up at once; the form keeps only its /uploads/… address.
 */
export function AdminImageField({ label, value, onChange, prefix, onError, wide = false, allowRemoveBg = false, hint }: {
  label: string; value: string; onChange: (url: string) => void; prefix: string;
  onError: (message: string) => void; wide?: boolean; allowRemoveBg?: boolean; hint?: string;
}) {
  const [busy, setBusy] = useState(false);
  const [removeBg, setRemoveBg] = useState(false);
  const pick = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]; e.target.value = '';
    if (!file) return;
    if (file.size > 10 * 1024 * 1024) { onError('Картинка больше 10 МБ — выберите файл поменьше'); return; }
    setBusy(true);
    try {
      const res = await adminUpload(file, prefix, { removeBg: allowRemoveBg && removeBg });
      onChange(res.url);
      if (res.warning) onError(res.warning);
    } catch (err) { onError((err as Error).message || 'Не удалось загрузить картинку'); }
    setBusy(false);
  };
  return <div>
    <div className="text-[10px] font-bold">{label}</div>
    <div className="mt-1 flex items-center gap-3 rounded-ctl-sm border-2 border-ink/15 bg-white p-2">
      <div className={`${wide ? 'w-28 h-16' : 'w-16 h-16'} shrink-0 rounded-ctl-xs border border-ink/10 overflow-hidden grid place-items-center admin-checker`}>
        {busy ? <LoaderCircle size={18} className="animate-spin" /> : value ? <img src={value} alt="" className={`w-full h-full ${wide ? 'object-cover' : 'object-contain'}`} /> : <ImageIcon size={20} className="text-muted/60" />}
      </div>
      <div className="flex-1 min-w-0 flex flex-wrap items-center gap-2">
        <label className={`${adminPrimary} !min-h-9 !py-1 cursor-pointer ${busy ? 'opacity-50 pointer-events-none' : ''}`}>
          <Upload size={14} />{value ? 'Заменить' : 'Загрузить'}
          <input type="file" accept="image/jpeg,image/png,image/webp,image/gif" onChange={(e) => void pick(e)} className="hidden" disabled={busy} />
        </label>
        {value && !busy && <button type="button" onClick={() => onChange('')} className={`${adminSecondary} !min-h-9 !py-1`}><X size={14} />Убрать</button>}
        {allowRemoveBg && <label className="flex items-center gap-1.5 text-[11px] font-bold cursor-pointer"><input type="checkbox" checked={removeBg} onChange={(e) => setRemoveBg(e.target.checked)} className="accent-primary" />Убрать фон</label>}
      </div>
    </div>
    {hint && <p className="text-[10px] text-muted mt-1">{hint}</p>}
  </div>;
}
