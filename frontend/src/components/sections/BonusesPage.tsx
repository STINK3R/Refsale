import { useEffect, useMemo, useState } from 'react';
import { Clock, Gift, Layers, LogIn, Loader2, Package, RotateCw, Trophy, TriangleAlert, Truck } from 'lucide-react';
import Meerkat from '../mascot/Meerkat';
import SectionHead from '../ui/SectionHead';
import { useAppStore, useAuthStore } from '../../store';
import { getToken } from '../../api/authToken';

/**
 * «Бонусы»: призы из турниров игры кооператива «Кокон» и их сроки.
 * Данные отдаёт API кооператива (тот же сайт, /kokonkoop): вещь нужно забрать —
 * указать адрес — до срока, призовые паки карт — открыть до срока, иначе сгорят.
 * Указать адрес и открыть паки можно только в игре: здесь — список и сроки.
 */

const COOP_API = '/kokonkoop/api';
const COOP_GAME = '/kokonkoop/poker/tournaments.php';

type BonusItem = {
  id: number; title: string; image: string | null; place: string; tournament: string; region_label: string;
  status: string; status_label: string; expires_at: string | null; expires_label: string; created_at_label: string;
  overdue: boolean; track: string; note: string; url: string;
};
type BonusPack = { count: number; title: string; from: string; source: string; expires_at: string; expires_label: string; url: string };
type Bonuses = { items: BonusItem[]; packs: BonusPack[]; player: boolean; server_time?: string };

const URGENT_MS = 48 * 3600 * 1000;

/** «3 д 04:59», «5:07:12», «12:03». */
function clock(ms: number): string {
  const s = Math.max(0, Math.ceil(ms / 1000));
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  const pad = (v: number) => String(v).padStart(2, '0');
  if (d) return `${d} д ${pad(h)}:${pad(m)}`;
  return h ? `${h}:${pad(m)}:${pad(sec)}` : `${pad(m)}:${pad(sec)}`;
}

/** Часы, сверенные с сервером игры: срок не «плывёт», если часы телефона спешат. */
function useNow(offset: number) {
  const [now, setNow] = useState(() => Date.now() + offset);
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now() + offset), 1000);
    return () => window.clearInterval(id);
  }, [offset]);
  return now;
}

const TONE: Record<string, string> = {
  contacts: 'text-[#8A5A00] bg-[#FFF0C2] border-[#F0C75E]',
  ready: 'text-[#13723A] bg-[#DDF5E5] border-[#9ED6B0]',
  sent: 'text-[#1B5BB0] bg-[#DCEBFF] border-[#9DC3F0]',
  delivered: 'text-[#13723A] bg-[#DDF5E5] border-[#9ED6B0]',
  expired: 'text-[#B4232A] bg-[#FDE2E2] border-[#F2A9AC]',
  refused: 'text-muted bg-surface border-line',
  packs: 'text-[#6326C9] bg-[#EDE4FF] border-[#C4B0F5]',
};

function Pill({ tone, children }: { tone: string; children: React.ReactNode }) {
  return <span className={`inline-flex h-7 items-center rounded-full border-2 px-2.5 text-[12px] font-bold whitespace-nowrap ${TONE[tone] || TONE.refused}`}>{children}</span>;
}

function Thumb({ src, kind }: { src?: string | null; kind: 'item' | 'packs' }) {
  const [broken, setBroken] = useState(false);
  const icon = kind === 'packs' ? <Layers size={28} strokeWidth={2} /> : <Gift size={28} strokeWidth={2} />;
  return (
    <span className={`grid h-[76px] w-[76px] max-sm:h-16 max-sm:w-16 shrink-0 place-items-center overflow-hidden rounded-[18px] border-2 border-ink ${kind === 'packs' ? 'bg-[#EDE4FF] text-[#6326C9]' : 'bg-sun-soft text-ink'}`}>
      {src && !broken ? <img src={src} alt="" loading="lazy" onError={() => setBroken(true)} className="h-full w-full object-cover" /> : icon}
    </span>
  );
}

