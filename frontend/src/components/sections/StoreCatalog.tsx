import { useEffect, useMemo, useRef, useState, useCallback, memo } from 'react';
import { useSearchParams } from 'react-router-dom';
import { m, AnimatePresence } from 'framer-motion';
import { Search, X, ChevronLeft, ChevronRight, MessageCircle, Plus, Minus, Trash2, Check, Maximize2, Heart, Gift, ExternalLink } from 'lucide-react';
import {
  useAppStore, useCartStore, useNotificationStore, usePromoStore, useFavoritesStore, useActiveCategory, useAuthStore,
  priceFor, promoKey, cartKey, codesForCategory,
} from '../../store';
import { formatPrice, unescapeHtml } from '../../utils/format';
import { isHex, readable } from '../../utils/colors';
import { priceInfo, availableVariants, type PriceInfo } from '../../utils/prices';
import { askSeller, askToFind } from '../../utils/askSeller';
import { useNewsStore } from '../../store/news';
import Lightbox from '../ui/Lightbox';
import Meerkat, { type MeerkatPose } from '../mascot/Meerkat';
import ThinkingMeerkat from '../mascot/ThinkingMeerkat';

import useScrollLock, { glideToElement } from '../../hooks/useScrollLock';
import BrandMarquee from './BrandMarquee';
import { Eyebrow } from '../ui/SectionHead';
import ProductReviews from '../reviews/ProductReviews';
import { reviewsWord } from '../../utils/words';
import type { CartItem, Category, Product, ProductVariant } from '../../types';

const PAGE = 12;
const EASE = [0.22, 1, 0.36, 1] as const;

const BADGES: Record<string, string> = {
  new: 'Новинка', hit: 'Бестселлер', sale: 'Выгодно', rare: 'Редкое', custom: 'Под заказ', vip: 'Premium',
};

/** The plate on a product: a preset by its code, or the admin's own words. */
function badgeLabel(badge?: string | null): string {
  const b = (badge || '').trim();
  if (!b) return '';
  return BADGES[b] || unescapeHtml(b).slice(0, 24);
}

