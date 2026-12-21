import { useState, useEffect, useCallback, useRef, createContext, useContext } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { AnimatePresence, m } from 'framer-motion';
import { X, ShoppingBag, User, Package, Heart, Newspaper, Vote, Users, Dices } from 'lucide-react';
import { useAppStore, useAuthStore, useCartStore, useFavoritesStore, useNotificationStore, usePromoStore } from '../../store';
import { useNewsStore } from '../../store/news';
import { useSupportStore } from '../../store/support';
import { fetchOrderChatsUnread, fetchSupportUnreadCount } from '../../api/client';
import { useContacts, ContactBlock, ContactLinks, telHref } from '../ui/Contacts';
import useScrollLock, { glidePageToTop, glideToElement } from '../../hooks/useScrollLock';
import Meerkat from '../mascot/Meerkat';
import RadioCard, { RadioBars } from './Radio';
import { useRadioStore } from '../../store/radio';


/** The cart's count; it pops when something goes in, so an add is seen even
 *  without a toast. */
function CartCount({ count }: { count: number }) {
  // A new number mounts and pops in; the first one (page load) does not
  return (
    <span className="inline-block text-[14px] max-sm:text-[13px] font-extrabold tabular-nums min-w-[1ch]">
      <AnimatePresence initial={false}>
        {count > 0 && (
          <m.span
            key={count}
            initial={{ scale: 1.9, color: '#E8186D' }}
            animate={{ scale: 1, color: '#111111' }}
            transition={{ scale: { type: 'spring', stiffness: 420, damping: 14 }, color: { duration: 0.7 } }}
            className="inline-block origin-left"
          >
            {count}
          </m.span>
        )}
      </AnimatePresence>
    </span>
  );
}