/** Срок: дата и живой отсчёт; меньше двух суток — красным. */
function Deadline({ verb, at, label, now }: { verb: string; at: string; label: string; now: number }) {
  const left = new Date(at).getTime() - now;
  const urgent = left < URGENT_MS;
  return (
    <div className={`mt-3 flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-[14px] border-2 px-3 py-2 text-[13.5px] ${urgent ? 'border-[#F2A9AC] bg-[#FFF1F1] text-[#8F1D23]' : 'border-[#F0C75E] bg-[#FFF8DC] text-[#5C4300]'}`}>
      <Clock size={16} strokeWidth={2.2} className="shrink-0" />
      <span className="min-w-0 flex-1">{verb} до <b className="whitespace-nowrap">{label}</b></span>
      <span className="font-display text-[19px] leading-none tabular-nums whitespace-nowrap" aria-label={`Осталось ${clock(left)}`}>
        {left > 0 ? clock(left) : 'срок истёк'}
      </span>
    </div>
  );
}

function Card({ accent, children }: { accent: string; children: React.ReactNode }) {
  return (
    <article className="relative overflow-hidden rounded-[22px] max-sm:rounded-[18px] border-2 border-ink bg-card shadow-[0_4px_0_#111] p-5 max-sm:p-4">
      <span className={`absolute inset-y-0 left-0 w-1.5 ${accent}`} aria-hidden />
      {children}
    </article>
  );
}