export default function StoreCatalog() {
  const { products, subcategories, loading } = useAppStore();
  const user = useAuthStore((s) => s.user);
  const category = useActiveCategory();
  const prices = usePromoStore((s) => s.prices);
  const promoCodes = usePromoStore((s) => s.codes);
  const firstPurchaseCoupon = usePromoStore((s) => s.firstPurchaseCoupon);
  const welcomeOffer = usePromoStore((s) => s.firstPurchaseOffer);
  const [subcategory, setSubcategory] = useState<number | null>(null);
  const [query, setQuery] = useState('');
  const [debounced, setDebounced] = useState('');
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const [shown, setShown] = useState(PAGE);
  const [selected, setSelected] = useState<Product | null>(null);
  const [variantFor, setVariantFor] = useState<Product | null>(null);
  const categoryId = category?.id ?? null;
  const welcomeCoupon = firstPurchaseCoupon?.userId === user?.id ? firstPurchaseCoupon : null;

  // From the main page: ?product=12 opens that product in its category. The
  // window opens as the page renders; the effect then puts its category in
  // the address in place of the product.
  const [params, setParams] = useSearchParams();
  const handoffProduct = Number(params.get('product')) || 0;
  const ready = !loading && products.length > 0;
  const [handled, setHandled] = useState(0);
  // Once the address lets go of the product, the same one can be asked again
  // (a review's product plate clicked twice)
  if (!handoffProduct && handled) setHandled(0);
  if (ready && handoffProduct && handoffProduct !== handled) {
    setHandled(handoffProduct);
    const p = products.find((x) => x.id === handoffProduct);
    if (p) setSelected(p);
  }
  useEffect(() => {
    if (!ready || !handoffProduct) return;
    const target = products.find((x) => x.id === handoffProduct);
    setParams(target?.category_id ? { c: String(target.category_id) } : {}, { replace: true });
  }, [ready, handoffProduct, products, setParams]);

  // An open catalog has shown its new products: the menu's dot goes
  useEffect(() => {
    if (!ready) return;
    useNewsStore.getState().markSeen('products', products.reduce((m, p) => Math.max(m, p.id), 0));
  }, [ready, products]);

  // A new category page starts from the top of its list.
  const [seenCategory, setSeenCategory] = useState(categoryId);
  if (seenCategory !== categoryId) {
    setSeenCategory(categoryId);
    setSubcategory(null);
    setShown(PAGE);
  }
  // A brand picked in the strip on the main page arrives as ?b=7
  const brandParam = Number(params.get('b')) || 0;
  const [brandHandled, setBrandHandled] = useState(0);
  if (brandParam && brandParam !== brandHandled && subcategories.some((s) => s.id === brandParam && s.category_id === categoryId)) {
    setBrandHandled(brandParam);
    setSubcategory(brandParam);
  }
  useEffect(() => {
    if (!brandParam || brandHandled !== brandParam) return;
    setParams((p) => { p.delete('b'); return p; }, { replace: true });
    setTimeout(() => glideToElement('#catalog-filters'), 300);
  }, [brandParam, brandHandled, setParams]);

  const onSearch = (v: string) => {
    setQuery(v);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => { setDebounced(v.trim().toLowerCase()); setShown(PAGE); }, 220);
  };

  const inCategory = useMemo(
    () => (categoryId ? products.filter((p) => p.category_id === categoryId) : products),
    [products, categoryId],
  );
  // Chips for what has products, plus a brand picked from the strip even
  // before it has any (its empty list then offers to find it)
  const subs = useMemo(
    () => subcategories.filter((s) => s.category_id === categoryId && (s.id === subcategory || inCategory.some((p) => p.subcategory_id === s.id))),
    [subcategories, categoryId, inCategory, subcategory],
  );
  const brands = useMemo(
    () => subcategories.filter((s) => s.category_id === categoryId && s.is_brand),
    [subcategories, categoryId],
  );
  const pickBrand = (id: number) => {
    setQuery(''); setDebounced(''); setSubcategory(id); setShown(PAGE);
    glideToElement('#catalog-filters');
  };

  const filtered = useMemo(() => {
    let list = inCategory;
    if (debounced) {
      list = list.filter((p) => p.name.toLowerCase().includes(debounced) || (p.description || '').toLowerCase().includes(debounced));
    } else if (subcategory) {
      list = list.filter((p) => p.subcategory_id === subcategory);
    }
    return [...list].sort((a, b) => Number(b.is_available !== false) - Number(a.is_available !== false));
  }, [inCategory, subcategory, debounced]);

  const visible = filtered.slice(0, shown);
  // The codes on that lower something here — a food code says nothing on perfume
  const categoryCodes = useMemo(
    () => codesForCategory(promoCodes, categoryId, inCategory.map((p) => p.id)).map((c) => c.code),
    [promoCodes, categoryId, inCategory],
  );
  const activeSub = !debounced && subcategory ? subcategories.find((x) => x.id === subcategory) : undefined;
  const requestText = category?.request_text?.trim()
    || 'Не нашли нужный товар? Отправьте название — найдём и привезём: в наличии 90% ассортимента сетевых магазинов.';
  const promoCount = useMemo(
    () => inCategory.filter((p) => prices[String(p.id)] != null || (p.variants || []).some((v) => prices[promoKey(p.id, v.id)] != null)).length,
    [inCategory, prices],
  );

  return (
    <section id="catalog" className="pt-8 pb-24 max-md:pt-6 max-md:pb-14">
      {brands.length >= 3 && (
        <div className="mb-12 max-md:mb-8">
          <BrandMarquee brands={brands} onPick={(b) => pickBrand(b.id)} label={`Бренды · ${category?.name || ''}`} />
        </div>
      )}
      <div className="max-w-[1440px] mx-auto px-8 max-sm:px-5">
        <div className="flex items-end justify-between gap-10 pb-6 max-md:flex-col max-md:items-stretch max-md:gap-5">
          <div>
            <Eyebrow className="mb-4">Каталог</Eyebrow>
            {/* A highlighter stroke in the category's strong colour */}
            <h2 className="font-display text-[clamp(34px,4.4vw,60px)] leading-[1.02] text-ink">
              <span className="marker">{category?.name || 'Каталог'}</span>
            </h2>
          </div>
          <label className="relative w-[340px] max-md:w-full block">
            <Search size={18} strokeWidth={2.2} className="absolute left-4 top-1/2 -translate-y-1/2 text-ink" />
            <input
              value={query}
              onChange={(e) => onSearch(e.target.value)}
              placeholder={category ? `Поиск: ${category.name.toLowerCase()}` : 'Поиск товаров'}
              className="field !h-12 !pl-11 !border-2 !border-ink"
              aria-label="Поиск товаров"
            />
          </label>
        </div>

        {welcomeCoupon && (
          <m.div
            initial={{ opacity: 0, y: 12, scale: 0.99 }} animate={{ opacity: 1, y: 0, scale: 1 }}
            transition={{ duration: 0.4, ease: EASE }}
            className="mb-5 flex items-center gap-4 rounded-[22px] border-2 border-ink bg-accent-strong p-4 shadow-[0_4px_0_#111] max-sm:items-start max-sm:gap-3 max-sm:rounded-[18px] max-sm:p-3.5"
          >
            <span className="grid h-12 w-12 shrink-0 place-items-center rounded-[15px] border-2 border-ink bg-card text-primary max-sm:h-10 max-sm:w-10"><Gift size={22} strokeWidth={2.3} /></span>
            <div className="min-w-0 flex-1">
              <div className="font-display text-[20px] leading-tight text-ink max-sm:text-[17px]">Подарок к первой покупке</div>
              <p className="mt-1 text-[13px] font-semibold leading-snug text-ink/75 max-sm:text-[12px]">Промокод <span className="font-extrabold tracking-[0.06em]">{welcomeCoupon.code}</span> закреплён за вами и применится автоматически{welcomeCoupon.expiresAt ? ` · действует до ${new Date(welcomeCoupon.expiresAt).toLocaleDateString('ru-RU')}` : ''}.</p>
            </div>
            <span className="shrink-0 rounded-full border-2 border-ink bg-card px-3.5 py-2 text-[14px] font-extrabold text-primary max-sm:px-2.5 max-sm:py-1.5 max-sm:text-[12px]">−{formatPrice(welcomeCoupon.discountAmount)}</span>
          </m.div>
        )}

        {!user && welcomeOffer > 0 && (
          <m.button
            type="button"
            onClick={() => useAuthStore.getState().openAuth('register', `Создайте аккаунт — и −${formatPrice(welcomeOffer)} на первую покупку применятся сами.`)}
            initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.4, ease: EASE }}
            className="mb-5 flex w-full items-center gap-4 rounded-[22px] border-2 border-ink bg-accent-strong p-4 text-left shadow-[0_4px_0_#111] max-sm:gap-3 max-sm:rounded-[18px] max-sm:p-3.5"
          >
            <span className="grid h-12 w-12 shrink-0 place-items-center rounded-[15px] border-2 border-ink bg-card text-primary max-sm:h-10 max-sm:w-10"><Gift size={22} strokeWidth={2.3} /></span>
            <span className="min-w-0 flex-1">
              <span className="block font-display text-[20px] leading-tight text-ink max-sm:text-[17px]">Дарим −{formatPrice(welcomeOffer)} на первую покупку</span>
              <span className="mt-1 block text-[13px] font-semibold leading-snug text-ink/75 max-sm:text-[12px]">Зарегистрируйтесь — промокод выдадим сразу, он применится сам.</span>
            </span>
            <span className="shrink-0 rounded-full border-2 border-ink bg-card px-3.5 py-2 text-[13px] font-extrabold text-ink max-sm:hidden">Получить</span>
          </m.button>
        )}

        {category && <FindPlate text={requestText} onAsk={() => askToFind(category.name)} className="mt-2 mb-2" />}

        <div id="catalog-filters" className="flex items-center justify-between gap-6 pt-6 max-md:flex-col max-md:items-start max-md:gap-4">
          {!debounced && subs.length > 0 ? (
            <div className="flex gap-2 overflow-x-auto scrollbar-hide max-w-full">
              <Tab active={subcategory === null} onClick={() => { setSubcategory(null); setShown(PAGE); }} count={inCategory.length}>Все</Tab>
              {subs.map((s) => (
                <Tab
                  key={s.id}
                  active={subcategory === s.id}
                  onClick={() => { setSubcategory(s.id); setShown(PAGE); }}
                  count={inCategory.filter((p) => p.subcategory_id === s.id).length}
                  image={s.is_brand ? undefined : s.image}
                >
                  {s.name}
                </Tab>
              ))}
            </div>
          ) : <div className="text-[13px] text-muted">{debounced ? `Найдено: ${filtered.length}` : ''}</div>}
          <div className="text-[13px] font-semibold text-muted shrink-0">
            {categoryCodes.length
              ? <>Цены по {categoryCodes.length > 1 ? 'промокодам' : 'промокоду'} {categoryCodes.map((c) => <span key={c} className="px-2 py-0.5 mr-1 rounded-full bg-primary text-white tracking-[0.06em]">{c}</span>)}· {promoCount} {plural(promoCount, 'позиция', 'позиции', 'позиций')} дешевле</>
              : 'Цены без промокода — с ним будет дешевле'}
          </div>
        </div>

        {activeSub && (activeSub.slogan?.trim() || activeSub.description?.trim() || activeSub.image) && (
          <m.div
            key={activeSub.id}
            initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.45, ease: EASE }}
            className="mt-8 flex items-center gap-6 max-sm:gap-4 rounded-[24px] max-sm:rounded-[20px] border-2 border-ink p-6 max-sm:p-4"
            style={{ background: isHex(activeSub.accent_color) ? readable(activeSub.accent_color!.trim(), 9) : 'var(--color-accent)' }}
          >
            {activeSub.image && (
              <span className="w-24 h-24 max-sm:w-16 max-sm:h-16 shrink-0 rounded-[18px] max-sm:rounded-[14px] bg-card border-2 border-ink grid place-items-center overflow-hidden p-2">
                <img src={activeSub.image} alt="" className="max-w-full max-h-full object-contain" />
              </span>
            )}
            <div className="min-w-0">
              <div className="font-display text-[28px] max-sm:text-[21px] leading-tight text-ink">{activeSub.slogan?.trim() || activeSub.name}</div>
              {activeSub.description?.trim() && <p className="mt-2 text-[14.5px] max-sm:text-[13.5px] leading-relaxed text-ink/75 whitespace-pre-line">{activeSub.description}</p>}
            </div>
          </m.div>
        )}

        <div className="mt-12">
          {loading ? (
            <div className="grid grid-cols-4 gap-5 max-lg:grid-cols-3 max-md:grid-cols-2 max-sm:gap-3">
              {Array.from({ length: 8 }).map((_, i) => (
                <div key={i} className="animate-pulse rounded-[22px] border-2 border-line p-2">
                  <div className="aspect-square rounded-[12px] max-sm:rounded-[9px] bg-tile" />
                  <div className="h-3.5 bg-ink/[0.05] w-3/4 mt-5" />
                  <div className="h-3.5 bg-ink/[0.05] w-1/3 mt-3" />
                </div>
              ))}
            </div>
          ) : visible.length === 0 && activeSub ? (
            <div className="py-14 text-center">
              <Meerkat pose="thinking" width={130} decorative className="mx-auto mb-6" />
              <div className="font-display text-[28px] max-sm:text-[23px] text-text">{activeSub.name} пока нет на витрине</div>
              <p className="text-[14px] text-muted mt-3 max-w-[460px] mx-auto">Напишите, что нужно, — в наличии 90% ассортимента сетевых магазинов, привезём.</p>
              <button onClick={() => askToFind(activeSub.name)} className="btn-primary mt-6"><MessageCircle size={16} strokeWidth={2.2} /> Отправить название</button>
            </div>
          ) : visible.length === 0 && debounced ? (
            // Nothing found is the moment «Не нашли?» is for: the request is
            // one tap away, with what was typed already in it
            <div className="py-14 max-sm:py-10 text-center">
              <Meerkat pose="phone" width={130} decorative className="mx-auto mb-6 max-sm:w-[110px]" />
              <div className="font-display text-[28px] max-sm:text-[23px] leading-tight text-text break-words">Ничего не нашлось по «{query.trim()}»</div>
              <p className="text-[14.5px] text-muted mt-3 max-w-[480px] mx-auto leading-relaxed">Отправьте название — найдём и привезём: в наличии 90% ассортимента сетевых магазинов.</p>
              <button onClick={() => askSearched(query.trim())} className="btn-primary mt-6 max-sm:w-full">
                <MessageCircle size={16} strokeWidth={2.2} /> Отправить название
              </button>
              <p className="text-[12.5px] text-light mt-4">или попробуйте другое название или бренд</p>
            </div>
          ) : visible.length === 0 ? (
            <div className="py-16 text-center">
              <Meerkat pose="thinking" width={130} decorative className="mx-auto mb-6" />
              <div className="font-display text-[28px] text-text">Каталог скоро пополнится</div>
              <p className="text-[14px] text-muted mt-3">Загляните чуть позже</p>
            </div>
          ) : (
            <>
              {/* A new category or filter is a new grid: its cards come in once */}
              <div
                key={`grid-${categoryId ?? 'all'}-${subcategory ?? 'all'}`}
                className="grid grid-cols-4 gap-5 max-lg:grid-cols-3 max-md:grid-cols-2 max-sm:gap-3"
              >
                {visible.map((p, i) => (
                  <ProductCard key={p.id} product={p} index={i} onOpen={() => setSelected(p)} onNeedVariant={() => setVariantFor(p)} />
                ))}
              </div>
              {filtered.length > shown && (
                <div className="text-center mt-16">
                  <button onClick={() => setShown((n) => n + PAGE)} className="btn-outline">
                    Показать ещё · {Math.min(PAGE, filtered.length - shown)}
                  </button>
                </div>
              )}
              {/* Found something, but maybe not that: the request right under
                  the results, where the eye is after looking through them */}
              {debounced && (
                <FindPlate
                  text={`Не то, что искали? Отправьте «${query.trim()}» — найдём и привезём.`}
                  onAsk={() => askSearched(query.trim())}
                  pose="phone"
                  className="mt-10 max-sm:mt-8"
                />
              )}
            </>
          )}
        </div>
      </div>

      <ProductModals selected={selected} setSelected={setSelected} variantFor={variantFor} setVariantFor={setVariantFor} />
    </section>
  );
}