export default function Header() {
  const { user, openAuth, openProfile, logout } = useAuthStore();
  const { openSidebar, totalItems } = useCartStore();
  const radioOn = useRadioStore((s) => s.playing);
  const cartCount = totalItems();
  const promoCode = usePromoStore((s) => s.code);
  const promoMore = usePromoStore((s) => s.codes.length - 1);
  const openSupport = useSupportStore((s) => s.open);
  const show = useNotificationStore((s) => s.show);
  const contacts = useContacts();
  const favCount = useFavoritesStore((s) => s.ids.length);
  const { categories, activeCategoryId, loading: catalogLoading, settings } = useAppStore();
  const coopOpen = settings.kokonkoop_enabled === 'true';
  const gameOpen = settings.poker_enabled === 'true';
  const voteOpen = settings.vote_enabled !== 'false';
  const [menuOpen, setMenuOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const [orderUnread, setOrderUnread] = useState(0);
  const [supportUnread, setSupportUnread] = useState(0);
  const location = useLocation();
  const navigate = useNavigate();
  // The shop lives at /catalog with its category tabs; on the main page (/,
  // /home) the bar sits transparent too, without the tabs.
  // News and the product vote sit in the catalog's row of tabs too
  const isCatalog = location.pathname === '/catalog' || location.pathname === '/news' || location.pathname === '/vote';
  const onMain = location.pathname === '/' || location.pathname === '/home';
  const isHome = isCatalog || onMain;
  useScrollLock(menuOpen);

  // Its height changes with the category tabs and the contact bar, so the
  // page reads it from --header-h instead of guessing.
  const headerRef = useRef<HTMLElement>(null);
  useEffect(() => {
    const el = headerRef.current;
    if (!el) return;
    const set = () => document.documentElement.style.setProperty('--header-h', `${el.offsetHeight}px`);
    set();
    const ro = new ResizeObserver(set);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 24);
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  useEffect(() => {
    if (!user?.id) { setOrderUnread(0); return; }
    const check = () => { fetchOrderChatsUnread(user.id).then(setOrderUnread).catch(() => {}); };
    check();
    const t = setInterval(check, 20000);
    window.addEventListener('refsale:order-chat-read', check);
    return () => {
      clearInterval(t);
      window.removeEventListener('refsale:order-chat-read', check);
    };
  }, [user]);

  // The platform's replies: there is no floating chat button any more (as on
  // marketplaces, the chat lives in the menu), so the menu carries the count
  useEffect(() => {
    if (!user?.id) { setSupportUnread(0); return; }
    const check = () => { fetchSupportUnreadCount(user.id).then(setSupportUnread).catch(() => {}); };
    check();
    const t = setInterval(check, 15000);
    window.addEventListener('refsale:support-read', check);
    return () => { clearInterval(t); window.removeEventListener('refsale:support-read', check); };
  }, [user]);

  useEffect(() => { setMenuOpen(false); }, [location.pathname]);

  // What is new on the forum, in reviews and in the catalog: counters in the menu
  const { forumNew, reviewsNew, catalogNew, newsNew, refresh: refreshNews } = useNewsStore();
  useEffect(() => {
    void refreshNews();
    const t = setInterval(refreshNews, 60000);
    return () => clearInterval(t);
  }, [refreshNews]);
  const anyNews = orderUnread > 0 || supportUnread > 0 || forumNew > 0 || reviewsNew > 0 || catalogNew || newsNew;

  const goToSection = useCallback((hash: string) => {
    setMenuOpen(false);
    const scroll = () => glideToElement(hash);
    // Wait for the menu to let go of the page: while it is open the body is
    // pinned, and closing it restores the old offset over our scroll.
    if (location.pathname === '/catalog') setTimeout(scroll, 80);
    else { navigate('/catalog'); setTimeout(scroll, 250); }
  }, [location.pathname, navigate]);

  // The catalog from the menu starts with the choice of a category
  const openCatalog = () => {
    setMenuOpen(false);
    navigate('/catalog');
    setTimeout(() => window.scrollTo({ top: 0 }), 60);
  };

  // "О нас" is on the main page, right under its first screen
  const goToAbout = () => {
    setMenuOpen(false);
    const scroll = () => glideToElement('#about');
    if (onMain) setTimeout(scroll, 80);
    else { navigate('/home'); setTimeout(scroll, 250); }
  };

  const openChats = () => {
    setMenuOpen(false);
    if (!user) { openAuth('register', 'Создайте аккаунт за полминуты — и задайте вопрос площадке. Ответит администратор, сюда же, в чат.'); return; }
    openSupport();
  };

  // The tab lights up at once; the page glides up with the old content (a
  // shorter catalog would otherwise make it jump), and the new category —
  // colours, picture, products — fades in once it is at the top.
  const [pendingCategory, setPendingCategory] = useState<number | null>(null);
  const pickCategory = (id: number) => {
    if (location.pathname !== '/catalog' || activeCategoryId === null) { navigate(`/catalog?c=${id}`); window.scrollTo(0, 0); return; }
    setPendingCategory(id);
    glidePageToTop(() => { navigate(`/catalog?c=${id}`); setPendingCategory(null); });
  };

  const solid = scrolled || !isHome;

  return (
    <>
      <header ref={headerRef} className="site-header fixed top-0 inset-x-0 z-[1000]">
        {/* Utility bar: both contact pairs, as the brief asks */}
        <div className="hidden lg:block bg-accent-strong border-b-2 border-ink">
          <div className="max-w-[1440px] mx-auto px-8 h-9 flex items-center justify-between max-xl:justify-center gap-8 text-[12px] text-ink/80 whitespace-nowrap">
            <span className="tracking-[0.04em] font-semibold text-ink max-xl:hidden">Только оригинальная продукция · Доставка по России</span>
            <div className="flex items-center gap-8">
              {contacts.map((c) => (
                <div key={c.label} className="flex items-center gap-3">
                  <span className="label !text-[10px] !text-ink/70">{c.label}</span>
                  {c.phone && <a href={telHref(c.phone)} className="text-text hover:text-primary transition-colors">{c.phone}</a>}
                  {c.email && <a href={`mailto:${c.email}`} className="hover:text-text transition-colors">{c.email}</a>}
                  <ContactLinks pair={c} size={13} />
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* Main bar */}
        <div className={`relative transition-[border-color] duration-500 ${solid ? 'bar-blur border-b-2 border-ink' : 'bar-blur border-b-2 border-transparent'}`}>
          <div className="max-w-[1440px] mx-auto px-8 max-sm:px-4 h-[68px] max-lg:h-16 grid grid-cols-[1fr_auto_1fr] items-center">
            <div className="flex items-center gap-8">
              <button onClick={() => setMenuOpen(true)} className="group flex items-center gap-3 cursor-pointer" aria-label="Открыть меню">
                <span className="flex flex-col gap-[5px] w-6">
                  <span className="h-[2.5px] rounded-full w-6 bg-ink" />
                  <span className="h-[2.5px] rounded-full w-4 bg-ink transition-all duration-300 group-hover:w-6" />
                </span>
                <span className="label !text-text max-md:hidden">Меню</span>
                {anyNews && <span className="w-2 h-2 -ml-1.5 rounded-full bg-primary" aria-label="Есть новое" />}
                {radioOn && <RadioBars className="text-primary" />}
              </button>
              <nav className="hidden xl:flex items-center gap-7">
                <NavItem onClick={openCatalog} badge={catalogNew}>Каталог</NavItem>
                <NavItem to="/forums" badge={forumNew}>Форум</NavItem>
                <NavItem onClick={() => goToSection('#reviews')} badge={reviewsNew}>Отзывы</NavItem>
                {gameOpen && <NavItem onClick={() => window.location.assign('/poker/')}>Покер</NavItem>}
                <NavItem onClick={goToAbout}>О нас</NavItem>
              </nav>
            </div>

            <Link to="/" className="flex items-center gap-1.5 max-sm:gap-1 font-display font-extrabold text-[24px] max-sm:text-[19px] tracking-[0.06em] uppercase text-ink leading-none" aria-label="RefSale — на главную">
              {/* The meerkat peeks out from behind the name */}
              <img src="/img/logo-meerkat.webp" alt="" width={90} height={132} className="h-9 max-lg:h-8 max-sm:h-[30px] w-auto shrink-0" />
              RefSale
            </Link>

            <div className="flex items-center justify-end gap-6 max-sm:gap-4">
              {promoCode && (
                <span className="hidden md:inline px-3 py-1 rounded-full bg-primary text-white text-[11px] font-bold tracking-[0.08em]" title="Промокод активен — цены со скидкой">
                  Промокод · {promoCode}{promoMore > 0 ? ` +${promoMore}` : ''}
                </span>
              )}
              <Link to="/favorites" className="relative text-text hover:text-primary transition-colors max-sm:hidden" aria-label="Избранное" title="Избранное">
                <Heart size={21} strokeWidth={2} />
                {favCount > 0 && <span className="absolute -top-1.5 -right-2 text-[10px] tabular-nums text-primary">{favCount}</span>}
              </Link>
              <Link to="/orders" className="relative text-text hover:text-primary transition-colors max-sm:hidden" aria-label="Сообщения и заказы" title="Сообщения и заказы">
                <Package size={21} strokeWidth={2} />
                {orderUnread > 0 && <Count n={orderUnread} className="absolute -top-2 -right-2.5" />}
              </Link>
              <button
                onClick={() => (user ? openProfile() : openAuth('login'))}
                className="text-text hover:text-primary transition-colors cursor-pointer"
                aria-label={user ? 'Профиль' : 'Войти'}
                title={user ? user.full_name : 'Войти'}
              >
                {user?.avatar_url
                  ? <img src={user.avatar_url} alt="" className="w-[26px] h-[26px] rounded-full object-cover border-2 border-ink" />
                  : <User size={21} strokeWidth={2} />}
              </button>
              <button
                onClick={openSidebar}
                className={`relative flex items-center cursor-pointer transition-colors ${cartCount > 0
                  ? 'cart-full h-10 max-sm:h-9 pl-2.5 pr-3 max-sm:pl-2 max-sm:pr-2.5 gap-1.5 max-sm:gap-1 rounded-full bg-sun border-2 border-ink text-ink shadow-[0_2px_0_#111] hover:bg-accent-strong'
                  : 'gap-2 text-text hover:text-primary'}`}
                aria-label={cartCount > 0 ? `Корзина: ${cartCount}` : 'Корзина'}
              >
                <ShoppingBag size={cartCount > 0 ? 22 : 21} strokeWidth={cartCount > 0 ? 2.3 : 2} className="max-sm:w-5 max-sm:h-5" />
                <CartCount count={cartCount} />
              </button>
            </div>
          </div>

          {/* Category pages: each switches the hero, products and reviews */}
          {/* While the catalog loads, the row is held open with placeholders so
              the page below does not jump when the tabs arrive. */}
          {isCatalog && catalogLoading && categories.length === 0 && (
            <div aria-hidden="true" className="max-w-[1440px] mx-auto px-8 max-sm:px-4 pb-3 flex overflow-hidden">
              <div className="sm:mx-auto shrink-0 flex gap-2">
                {[112, 176, 64, 160].map((w) => <span key={w} className="shrink-0 h-9 rounded-ctl-sm bg-ink/[0.06]" style={{ width: w }} />)}
              </div>
            </div>
          )}
          {isCatalog && (categories.length > 0 || !catalogLoading) && (
            <div className="max-w-[1440px] mx-auto px-8 max-sm:px-4 pb-3 flex overflow-x-auto scrollbar-hide">
              <div className="sm:mx-auto shrink-0 flex gap-2">
              {/* News first, as a section of the catalog of its own */}
              <Link
                to="/news"
                aria-current={location.pathname === '/news' ? 'page' : undefined}
                className={`relative shrink-0 h-9 pl-3 pr-4 inline-flex items-center gap-1.5 rounded-ctl-sm border-2 text-[12.5px] font-bold whitespace-nowrap cursor-pointer transition-[color,border-color] ${location.pathname === '/news' ? 'bg-ink border-ink text-sun' : 'bg-sun/60 border-ink text-ink hover:bg-sun'}`}
              >
                <Newspaper size={14} strokeWidth={2.4} />Новости
                {newsNew && location.pathname !== '/news' && <span className="absolute -top-1 -right-1 w-2.5 h-2.5 rounded-full bg-primary border-2 border-bg" aria-label="есть новое" />}
              </Link>
              <span aria-hidden="true" className="shrink-0 w-px my-1.5 bg-ink/15" />
              {categories.map((c) => {
                const active = location.pathname === '/catalog' && (c.id === (pendingCategory ?? activeCategoryId));
                return (
                  <a
                    key={c.id}
                    href={`/catalog?c=${c.id}`}
                    data-own-nav
                    onClick={(e) => { e.preventDefault(); pickCategory(c.id); }}
                    aria-current={active ? 'page' : undefined}
                    className={`shrink-0 h-9 px-4 inline-flex items-center rounded-ctl-sm border-2 text-[12.5px] font-bold whitespace-nowrap cursor-pointer transition-[color,border-color] ${active ? 'bg-accent-strong border-ink text-ink' : 'bg-card border-line text-muted hover:border-ink hover:text-ink'}`}
                  >
                    {c.name}
                  </a>
                );
              })}
              {(voteOpen || gameOpen || coopOpen) && <span aria-hidden="true" className="shrink-0 w-px my-1.5 bg-ink/15" />}
              {voteOpen && (
                <Link
                  to="/vote"
                  aria-current={location.pathname === '/vote' ? 'page' : undefined}
                  className={`shrink-0 h-9 pl-3 pr-4 inline-flex items-center gap-1.5 rounded-ctl-sm border-2 text-[12.5px] font-bold whitespace-nowrap transition-[color,border-color] ${location.pathname === '/vote' ? 'bg-accent-strong border-ink text-ink' : 'bg-card border-line text-muted hover:border-ink hover:text-ink'}`}
                >
                  <Vote size={14} strokeWidth={2.4} />Голосование
                </Link>
              )}
              {gameOpen && (
                // The game is an app of its own: a full page load
                <a href="/poker/" data-own-nav className="shrink-0 h-9 pl-3 pr-4 inline-flex items-center gap-1.5 rounded-ctl-sm border-2 border-[#9ED6B0] bg-[#E9F8EE] text-[12.5px] font-bold text-[#13723A] whitespace-nowrap hover:border-[#13723A]">
                  <Dices size={14} strokeWidth={2.4} />Покер
                </a>
              )}
              {coopOpen && (
                // The cooperative is a site of its own: a full page load
                <a href="/kokonkoop" data-own-nav className="shrink-0 h-9 pl-3 pr-4 inline-flex items-center gap-1.5 rounded-ctl-sm border-2 border-[#9DC3F0] bg-[#EAF3FF] text-[12.5px] font-bold text-[#1B5BB0] whitespace-nowrap hover:border-[#1B5BB0]">
                  <Users size={14} strokeWidth={2.4} />Кооператив
                </a>
              )}
              </div>
            </div>
          )}
        </div>
      </header>

      {/* Side menu */}
      <AnimatePresence>
        {menuOpen && (
          <>
            <m.div
              initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.4 }}
              className="fixed inset-0 z-[2400] bg-ink/45"
              onClick={() => setMenuOpen(false)}
            />
            <m.aside
              initial={{ x: '-100%' }} animate={{ x: 0 }} exit={{ x: '-100%' }}
              transition={{ duration: 0.55, ease: [0.22, 1, 0.36, 1] }}
              className="fixed top-0 left-0 bottom-0 z-[2500] w-[440px] max-w-[92vw] bg-bg border-r-2 border-ink rounded-r-[28px] overflow-hidden flex flex-col"
            >
              <div className="flex items-center justify-between px-8 max-sm:px-6 h-[68px] border-b border-line shrink-0">
                <span className="label">Меню</span>
                <button onClick={() => setMenuOpen(false)} className="w-10 h-10 rounded-ctl-sm bg-card border-2 border-ink text-ink flex items-center justify-center hover:bg-sun transition-colors cursor-pointer" aria-label="Закрыть меню">
                  <X size={18} strokeWidth={2.2} />
                </button>
              </div>

              <div className="flex-1 overflow-y-auto modal-scroll px-8 max-sm:px-6 py-8">
                <nav className="flex flex-col">
                  {[
                    <MenuItem key="home" to="/home">Главная</MenuItem>,
                    <MenuItem key="news" to="/news" badge={newsNew}>Новости</MenuItem>,
                    <MenuItem key="catalog" onClick={openCatalog} badge={catalogNew}>Каталог</MenuItem>,
                    <MenuItem key="orders" to="/orders" badge={orderUnread}>Сообщения и заказы</MenuItem>,
                    <MenuItem key="fav" to="/favorites">Избранное{favCount > 0 && <sup className="ml-1.5 text-[13px] text-primary">{favCount}</sup>}</MenuItem>,
                    gameOpen && <MenuItem key="poker" href="/poker/">Покер на костях</MenuItem>,
                    user && gameOpen && <MenuItem key="bonuses" to="/bonuses">Бонусы</MenuItem>,
                    voteOpen && <MenuItem key="vote" to="/vote">Голосование за товары</MenuItem>,
                    <MenuItem key="forum" to="/forums" badge={forumNew}>Форум</MenuItem>,
                    <MenuItem key="reviews" onClick={() => goToSection('#reviews')} badge={reviewsNew}>Отзывы</MenuItem>,
                    <MenuItem key="about" onClick={goToAbout}>О нас</MenuItem>,
                    <MenuItem key="ask" onClick={openChats} badge={supportUnread || undefined}>Вопрос площадке</MenuItem>,
                    coopOpen && <MenuItem key="coop" href="/kokonkoop">Кооператив «Кокон»</MenuItem>,
                    user?.is_leader && <MenuItem key="leader" to="/cabinet">Кабинет лидера мнений</MenuItem>,
                    user?.is_supplier && <MenuItem key="supplier" to="/supplier">Кабинет поставщика</MenuItem>,
                  ].filter(Boolean).map((item, i) => (
                    // Numbered in order, whatever is shown
                    <MenuNumber key={(item as React.ReactElement).key} n={String(i + 1).padStart(2, '0')}>{item as React.ReactElement}</MenuNumber>
                  ))}
                </nav>

                <div className="mt-10 flex flex-col gap-3">
                  {user ? (
                    <>
                      <div className="text-[13px] text-muted">Вы вошли как <span className="text-text">{user.full_name}</span></div>
                      <div className="flex gap-3">
                        <button onClick={() => { setMenuOpen(false); openProfile(); }} className="btn-outline btn-sm flex-1">Профиль</button>
                        <button onClick={() => { setMenuOpen(false); logout(); show('Вы вышли из аккаунта'); }} className="btn-outline btn-sm flex-1">Выйти</button>
                      </div>
                    </>
                  ) : (
                    <div className="flex gap-3">
                      <button onClick={() => { setMenuOpen(false); openAuth('login'); }} className="btn-outline btn-sm flex-1">Войти</button>
                      <button onClick={() => { setMenuOpen(false); openAuth('register'); }} className="btn-primary btn-sm flex-1">Регистрация</button>
                    </div>
                  )}
                </div>

                {/* The otter lives in the menu too, as the brief places it */}
                <div className="mt-10 flex items-end gap-3">
                  <Meerkat pose="thumbs-up" width={92} className="shrink-0" decorative />
                  <div className="relative mb-8 px-4 py-3 rounded-2xl rounded-bl-sm bg-sun border-2 border-ink text-[13px] font-semibold leading-snug">
                    Привет! Введите промокод лидера мнений — и все цены станут ниже.
                  </div>
                </div>
                {/* Music while shopping, only when asked for */}
                <div className="mt-4"><RadioCard /></div>

                {contacts.length > 0 && (
                  <div className="mt-10 pt-8 border-t border-line grid gap-8">
                    {contacts.map((c) => <ContactBlock key={c.label} pair={c} />)}
                  </div>
                )}
              </div>
            </m.aside>
          </>
        )}
      </AnimatePresence>
    </>
  );
}

/** How many new things: a number in a pink pill, 99+ at most. */
function Count({ n, className = '' }: { n: number; className?: string }) {
  return (
    <span className={`min-w-[18px] h-[18px] px-1 rounded-full bg-primary text-white text-[10.5px] font-bold leading-[18px] text-center tabular-nums ${className}`}>
      {n > 99 ? '99+' : n}
    </span>
  );
}

/** A number for counted news, a dot for "something new" (the catalog). */
function Badge({ value, className = '' }: { value?: number | boolean; className?: string }) {
  if (typeof value === 'number') return value > 0 ? <Count n={value} className={className} /> : null;
  return value ? <span className={`w-2 h-2 rounded-full bg-primary ${className}`} aria-label="новое" /> : null;
}

function NavItem({ to, onClick, children, badge }: { to?: string; onClick?: () => void; children: React.ReactNode; badge?: number | boolean }) {
  const { pathname } = useLocation();
  const active = !!to && pathname.startsWith(to);
  const cls = `label !text-[11px] transition-colors cursor-pointer inline-flex items-center gap-1.5 ${active ? '!text-text' : '!text-muted hover:!text-text'}`;
  const inner = <>{children}<Badge value={badge} className="!tracking-normal" /></>;
  if (to) return <Link to={to} className={cls}>{inner}</Link>;
  return <button onClick={onClick} className={cls}>{inner}</button>;
}

/** Hands its position number to the menu item inside. */
function MenuNumber({ n, children }: { n: string; children: React.ReactNode }) {
  return <MenuNumberContext.Provider value={n}>{children}</MenuNumberContext.Provider>;
}
const MenuNumberContext = createContext('');

function MenuItem({ to, href, onClick, children, badge }: { to?: string; href?: string; onClick?: () => void; children: React.ReactNode; badge?: number | boolean }) {
  const n = useContext(MenuNumberContext);
  const inner = (
    <>
      <span className="text-[11px] text-muted tabular-nums w-7 pt-3">{n}</span>
      <span className="font-display text-[30px] max-sm:text-[26px] leading-[1.25] text-text group-hover:translate-x-1.5 transition-transform duration-500 ease-[cubic-bezier(0.22,1,0.36,1)]">{children}</span>
      <Badge value={badge} className={typeof badge === 'number' ? 'ml-2.5 mt-3 !h-5 !min-w-5 !leading-5 !text-[11px]' : 'ml-2 mt-4'} />
    </>
  );
  const cls = 'group flex items-start py-2.5 border-b border-line/60 text-left cursor-pointer';
  // Another site on this address (the cooperative): a real page load
  if (href) return <a href={href} data-own-nav className={cls}>{inner}</a>;
  if (to) return <Link to={to} className={cls}>{inner}</Link>;
  return <button onClick={onClick} className={cls}>{inner}</button>;
}