export default function BonusesPage() {
  const { user, openAuth } = useAuthStore();
  const settings = useAppStore((s) => s.settings);
  const coopOpen = settings.kokonkoop_enabled === 'true';
  const [data, setData] = useState<Bonuses | null>(null);
  const [error, setError] = useState('');
  const [offset, setOffset] = useState(0);
  const [reload, setReload] = useState(0);
  const now = useNow(offset);

  useEffect(() => {
    if (!user) return;
    let live = true;
    const token = getToken();
    fetch(`${COOP_API}/poker/bonuses`, { headers: token ? { Authorization: `Bearer ${token}` } : {}, cache: 'no-store' })
      .then(async (res) => {
        // Не участник кооператива (или заявка ещё не одобрена): бонусов нет
        if (res.status === 401 || res.status === 403) return { items: [], packs: [], player: false } as Bonuses;
        const body = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(body.error || 'Не удалось загрузить бонусы');
        return body as Bonuses;
      })
      .then((d) => {
        if (!live) return;
        setData(d); setError('');
        if (d.server_time) setOffset(new Date(d.server_time).getTime() - Date.now());
      })
      .catch((e: Error) => { if (live) setError(e.message || 'Не удалось загрузить бонусы'); });
    return () => { live = false; };
  }, [user, reload]);

  const { active, packs, history } = useMemo(() => {
    const items = data?.items || [];
    const dead = (i: BonusItem) => i.status === 'expired' || i.overdue || (i.status === 'contacts' && !!i.expires_at && new Date(i.expires_at).getTime() <= now);
    return {
      active: items.filter((i) => ['contacts', 'ready', 'sent'].includes(i.status) && !dead(i)),
      packs: (data?.packs || []).filter((p) => new Date(p.expires_at).getTime() > now),
      history: items.filter((i) => ['delivered', 'refused', 'expired'].includes(i.status) || dead(i)),
    };
  }, [data, now]);

  if (!user) {
    return (
      <div className="max-w-lg mx-auto px-5 pt-[calc(var(--header-h,104px)+56px)] pb-24 text-center">
        <Meerkat pose="jump" width={150} decorative className="mx-auto mb-5" />
        <h1 className="font-display text-[38px] leading-none text-text mb-3">Бонусы</h1>
        <p className="text-sm text-muted mb-7">Войдите, чтобы видеть свои призы и сроки, до которых их нужно забрать.</p>
        <button onClick={() => openAuth('login')} className="btn-primary px-8 h-12 text-[15px]"><LogIn size={17} /> Войти</button>
      </div>
    );
  }

  const nothing = data && !active.length && !packs.length && !history.length;
  // Ближайший срок, если до него меньше двух суток, — одной строкой сверху
  const soon = [
    ...active.filter((i) => i.status === 'contacts' && i.expires_at).map((i) => ({ at: i.expires_at as string, text: `«${i.title}» — укажите адрес` })),
    ...packs.map((p) => ({ at: p.expires_at, text: `${p.title} — откройте` })),
  ].sort((a, b) => a.at.localeCompare(b.at))[0];
  const soonLeft = soon ? new Date(soon.at).getTime() - now : Infinity;

  return (
    <main className="pt-[calc(var(--header-h,104px)+28px)] pb-28 max-md:pb-16 min-h-screen">
      <div className="max-w-[980px] mx-auto px-8 max-sm:px-4">
        <SectionHead label="Бонусы" title="Призы и сроки" level={1} className="!mb-3" />
        <p className="max-w-[640px] text-[15px] max-sm:text-[14px] text-muted">
          Призы из турниров игры кооператива «Кокон». У каждого есть срок: вещь нужно забрать — указать адрес, паки карт — открыть. Не успели — приз сгорает.
        </p>

        {error && (
          <div role="alert" className="mt-8 flex flex-wrap items-center gap-3 rounded-[18px] border-2 border-[#F2A9AC] bg-[#FFF1F1] p-4 text-[14px] text-[#8F1D23]">
            <TriangleAlert size={18} className="shrink-0" /><span className="flex-1">{error}</span>
            <button onClick={() => { setError(''); setReload((r) => r + 1); }} className="btn-outline btn-sm"><RotateCw size={14} /> Ещё раз</button>
          </div>
        )}

        {!data && !error && <div className="py-24 grid place-items-center text-muted"><Loader2 className="animate-spin" size={28} /></div>}

        {nothing && (
          <div className="py-20 text-center">
            <Meerkat pose="thinking" width={150} decorative className="mx-auto" />
            <div className="font-display text-[28px] text-text mt-6">Бонусов пока нет</div>
            <p className="text-[14px] text-muted mt-3 mb-8 max-w-[420px] mx-auto">Они появятся, когда вы займёте призовое место в турнире: вещь, паки карт героев.</p>
            {coopOpen && data?.player && <a href={COOP_GAME} data-own-nav className="btn-outline">Турниры игры</a>}
          </div>
        )}

        {soon && soonLeft > 0 && soonLeft < URGENT_MS && (
          <div className="mt-8 flex items-center gap-3 rounded-[18px] border-2 border-ink bg-[#FF5A5F] px-4 py-3 text-white shadow-[0_4px_0_#111]">
            <TriangleAlert size={20} className="shrink-0" />
            <span className="flex-1 text-[14px] font-semibold leading-snug">Скоро сгорит: {soon.text}</span>
            <span className="font-display text-[20px] leading-none tabular-nums whitespace-nowrap">{clock(soonLeft)}</span>
          </div>
        )}

        {(active.length > 0 || packs.length > 0) && (
          <section className="mt-8 grid gap-4">
            {active.map((i) => (
              <Card key={`i${i.id}`} accent={i.status === 'contacts' ? 'bg-[#F5B800]' : i.status === 'sent' ? 'bg-[#3E8BE6]' : 'bg-[#30A46C]'}>
                <div className="flex gap-4 max-sm:gap-3">
                  <Thumb src={i.image} kind="item" />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5 text-[12.5px] text-muted"><Trophy size={13} className="shrink-0" /><span className="truncate">{i.place} · {i.tournament}</span></div>
                        <h2 className="mt-1 font-display text-[22px] max-sm:text-[19px] leading-tight text-ink">{i.title}</h2>
                      </div>
                      <Pill tone={i.status}>{i.status === 'sent' ? 'В пути' : i.status_label}</Pill>
                    </div>
                    {i.status === 'ready' && <p className="mt-2 text-[13.5px] text-muted">Адрес получен, готовим отправку. Поменять адрес можно в игре, пока приз не отправлен.</p>}
                    {i.status === 'sent' && <p className="mt-2 flex items-start gap-1.5 text-[13.5px] text-muted"><Truck size={15} className="mt-0.5 shrink-0" /><span className="min-w-0">{i.track ? <>Трек или способ: <b className="text-ink">{i.track}</b></> : 'Приз отправлен.'}</span></p>}
                    {i.note && <p className="mt-2 text-[13px] text-muted">Клуб: {i.note}</p>}
                  </div>
                </div>
                {i.status === 'contacts' && i.expires_at && <Deadline verb="Указать адрес" at={i.expires_at} label={i.expires_label} now={now} />}
                {coopOpen && (
                  <div className="mt-4 flex justify-end max-sm:block">
                    <a href={i.url} data-own-nav className={`${i.status === 'contacts' ? 'btn-primary' : 'btn-outline'} h-11 px-6 text-[14px] max-sm:w-full`}>
                      {i.status === 'contacts' ? <><Package size={16} /> Указать адрес</> : 'Подробнее в игре'}
                    </a>
                  </div>
                )}
              </Card>
            ))}
            {packs.map((p) => (
              <Card key={`p${p.expires_at}${p.from}`} accent="bg-[#8E4EC6]">
                <div className="flex gap-4 max-sm:gap-3">
                  <Thumb kind="packs" />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0">
                        {p.from && <div className="flex items-center gap-1.5 text-[12.5px] text-muted"><Trophy size={13} className="shrink-0" /><span className="truncate">{p.from}</span></div>}
                        <h2 className="mt-1 font-display text-[22px] max-sm:text-[19px] leading-tight text-ink">{p.title}</h2>
                      </div>
                      <Pill tone="packs">Паки карт</Pill>
                    </div>
                    <p className="mt-2 text-[13.5px] text-muted">Лежат в коллекции героев. В каждом паке минимум одна новая карта.</p>
                  </div>
                </div>
                <Deadline verb="Открыть" at={p.expires_at} label={p.expires_label} now={now} />
                {coopOpen && (
                  <div className="mt-4 flex justify-end max-sm:block">
                    <a href={p.url} data-own-nav className="btn-primary h-11 px-6 text-[14px] max-sm:w-full"><Layers size={16} /> Открыть паки</a>
                  </div>
                )}
              </Card>
            ))}
          </section>
        )}

        {!coopOpen && (active.length > 0 || packs.length > 0) && (
          <p className="mt-4 text-[13px] text-muted">Раздел кооператива сейчас закрыт — забрать призы можно будет, когда он откроется.</p>
        )}

        {history.length > 0 && (
          <section className="mt-12">
            <h2 className="font-display text-[26px] max-sm:text-[22px] text-ink mb-4">История</h2>
            <ul className="divide-y-2 divide-line rounded-[22px] max-sm:rounded-[18px] border-2 border-ink bg-card overflow-hidden">
              {history.map((i) => {
                const dead = i.status === 'expired' || i.status === 'contacts';
                return (
                  <li key={i.id} className="flex items-center gap-3 px-4 py-3">
                    <span className="grid h-10 w-10 shrink-0 place-items-center rounded-[12px] bg-surface text-muted"><Gift size={18} /></span>
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-[14.5px] font-semibold text-ink">{i.title}</div>
                      <div className="truncate text-[12.5px] text-muted">{i.place} · {i.tournament}{dead && i.expires_label ? ` · срок был до ${i.expires_label}` : ''}</div>
                    </div>
                    <Pill tone={dead ? 'expired' : i.status}>{dead ? 'Срок истёк' : i.status_label}</Pill>
                  </li>
                );
              })}
            </ul>
          </section>
        )}

        {data && !nothing && (
          <p className="mt-8 flex items-start gap-2 text-[12.5px] text-light">
            <Clock size={14} className="mt-0.5 shrink-0" />
            За 2 дня до конца срока игра пришлёт напоминание. Указанный вовремя адрес сроком больше не ограничен — приз отправят.
          </p>
        )}
      </div>
    </main>
  );
}