/** Product details and the "уточните вариант" prompt; shared with the favourites page. */
export function ProductModals({ selected, setSelected, variantFor, setVariantFor }: {
  selected: Product | null; setSelected: (p: Product | null) => void;
  variantFor: Product | null; setVariantFor: (p: Product | null) => void;
}) {
  return (
    <>
      <AnimatePresence>
        {selected && (
          <ProductModal
            product={selected}
            onClose={() => setSelected(null)}
            onNeedVariant={() => { setVariantFor(selected); setSelected(null); }}
          />
        )}
      </AnimatePresence>
      <AnimatePresence>
        {variantFor && <VariantModal product={variantFor} onClose={() => setVariantFor(null)} />}
      </AnimatePresence>
    </>
  );
}

/** "Не нашли?" — the meerkat, the line and the way to send a name. */
function FindPlate({ text, onAsk, pose = 'thinking', className = '' }: { text: string; onAsk: () => void; pose?: MeerkatPose; className?: string }) {
  return (
    <div className={`flex items-center gap-5 max-md:gap-4 bg-card border-2 border-ink rounded-[22px] max-sm:rounded-[18px] shadow-[0_4px_0_#111] pl-4 pr-5 py-3 max-sm:p-4 max-sm:flex-col max-sm:items-stretch ${className}`}>
      <div className="flex items-center gap-4 min-w-0 flex-1">
        {/* The thinking one is animated (a sheet of frames); the others are still */}
        {pose === 'thinking'
          ? <ThinkingMeerkat className="shrink-0 w-16 max-sm:w-[52px]" />
          : <Meerkat pose={pose} width={64} decorative className="shrink-0 max-sm:w-[52px]" />}
        <p className="text-[16px] max-sm:text-[14.5px] font-bold leading-snug text-ink break-words min-w-0">{text}</p>
      </div>
      <button onClick={onAsk} className="btn-primary shrink-0">
        <MessageCircle size={16} strokeWidth={2.2} /> Отправить название
      </button>
    </div>
  );
}

/** A search's request: titled with what was typed, the message written. */
function askSearched(q: string) {
  askToFind(q, `Ищу: ${q}. Сможете найти и привезти?`);
}

function plural(n: number, one: string, few: string, many: string) {
  const m10 = n % 10, m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return one;
  if (m10 >= 2 && m10 <= 4 && (m100 < 10 || m100 >= 20)) return few;
  return many;
}

function Tab({ active, onClick, children, count, image }: { active: boolean; onClick: () => void; children: React.ReactNode; count?: number; image?: string }) {
  return (
    <button
      onClick={onClick}
      className={`shrink-0 h-9 rounded-ctl-sm border-2 whitespace-nowrap cursor-pointer transition-colors text-[13px] font-bold inline-flex items-center ${image ? 'pl-1 pr-4' : 'px-4'} ${active ? 'bg-ink border-ink text-sun' : 'bg-card border-line text-muted hover:border-ink hover:text-ink'}`}
    >
      {/* A brand's logo sits on its own white chip, so it reads on the dark active tab too */}
      {image && <span className="w-[26px] h-[26px] mr-2 rounded-[8px] bg-white grid place-items-center overflow-hidden shrink-0"><img src={image} alt="" loading="lazy" className="max-w-[22px] max-h-[22px] object-contain" /></span>}
      {children}
      {count != null && <span className="ml-1.5 text-[11px] opacity-60">{count}</span>}
    </button>
  );
}

// ── Prices ──────────────────────────────────────────

/** Base price, or было/стало once a promo code is active. */
export function PriceTag({ info, size = 'md' }: { info: PriceInfo; size?: 'md' | 'lg' }) {
  const { base, now, hasPromo, from } = info;
  const discounted = now < base;
  const pre = from ? 'от ' : '';
  if (size === 'lg') {
    return (
      <div>
        <div className="flex items-baseline gap-4 flex-wrap">
          <span className={`font-display text-[38px] leading-none ${discounted ? 'text-primary' : 'text-ink'}`}>{pre}{formatPrice(now)}</span>
          {discounted && <span className="text-[16px] text-light line-through">{formatPrice(base)}</span>}
          {discounted && <span className="px-3 py-1 rounded-full bg-primary text-white text-[12px] font-bold">−{Math.round((1 - now / base) * 100)}% по промокоду</span>}
        </div>
        {!discounted && hasPromo && (
          <div className="text-[13px] font-semibold text-primary mt-3">С промокодом от лидера мнений эта позиция дешевле</div>
        )}
      </div>
    );
  }
  // The card: the old price or a hint on the left, the price to pay big on
  // the right — the promo price is what the eye should land on. A narrow card
  // (a phone's two columns, a tablet's three) has no room for both on a line:
  // there the hint goes on top and the price under it, both from the left,
  // instead of the price wrapping off to the right on a line of its own.
  return (
    <div className="@container">
      <div className="flex items-end justify-between gap-x-2 gap-y-1 flex-wrap min-h-[30px] @max-[17rem]:flex-col @max-[17rem]:items-start @max-[17rem]:justify-end @max-[17rem]:gap-y-1 @max-[17rem]:min-h-[34px] @max-[13rem]:min-h-[48px]">
        <span className="text-[12px] leading-tight min-w-0 @max-[13rem]:text-[11.5px]">
          {discounted
            ? <span className="text-light line-through tabular-nums text-[13px]">{formatPrice(base)}</span>
            : hasPromo && <span className="font-semibold text-primary-dark">дешевле с промокодом</span>}
        </span>
        <span className={`ml-auto @max-[17rem]:ml-0 text-[22px] max-sm:text-[18px] leading-none font-extrabold tabular-nums whitespace-nowrap ${discounted ? 'text-primary' : 'text-ink'}`}>
          {pre && <span className="text-[13px] max-sm:text-[12px] font-bold">{pre}</span>}{formatPrice(now)}
        </span>
      </div>
    </div>
  );
}

/** "Золотое Яблоко 16 500 ₽ · Рандеву 17 200 ₽" — only the shops that have a price.
 *  A shop the admin linked to the item on its site is a link: the name opens
 *  that page in a new tab, so the buyer can check the price there. */
export function ComparePrices({ info, category, product, size = 'md' }: { info: PriceInfo; category?: Category; product?: Product; size?: 'md' | 'lg' }) {
  const rows = [
    { label: product?.compare_shop_1?.trim() || category?.compare_label_1 || 'Золотое Яблоко', price: info.compare1, url: safeShopUrl(product?.compare_url_1) },
    { label: product?.compare_shop_2?.trim() || category?.compare_label_2 || 'Рандеву', price: info.compare2, url: safeShopUrl(product?.compare_url_2) },
  ].filter((r) => r.price != null && Number(r.price) > 0);
  if (!rows.length) return null;
  const name = (r: (typeof rows)[number], cls: string) => r.url
    ? (
      <a href={r.url} target="_blank" rel="noopener noreferrer nofollow" data-own-nav title={`Открыть товар на сайте «${r.label}»`}
        className={`${cls} inline-flex items-center gap-1 underline decoration-1 underline-offset-2 decoration-ink/30 hover:text-ink hover:decoration-ink`}>
        {r.label}<ExternalLink size={size === 'lg' ? 12 : 10} strokeWidth={2.4} className="shrink-0" />
      </a>
    )
    : <span className={cls}>{r.label}</span>;
  if (size === 'lg') {
    return (
      <div className="mt-5 grid gap-1.5 p-4 rounded-2xl bg-surface">
        <div className="label !text-[10px]">В других магазинах</div>
        {rows.map((r) => (
          <div key={r.label} className="flex justify-between gap-4 text-[14px]">
            <span className="text-muted">{name(r, '')}{info.volume && <span className="text-light">, {info.volume}</span>}</span>
            <span className="text-light line-through tabular-nums">{formatPrice(Number(r.price))}</span>
          </div>
        ))}
      </div>
    );
  }
  return (
    <div className="mt-1.5 grid gap-0.5 text-[11px] leading-snug text-muted">
      {rows.map((r) => (
        <div key={r.label} className="flex justify-between gap-2 min-w-0">
          {name(r, 'truncate min-w-0')}
          <span className="line-through tabular-nums shrink-0">{formatPrice(Number(r.price))}</span>
        </div>
      ))}
    </div>
  );
}

/** Only web pages: a stored link is never a javascript: or data: address. */
function safeShopUrl(url?: string | null): string | null {
  const v = (url || '').trim();
  return /^https?:\/\/[^\s<>"']+$/i.test(v) ? v : null;
}

// ── Cart and favourites ─────────────────────────────

function useAddToCart(product: Product, variant: ProductVariant | null, onNeedVariant: () => void, onNeedChoice?: () => void) {
  const { addItem, items, openSidebar } = useCartStore();
  const hasVariants = (product.variants || []).length > 0;
  const line = items.find((i) => cartKey(i) === cartKey({ id: product.id, variant_id: variant?.id ?? null }));
  const inCart = hasVariants ? !!variant && !!line : items.some((i) => i.id === product.id);
  const add = useCallback(() => {
    if (inCart) { openSidebar(); return; }
    if (hasVariants && !variant) { onNeedChoice?.(); return; }
    if (!hasVariants && (product.requires_variant || product.badge === 'custom')) { onNeedVariant(); return; }
    // No toast: the button itself turns into the stepper, and a toast under
    // the header would cover the product window opened right after.
    addItem(product, undefined, variant);
  }, [inCart, hasVariants, variant, product, addItem, openSidebar, onNeedVariant, onNeedChoice]);
  return { inCart, add, line };
}

/**
 * A line already in the cart, right on the card: minus takes one off (a bin
 * at the last one takes the line out), the middle opens the cart, plus adds.
 */
function CartStepper({ line, size = 'sm', className = '' }: { line: CartItem; size?: 'sm' | 'lg'; className?: string }) {
  const changeQty = useCartStore((s) => s.changeQty);
  const openSidebar = useCartStore((s) => s.openSidebar);
  const show = useNotificationStore((s) => s.show);
  const key = cartKey(line);
  const last = line.qty <= 1;
  const lg = size === 'lg';
  const icon = lg ? 17 : 14;
  const side = `${lg ? 'w-[42px] rounded-[11px]' : 'w-8 rounded-ctl-xs'} h-full shrink-0 flex items-center justify-center text-ink hover:bg-sun transition-colors cursor-pointer disabled:opacity-35 disabled:pointer-events-none`;
  const name = `«${line.name}${line.variant_label ? ` — ${line.variant_label}` : ''}»`;
  return (
    <m.div
      initial={{ opacity: 0, scale: 0.96 }} animate={{ opacity: 1, scale: 1 }} transition={{ duration: 0.25, ease: EASE }}
      className={`${lg ? 'h-[50px] rounded-ctl-md' : 'h-10 rounded-ctl-sm'} border-2 border-ink bg-card flex items-center p-[3px] ${className}`}
    >
      <button
        onClick={() => { changeQty(key, -1); if (last) show(`${name} убран из корзины`); }}
        className={side}
        aria-label={last ? 'Убрать из корзины' : 'На одну меньше'}
        title={last ? 'Убрать из корзины' : 'На одну меньше'}
      >
        {last ? <Trash2 size={icon} strokeWidth={2.2} /> : <Minus size={icon} strokeWidth={2.4} />}
      </button>
      <button
        onClick={openSidebar}
        className={`flex-1 min-w-0 h-full px-1 rounded-ctl-xs font-bold tabular-nums whitespace-nowrap text-ink hover:text-primary transition-colors cursor-pointer ${lg ? 'text-[14px]' : 'text-[12.5px] max-sm:text-[12px]'}`}
        title="Открыть корзину"
      >
        {lg ? `В корзине · ${line.qty}` : <><span className="max-sm:hidden">В корзине · </span>{line.qty}<span className="sm:hidden"> шт</span></>}
      </button>
      <button onClick={() => changeQty(key, 1)} disabled={line.qty >= 99} className={side} aria-label="Ещё одну" title="Ещё одну">
        <Plus size={icon} strokeWidth={2.4} />
      </button>
    </m.div>
  );
}

export function FavoriteButton({ productId, className = '' }: { productId: number; className?: string }) {
  const active = useFavoritesStore((s) => s.ids.includes(productId));
  const toggle = useFavoritesStore((s) => s.toggle);
  const show = useNotificationStore((s) => s.show);
  return (
    <button
      onClick={(e) => { e.stopPropagation(); show(toggle(productId) ? 'Добавлено в избранное' : 'Убрано из избранного'); }}
      className={`cursor-pointer transition-colors ${active ? 'text-primary' : 'text-muted hover:text-text'} ${className}`}
      aria-label={active ? 'Убрать из избранного' : 'В избранное'}
      aria-pressed={active}
      title={active ? 'Убрать из избранного' : 'В избранное'}
    >
      <Heart size={18} strokeWidth={1.5} fill={active ? 'currentColor' : 'none'} />
    </button>
  );
}

function Monogram({ big }: { big?: boolean }) {
  return (
    <div className="absolute inset-0 flex items-center justify-center">
      <span className={`font-display text-ink/[0.06] ${big ? 'text-[140px]' : 'text-[88px]'}`}>R</span>
    </div>
  );
}

export const ProductCard = memo(function ProductCard({ product, index, onOpen, onNeedVariant }: {
  product: Product; index: number; onOpen: () => void; onNeedVariant: () => void;
}) {
  const unavailable = product.is_available === false;
  const prices = usePromoStore((s) => s.prices);
  const categories = useAppStore((s) => s.categories);
  const category = categories.find((c) => c.id === product.category_id);
  // Products with sizes are added from the details window, where the size is picked.
  const { inCart, add, line } = useAddToCart(product, null, onNeedVariant, onOpen);
  const info = priceInfo(product, null, prices);
  const pct = info.now < info.base ? Math.round((1 - info.now / info.base) * 100) : 0;
  const hasVariants = (product.variants || []).length > 0;

  return (
    // Comes in once, when it is created (a category, a filter, "show more"),
    // not when scrolled to: cards off screen are ready by the time they are
    // reached, so a fast scroll never shows them blank and catching up. Only
    // the hover lift is a CSS transition — on everything it would also smooth
    // the entrance frame by frame and drag it out.
    <m.article
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.45, delay: (index % 4) * 0.05, ease: EASE }}
      className="group flex flex-col bg-card rounded-[22px] max-sm:rounded-[18px] border-2 border-ink p-2 hover:-translate-y-1 hover:shadow-[0_6px_0_#111] transition-[translate,box-shadow] duration-300"
    >
      <div className="relative aspect-square overflow-hidden rounded-[12px] max-sm:rounded-[9px] tile-bg">
        <button onClick={onOpen} className="absolute inset-0 cursor-pointer" aria-label={`Подробнее: ${product.name}`}>
          {product.image_url ? (
            <img
              src={product.image_url}
              alt={product.name}
              loading="lazy"
              className={`absolute inset-0 w-full h-full object-contain p-[11%] transition-transform duration-[1200ms] ease-[cubic-bezier(0.22,1,0.36,1)] group-hover:scale-[1.045] ${unavailable ? 'opacity-40 grayscale' : ''}`}
            />
          ) : <Monogram />}
        </button>
        <div className="absolute top-2.5 left-2.5 right-2.5 flex justify-between items-start gap-2 pointer-events-none">
          <div className="flex flex-wrap gap-1">
            {(unavailable || badgeLabel(product.badge)) && (
              <span className="px-2.5 py-1 rounded-full bg-card border-2 border-ink text-[10px] font-bold uppercase tracking-[0.06em]">
                {unavailable ? 'Нет в наличии' : badgeLabel(product.badge)}
              </span>
            )}
            {pct > 0 && !unavailable && <span className="px-2.5 py-1 rounded-full bg-primary text-white text-[11px] font-extrabold">−{pct}%</span>}
          </div>
          <span className="pointer-events-auto w-9 h-9 rounded-full bg-card/90 flex items-center justify-center"><FavoriteButton productId={product.id} /></span>
        </div>
      </div>

      <div className="px-2 pt-3 pb-1 flex flex-col flex-1">
        <button onClick={onOpen} className="block text-left text-[14px] max-sm:text-[13px] font-semibold leading-snug text-ink line-clamp-2 min-h-[2.75em] cursor-pointer hover:text-primary">
          {product.name}
        </button>
        {!!product.rating_count && (
          <button onClick={onOpen} className="mt-1 self-start inline-flex items-center gap-1 text-[12.5px] font-bold text-ink cursor-pointer" aria-label={`Рейтинг ${product.rating_avg}, ${product.rating_count} ${reviewsWord(product.rating_count)}`}>
            <span className="text-[#F5A300] text-[14px] leading-none">★</span>{product.rating_avg?.toFixed(1)}
            <span className="font-semibold text-muted">· {product.rating_count} {reviewsWord(product.rating_count)}</span>
          </button>
        )}
        <div className="mt-2">
          <PriceTag info={info} />
        </div>
        <ComparePrices info={info} category={category} product={product} />
        <div className="mt-auto pt-3 flex gap-1.5">
          {!unavailable && !hasVariants && line ? (
            <CartStepper line={line} className="flex-1 min-w-0" />
          ) : !unavailable && (
            <button
              onClick={add}
              className={`flex-1 h-10 rounded-ctl-sm border-2 border-ink flex items-center justify-center gap-1 text-[12.5px] max-sm:text-[12px] font-bold whitespace-nowrap cursor-pointer transition-colors ${inCart ? 'bg-card text-ink' : 'bg-sun text-ink hover:bg-ink hover:text-sun'}`}
            >
              {hasVariants ? <><span className="max-sm:hidden">Выбрать объём</span><span className="sm:hidden">Объёмы</span></> : inCart ? <><Check size={14} strokeWidth={2.4} /> В корзине</> : <><Plus size={14} strokeWidth={2.4} /> В корзину</>}
            </button>
          )}
          <button
            onClick={() => askSeller(product.id)}
            className={`${unavailable ? 'flex-1' : 'w-10 max-sm:hidden'} h-10 rounded-ctl-sm flex items-center justify-center gap-1.5 border-2 border-ink bg-card text-ink hover:bg-sun-soft cursor-pointer`}
            aria-label="Спросить о товаре"
          >
            <MessageCircle size={14} strokeWidth={1.4} />{unavailable && <span className="text-[10.5px] uppercase tracking-[0.12em]">Спросить</span>}
          </button>
        </div>
      </div>
    </m.article>
  );
});

function Overlay({ onClose, children }: { onClose: () => void; children: React.ReactNode }) {
  useScrollLock(true);
  return (
    <m.div
      initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.35 }}
      className="fixed inset-0 z-[3000] bg-ink/45 flex items-end sm:items-center justify-center sm:p-6"
      onClick={onClose}
    >
      {children}
    </m.div>
  );
}

function ProductModal({ product, onClose, onNeedVariant }: { product: Product; onClose: () => void; onNeedVariant: () => void }) {
  const prices = usePromoStore((s) => s.prices);
  const category = useAppStore((s) => s.categories.find((c) => c.id === product.category_id));
  const show = useNotificationStore((s) => s.show);
  const variants = product.variants || [];
  // Preselect the cheapest variant in stock, so the price shown is one you can buy.
  const [variantId, setVariantId] = useState<number | null>(() => {
    if (!variants.length) return null;
    const pick = availableVariants(product).reduce((a, b) =>
      priceFor(promoKey(product.id, b.id), b.price, prices) < priceFor(promoKey(product.id, a.id), a.price, prices) ? b : a);
    return pick.id;
  });
  const variant = variants.find((v) => v.id === variantId) || null;
  const variantOut = variant?.is_available === false;
  const unavailable = product.is_available === false || variantOut;
  const { inCart, add, line } = useAddToCart(product, variant, onNeedVariant, () => show('Выберите объём или упаковку', 'error'));
  const info = priceInfo(product, variant, prices);
  const images = useMemo(() => {
    const list = [...(product.images || [])].sort((a, b) => Number(!!b.is_main) - Number(!!a.is_main)).map((i) => i.url).filter(Boolean);
    if (!list.length && product.image_url) list.push(product.image_url);
    return list;
  }, [product]);
  const [idx, setIdx] = useState(0);
  const [zoom, setZoom] = useState(false);

  const discounted = info.now < info.base;

  return (
    <Overlay onClose={onClose}>
      <m.div
        initial={{ opacity: 0, y: 24 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 24 }}
        transition={{ duration: 0.5, ease: EASE }}
        onClick={(e) => e.stopPropagation()}
        // Fixed height: the close button, price and buttons never leave the
        // screen. Wide screens: the photo is the left half, the details scroll
        // on the right above the price. Phones: photo and details scroll as one
        // above the price bar, so a swipe works wherever it starts.
        className="relative w-full max-w-[1040px] h-[min(92dvh,720px)] max-md:h-[92dvh] bg-bg border-2 border-ink rounded-t-[28px] sm:rounded-[28px] shadow-[0_8px_0_#111] flex flex-col md:grid md:grid-cols-2 md:grid-rows-[minmax(0,1fr)_auto]"
      >
        <button onClick={onClose} className="absolute top-4 right-4 z-10 w-10 h-10 rounded-ctl-sm bg-card border-2 border-ink text-ink flex items-center justify-center cursor-pointer hover:bg-sun" aria-label="Закрыть">
          <X size={18} strokeWidth={2.2} />
        </button>

        {/* Phones: one scrolling column. Wider, md:contents hands its two
            children back to the sheet's grid. */}
        <div className="flex-1 min-h-0 overflow-y-auto overscroll-contain modal-scroll rounded-t-[26px] md:contents">
          <div className="relative shrink-0 h-[34dvh] md:h-auto md:row-span-2 tile-bg overflow-hidden rounded-t-[26px] md:rounded-tr-none md:rounded-l-[26px]">
            {images.length ? (
              <img src={images[idx]} alt={product.name} onClick={() => setZoom(true)} className="absolute inset-0 w-full h-full object-contain p-[8%] cursor-zoom-in" />
            ) : <Monogram big />}
            {/* The meerkat peeking up from behind the photo's bottom edge — the
                corner products never reach, so it covers nothing. */}
            <Meerkat pose="peek" width={132} decorative className="absolute -bottom-[6px] left-6 max-md:-bottom-[4px] max-md:left-4 max-md:w-[96px] pointer-events-none" />
            {images.length > 0 && (
              <button onClick={() => setZoom(true)} className="absolute top-4 left-4 w-9 h-9 rounded-ctl-sm bg-card/90 border-2 border-ink text-ink flex items-center justify-center cursor-pointer hover:bg-sun" aria-label="Открыть фото">
                <Maximize2 size={15} strokeWidth={2} />
              </button>
            )}
            {images.length > 1 && (
              <div className="absolute bottom-4 right-4 flex items-center gap-2 px-1 py-1 rounded-ctl-sm bg-card/90 border-2 border-ink text-ink">
                <button onClick={() => setIdx((i) => (i - 1 + images.length) % images.length)} className="w-7 h-7 rounded-[6px] flex items-center justify-center hover:bg-sun cursor-pointer" aria-label="Предыдущее фото"><ChevronLeft size={16} strokeWidth={2.2} /></button>
                <span className="text-[12px] font-bold tabular-nums">{idx + 1} / {images.length}</span>
                <button onClick={() => setIdx((i) => (i + 1) % images.length)} className="w-7 h-7 rounded-[6px] flex items-center justify-center hover:bg-sun cursor-pointer" aria-label="Следующее фото"><ChevronRight size={16} strokeWidth={2.2} /></button>
              </div>
            )}
            {zoom && <Lightbox images={images} startIndex={idx} alt={product.name} onClose={() => setZoom(false)} />}
          </div>

          <div className="relative md:min-h-0 md:col-start-2 md:row-start-1">
            <div className="md:absolute md:inset-0 md:overflow-y-auto modal-scroll px-10 max-lg:px-8 max-sm:px-5 pt-9 max-sm:pt-5 pb-8">
              <div className="flex items-center gap-3 pr-12">
                <span className="px-3 py-1 rounded-full bg-card border-2 border-ink text-[10px] font-bold uppercase tracking-[0.08em]">
                  {badgeLabel(product.badge) || 'Оригинал'}
                </span>
                <FavoriteButton productId={product.id} />
              </div>
              <h3 className="font-display text-[28px] max-lg:text-[24px] max-sm:text-[21px] leading-[1.12] text-ink mt-4 pr-6">{product.name}</h3>
              {product.description && (
                <p className="mt-4 text-[14px] text-muted leading-[1.65] whitespace-pre-line">{product.description}</p>
              )}
              {variants.length > 0 && (
                <div className="mt-6">
                  <div className="label !text-[10px] mb-2.5">Объём и упаковка</div>
                  <div className="grid grid-cols-2 gap-2" role="radiogroup" aria-label="Объём и упаковка">
                    {variants.map((v) => {
                      const vi = priceInfo(product, v, prices);
                      const active = v.id === variantId;
                      const out = v.is_available === false;
                      return (
                        <button
                          key={v.id}
                          role="radio"
                          aria-checked={active}
                          onClick={() => setVariantId(v.id)}
                          className={`flex flex-col items-start gap-1 px-3.5 py-2.5 rounded-2xl border-2 text-left cursor-pointer transition-colors ${active ? 'border-ink bg-accent-strong text-ink' : 'border-line bg-card text-muted hover:border-ink hover:text-ink'} ${out ? 'opacity-50' : ''}`}
                        >
                          <span className="text-[12.5px] font-semibold leading-snug">{v.label}{out && ' · нет'}</span>
                          <span className="flex items-baseline gap-1.5 tabular-nums">
                            <span className={`text-[15px] font-extrabold ${vi.now < vi.base ? 'text-primary' : 'text-ink'}`}>{formatPrice(vi.now)}</span>
                            {vi.now < vi.base && <span className="text-[11px] text-light line-through">{formatPrice(vi.base)}</span>}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}
              <ComparePrices info={info} category={category} product={product} size="lg" />
              <p className="mt-6 text-[12px] text-light leading-relaxed">
                Оплачивать сразу не нужно: после оформления менеджер подтвердит наличие в чате заказа и пришлёт реквизиты для предоплаты.
              </p>
              <ProductReviews product={product} />
            </div>
            {/* A soft fade says there is more below without drawing a scrollbar */}
            <div aria-hidden="true" className="hidden md:block pointer-events-none absolute inset-x-0 bottom-0 h-8 bg-gradient-to-t from-bg to-transparent" />
          </div>
        </div>

        <div className="shrink-0 md:col-start-2 md:row-start-2 border-t-2 border-ink/10 px-8 max-lg:px-6 max-sm:px-5 py-5 max-sm:py-4 flex items-center gap-3 flex-wrap lg:flex-nowrap">
          <div className="mr-auto min-w-0">
            <div className="flex items-baseline gap-2.5 flex-wrap">
              <span className={`font-display text-[28px] max-sm:text-[26px] leading-none whitespace-nowrap ${discounted ? 'text-primary' : 'text-ink'}`}>{info.from ? 'от ' : ''}{formatPrice(info.now)}</span>
              {discounted && <span className="text-[14px] text-light line-through tabular-nums">{formatPrice(info.base)}</span>}
              {discounted && <span className="px-2.5 py-0.5 rounded-full bg-primary text-white text-[11px] font-bold">−{Math.round((1 - info.now / info.base) * 100)}%</span>}
            </div>
            {!discounted && info.hasPromo && (
              <div className="mt-1.5 text-[12px] font-semibold text-primary-dark">С промокодом лидера мнений дешевле</div>
            )}
          </div>
          <div className="flex gap-2 shrink-0 max-sm:w-full">
            {line && !unavailable ? (
              <CartStepper line={line} size="lg" className="w-[220px] max-sm:w-auto max-sm:flex-1" />
            ) : (
              <button onClick={add} disabled={unavailable} className="btn-primary max-sm:flex-1 !px-6">
                {unavailable ? 'Нет в наличии' : inCart ? 'В корзине' : 'В корзину'}
              </button>
            )}
            <button
              onClick={() => { onClose(); askSeller(product.id); }}
              className="w-[50px] h-[50px] shrink-0 rounded-ctl-md bg-card border-2 border-ink text-ink flex items-center justify-center hover:bg-sun-soft cursor-pointer"
              aria-label="Спросить о товаре"
              title="Спросить о товаре"
            >
              <MessageCircle size={19} strokeWidth={2} />
            </button>
          </div>
        </div>
      </m.div>
    </Overlay>
  );
}

function VariantModal({ product, onClose }: { product: Product; onClose: () => void }) {
  const { addItem } = useCartStore();
  const show = useNotificationStore((s) => s.show);
  const [text, setText] = useState('');
  const submit = () => {
    if (!text.trim()) { show('Укажите вариант — объём, оттенок или аромат', 'error'); return; }
    addItem(product, text.trim());
    show(`«${product.name}» в корзине`);
    onClose();
  };
  return (
    <Overlay onClose={onClose}>
      <m.div
        initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 16 }} transition={{ duration: 0.4, ease: EASE }}
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-md bg-bg border-2 border-ink rounded-t-[28px] sm:rounded-[28px] p-10 max-sm:p-6"
      >
        <div className="label">Уточните вариант</div>
        <h3 className="font-display text-[24px] leading-tight text-ink mt-3">{product.name}</h3>
        <p className="text-[14px] text-muted mt-3 mb-6">Напишите, какой вариант нужен: объём, оттенок, концентрация.</p>
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} placeholder="Например: 100 мл, EDP" className="field resize-none" autoFocus />
        <div className="flex gap-3 mt-6">
          <button onClick={onClose} className="btn-outline flex-1">Отмена</button>
          <button onClick={submit} className="btn-primary flex-1">В корзину</button>
        </div>
      </m.div>
    </Overlay>
  );
}
