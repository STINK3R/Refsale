import type { Category, Subcategory, Product, User, Order, Review } from '../types';
import { setToken } from './authToken';

export const API_BASE = import.meta.env.VITE_API_URL || '';

async function _api<T = unknown>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await fetch(API_BASE + path, options);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ error: res.statusText }));
    throw new Error(err.error || 'Ошибка сервера');
  }
  return res.json();
}

function _post<T = unknown>(path: string, body: unknown): Promise<T> {
  return _api<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
}

function _patch<T = unknown>(path: string, body: unknown): Promise<T> {
  return _api<T>(path, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
}

// ==================== SETTINGS ====================
export async function fetchSettings(): Promise<Record<string, string>> {
  return _api<Record<string, string>>('/api/settings').catch(() => ({}));
}

export async function loginUser(email: string, password: string): Promise<{ user?: User; error?: string }> {
  try {
    const res = await _post<{ user?: User; token?: string }>('/api/login', { email, password });
    if (res.token) setToken(res.token);
    return res;
  } catch (e: unknown) {
    return { error: (e as Error).message };
  }
}

export async function updateUser(id: number, updates: Partial<User & { password?: string }>): Promise<{ user?: User; error?: string }> {
  try {
    // Changing the password invalidates every older token, so the server hands
    // back a fresh one to keep this session alive.
    const res = await _patch<{ user?: User; token?: string }>(`/api/user/${id}`, updates);
    if (res.token) setToken(res.token);
    return res;
  } catch (e: unknown) {
    return { error: (e as Error).message };
  }
}

/**
 * The signed-in account, fresh. `expired`: the server no longer takes this
 * browser's token (30 days passed, the password changed, the account went) —
 * as opposed to a failed request, after which the saved account stays.
 */
export async function fetchOwnUser(id: number): Promise<{ user?: User; expired?: boolean }> {
  try {
    const res = await fetch(`${API_BASE}/api/user/${id}`);
    if (res.status === 401 || res.status === 403 || res.status === 404) return { expired: true };
    if (!res.ok) return {};
    const d = await res.json();
    return d.user ? { user: d.user } : {};
  } catch {
    return {};
  }
}

export async function forgotPassword(email: string): Promise<{ success?: boolean; error?: string }> {
  try {
    return await _post('/api/forgot-password', { email });
  } catch (e: unknown) {
    return { error: (e as Error).message };
  }
}

export async function resetPassword(token: string, new_password: string): Promise<{ success?: boolean; error?: string }> {
  try {
    return await _post('/api/reset-password', { token, new_password });
  } catch (e: unknown) {
    return { error: (e as Error).message };
  }
}

// ==================== REVIEWS ====================
export async function fetchReviews(categoryId?: number | null): Promise<Review[]> {
  try {
    return await _api(categoryId ? `/api/reviews?category_id=${categoryId}` : '/api/reviews');
  } catch {
    return [];
  }
}

export interface ReviewSummary {
  avg: number | null;
  count: number;
  by_star: Record<string, number>;
  with_photos: number;
}

/** A page of reviews with the set's summary, the way a marketplace lists them. */
export async function fetchReviewList(q: {
  category_id?: number; product_id?: number; rating?: number; photos?: boolean;
  sort?: 'new' | 'high' | 'low'; limit?: number; offset?: number;
}): Promise<{ items: Review[]; total: number; summary: ReviewSummary } | null> {
  const p = new URLSearchParams();
  if (q.category_id) p.set('category_id', String(q.category_id));
  if (q.product_id) p.set('product_id', String(q.product_id));
  if (q.rating) p.set('rating', String(q.rating));
  if (q.photos) p.set('photos', '1');
  if (q.sort) p.set('sort', q.sort);
  p.set('limit', String(q.limit ?? 20));
  p.set('offset', String(q.offset ?? 0));
  try { return await _api(`/api/reviews/list?${p}`); } catch { return null; }
}

/** The member's picture: shown to others, so only with that consent. */
export async function setAvatar(url: string, consent: boolean): Promise<string | null> {
  try { await _post('/api/privacy/avatar', { url, consent }); return null; } catch (e) { return (e as Error).message || 'Не удалось сохранить'; }
}

export async function addReview(review: { user_id: number; text: string; rating: number; images?: string[]; category_id?: number | null; product_id?: number | null }): Promise<Review | null> {
  try {
    return await _post('/api/reviews', review);
  } catch {
    return null;
  }
}

export async function uploadFile(file: File, prefix: string, userId?: number): Promise<string | null> {
  const form = new FormData();
  form.append('file', file);
  form.append('prefix', prefix);
  // If userId provided, use the public authenticated endpoint (for sellers, etc.);
  // otherwise fall back to the admin endpoint.
  const endpoint = userId ? '/api/upload' : '/api/admin/upload';
  if (userId) form.append('user_id', String(userId));
  try {
    const d = await _api<{ url: string }>(endpoint, { method: 'POST', body: form });
    return d.url || null;
  } catch {
    return null;
  }
}

// ==================== PERSONAL DATA ====================
/** Confirms the processing consent (and sets letters about offers). */
export async function grantConsent(marketing: boolean): Promise<boolean> {
  try { await _post('/api/privacy/consent', { pd: true, marketing }); return true; } catch { return false; }
}

export async function setMarketingConsent(on: boolean): Promise<boolean> {
  try { await _post('/api/privacy/consent', { marketing: on }); return true; } catch { return false; }
}

export async function fetchConsent(): Promise<{ pd: boolean; marketing: boolean } | null> {
  try { return await _api('/api/privacy/consent'); } catch { return null; }
}

/** Deletes the account (withdraws consent). Returns an error text, or null. */
export async function deleteAccount(password: string): Promise<string | null> {
  try { await _post('/api/privacy/delete-account', { password }); return null; } catch (e) { return (e as Error).message || 'Не удалось удалить аккаунт'; }
}

// ==================== SUPPORT ====================
export async function createSupportTicket(data: { user_id: number; user_name: string; subject: string; text: string; product_id?: number | null; images?: string[]; promo_code?: string | null }): Promise<unknown> {
  return _post('/api/support/tickets', data);
}

export async function fetchUserTickets(userId: number): Promise<import('../types').SupportTicket[]> {
  try { return await _api(`/api/support/tickets/${userId}`); } catch { return []; }
}

export async function fetchTicketMessages(ticketId: number): Promise<import('../types').SupportMessage[]> {
  try { return await _api(`/api/support/tickets/${ticketId}/messages`); } catch { return []; }
}

export async function sendTicketMessage(ticketId: number, data: { sender_type: string; sender_name: string; text: string; images?: string[] }): Promise<unknown> {
  return _post(`/api/support/tickets/${ticketId}/messages`, data);
}

export async function fetchSupportUnreadCount(userId: number): Promise<number> {
  try { const d = await _api<{ count: number }>(`/api/support/unread-count/${userId}`); return d.count || 0; } catch { return 0; }
}

// ==================== ORDER CHAT ====================
export async function fetchUserOrderChats(userId: number): Promise<import('../types').OrderChatSummary[]> {
  try { return await _api(`/api/user/${userId}/order-chats`); } catch { return []; }
}

export async function fetchOrderMessages(orderId: number, userId: number): Promise<{ messages: import('../types').OrderChatMessage[]; status: string | null; history?: Record<string, string> }> {
  try {
    const result = await _api<{ messages: import('../types').OrderChatMessage[]; status: string | null; history?: Record<string, string> }>(`/api/orders/${orderId}/messages?user_id=${userId}`);
    window.dispatchEvent(new Event('refsale:order-chat-read'));
    return result;
  } catch { return { messages: [], status: null }; }
}

export async function sendOrderMessage(orderId: number, data: { user_id: number; sender_name: string; text: string; images?: string[] }): Promise<import('../types').OrderChatMessage> {
  return _post(`/api/orders/${orderId}/messages`, data);
}

export async function fetchOrderChatsUnread(userId: number): Promise<number> {
  try { const d = await _api<{ count: number }>(`/api/user/${userId}/order-chats/unread-count`); return d.count || 0; } catch { return 0; }
}

// ==================== PARTNER CHAT ====================
export async function fetchPartnerContacts(q = ''): Promise<import('../types').PartnerChatParticipant[]> {
  try { return await _api(`/api/partner-chat/contacts${q ? `?q=${encodeURIComponent(q)}` : ''}`); } catch { return []; }
}

export async function fetchPartnerConversations(): Promise<import('../types').PartnerConversation[]> {
  try { return await _api('/api/partner-chat/conversations'); } catch { return []; }
}

export async function openPartnerConversation(userId: number): Promise<{ id?: number; other?: import('../types').PartnerChatParticipant; error?: string }> {
  try { return await _post('/api/partner-chat/conversations', { user_id: userId }); }
  catch (e) { return { error: (e as Error).message }; }
}

export async function fetchPartnerMessages(conversationId: number): Promise<import('../types').PartnerChatMessage[]> {
  try {
    const d = await _api<{ messages: import('../types').PartnerChatMessage[] }>(`/api/partner-chat/conversations/${conversationId}/messages`);
    return d.messages || [];
  } catch { return []; }
}

export async function sendPartnerMessage(conversationId: number, text: string, images: string[] = []): Promise<import('../types').PartnerChatMessage> {
  return _post(`/api/partner-chat/conversations/${conversationId}/messages`, { text, images });
}

// ==================== STOREFRONT ====================
export interface Catalog {
  categories: Category[];
  subcategories: Subcategory[];
  products: Product[];
}

export async function fetchCatalog(): Promise<Catalog> {
  try {
    const d = await _api<Catalog>('/api/store/catalog');
    return { categories: d.categories || [], subcategories: d.subcategories || [], products: d.products || [] };
  } catch {
    return { categories: [], subcategories: [], products: [] };
  }
}

export interface PromoResult {
  valid?: boolean;
  code?: string;
  label?: string;
  leader_name?: string;
  /** ISO date the code stops working, null when it has no end date */
  expires_at?: string | null;
  /** product id (or "v" + variant id) → price for promo-code holders */
  prices?: Record<string, number>;
  /** 'all' | 'category' | 'products', and the same in words for the buyer */
  scope?: string;
  scope_category_id?: number | null;
  scope_product_ids?: number[];
  scope_text?: string;
  error?: string;
}

/** A code the buyer took off: the server stops reminding them about it. */
export async function forgetStorePromo(code: string): Promise<void> {
  try { await _post('/api/store/promo/forget', { code }); } catch { /* not signed in, or offline */ }
}

export async function validateStorePromo(code: string): Promise<PromoResult> {
  try {
    return await _post<PromoResult>('/api/store/promo/validate', { code });
  } catch (e: unknown) {
    return { error: (e as Error).message };
  }
}

export interface FirstPurchaseCouponResult {
  eligible?: boolean;
  code?: string;
  discount_amount?: number;
  expires_at?: string | null;
  error?: string;
}

/** The API issues a single-use coupon only for this authenticated account. */
/** Public: the welcome gift's size, shown to guests as a reason to sign up. */
export async function fetchFirstPurchaseOffer(): Promise<{ enabled: boolean; discount_amount: number }> {
  try {
    const res = await fetch(API_BASE + '/api/store/first-purchase-offer');
    const body = await res.json();
    return { enabled: !!body.enabled, discount_amount: Number(body.discount_amount) || 0 };
  } catch { return { enabled: false, discount_amount: 0 }; }
}

export async function fetchFirstPurchaseCoupon(): Promise<FirstPurchaseCouponResult> {
  try { return await _api<FirstPurchaseCouponResult>('/api/store/first-purchase-coupon'); }
  catch (e: unknown) { return { eligible: false, error: (e as Error).message }; }
}

export async function storeRegister(data: { full_name: string; email: string; password: string; phone?: string; consent_pd: boolean; consent_marketing: boolean }): Promise<{ user?: User; error?: string; exists?: boolean }> {
  const res = await fetch(API_BASE + '/api/store/register', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  const body = await res.json().catch(() => ({ error: 'Ошибка сервера' }));
  if (!res.ok) return { error: body.error || 'Ошибка регистрации', exists: !!body.exists };
  if (body.token) setToken(body.token);
  return { user: body.user };
}

export interface StoreOrderPayload {
  full_name: string;
  phone: string;
  address: string;
  comment?: string;
  contact_method: string;
  promo_code?: string | null;
  /** Every code on: one per category at most */
  promo_codes?: string[];
  first_purchase_coupon_code?: string;
  items: { id: number; qty: number; variant_id?: number | null; variant_comment?: string }[];
}

export async function createStoreOrder(data: StoreOrderPayload): Promise<{ order?: Order; error?: string; promo_invalid?: boolean; promo_code?: string; first_purchase_coupon_invalid?: boolean; phone_required?: boolean }> {
  const res = await fetch(API_BASE + '/api/store/orders', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  const body = await res.json().catch(() => ({ error: 'Ошибка сервера' }));
  if (!res.ok) return { error: body.error || 'Не удалось оформить заказ', promo_invalid: !!body.promo_invalid, promo_code: body.promo_code, first_purchase_coupon_invalid: !!body.first_purchase_coupon_invalid, phone_required: !!body.phone_required };
  return { order: body as Order };
}

export async function cancelStoreOrder(orderId: number): Promise<{ error?: string }> {
  try {
    await _post(`/api/store/orders/${orderId}/cancel`, {});
    return {};
  } catch (e: unknown) {
    return { error: (e as Error).message };
  }
}

// ==================== OPINION LEADER CABINET ====================
export interface LeaderPromo {
  code: string;
  label: string;
  is_active: boolean;
  current_uses: number;
  max_uses: number | null;
  reward_amount: number;
  expires_at: string | null;
  orders: number;
  done: number;
}

export interface LeaderOverview {
  leader: { name: string; can_write: boolean };
  promos: LeaderPromo[];
  stats: {
    total: number; awaiting: number; in_progress: number; done: number; cancelled: number;
    revenue_done: number; reward_earned: number; reward_pending: number;
  };
}

export interface LeaderOrder {
  id: number;
  buyer: string;
  status: import('../types').OrderStatus;
  total: number;
  discount_amount: number;
  items: string;
  promo_code: string | null;
  leader_reward: number;
  created_at: string;
  confirmed_at: string | null;
  last_text: string | null;
  last_at: string | null;
  msg_count: number;
}

export async function fetchLeaderOverview(): Promise<{ data?: LeaderOverview; error?: string }> {
  try { return { data: await _api<LeaderOverview>('/api/leader/overview') }; }
  catch (e: unknown) { return { error: (e as Error).message }; }
}

export async function fetchLeaderOrders(): Promise<LeaderOrder[]> {
  try { return await _api('/api/leader/orders'); } catch { return []; }
}

export async function fetchLeaderOrderMessages(orderId: number): Promise<{ messages: import('../types').OrderChatMessage[]; status: string | null; can_write: boolean; history?: Record<string, string> }> {
  try { return await _api(`/api/leader/orders/${orderId}/messages`); }
  catch { return { messages: [], status: null, can_write: false }; }
}

export async function sendLeaderOrderMessage(orderId: number, text: string, images: string[] = []): Promise<import('../types').OrderChatMessage> {
  return _post(`/api/leader/orders/${orderId}/messages`, { text, images });
}

export async function setLeaderOrderStatus(orderId: number, status: string): Promise<{ error?: string }> {
  try { await _post(`/api/leader/orders/${orderId}/status`, { status }); return {}; }
  catch (e: unknown) { return { error: (e as Error).message }; }
}

// ==================== SUPPLIER CABINET ====================
export type Moderation = 'pending' | 'approved' | 'rejected';

export interface SupplierOverview {
  supplier: { name: string };
  products: { total: number; on_sale: number; pending: number; rejected: number };
  orders: { total: number; active: number; done: number; revenue_done: number };
}

export interface SupplierProduct {
  id: number;
  name: string;
  description: string;
  price: number;
  promo_price: number | null;
  compare_price_1: number | null;
  compare_price_2: number | null;
  category_id: number | null;
  subcategory_id: number | null;
  category_name: string | null;
  image_url: string | null;
  images: string[];
  is_available: boolean;
  moderation: Moderation;
  moderation_note: string;
  created_at: string;
}

export interface SupplierProductForm {
  name: string;
  description: string;
  price: number | null;
  compare_price_1: number | null;
  compare_price_2: number | null;
  category_id: number | null;
  subcategory_id: number | null;
  is_available: boolean;
  images: string[];
}

export interface SupplierOrder {
  id: number;
  status: import('../types').OrderStatus;
  created_at: string;
  buyer: string;
  /** Only this supplier's lines of the order */
  items: import('../types').OrderItem[];
  total: number;
  last_text: string | null;
  last_at: string | null;
  supplier_confirmation?: SupplierOrderConfirmation;
}

export interface SupplierOrderConfirmation {
  state?: 'pending' | 'approved' | 'unavailable';
  delivery_eta?: string | null;
  delivery_note?: string;
  updated_at?: string;
}

export async function fetchSupplierOverview(): Promise<{ data?: SupplierOverview; error?: string }> {
  try { return { data: await _api<SupplierOverview>('/api/supplier/overview') }; }
  catch (e: unknown) { return { error: (e as Error).message }; }
}

export async function fetchSupplierProducts(): Promise<SupplierProduct[]> {
  try { return await _api('/api/supplier/products'); } catch { return []; }
}

export async function saveSupplierProduct(id: number | null, data: Partial<SupplierProductForm>): Promise<{ moderation?: Moderation; error?: string }> {
  try {
    return id
      ? await _patch(`/api/supplier/products/${id}`, data)
      : await _post('/api/supplier/products', data);
  } catch (e: unknown) { return { error: (e as Error).message }; }
}

export async function deleteSupplierProduct(id: number): Promise<{ error?: string }> {
  try { await _api(`/api/supplier/products/${id}`, { method: 'DELETE' }); return {}; }
  catch (e: unknown) { return { error: (e as Error).message }; }
}

export async function fetchSupplierOrders(): Promise<SupplierOrder[]> {
  try { return await _api('/api/supplier/orders'); } catch { return []; }
}

export async function fetchSupplierOrderMessages(orderId: number): Promise<{ messages: import('../types').OrderChatMessage[]; status: string | null; history?: Record<string, string>; supplier_confirmation?: SupplierOrderConfirmation }> {
  try { return await _api(`/api/supplier/orders/${orderId}/messages`); }
  catch { return { messages: [], status: null }; }
}

export async function sendSupplierOrderMessage(orderId: number, text: string, images: string[] = []): Promise<import('../types').OrderChatMessage> {
  return _post(`/api/supplier/orders/${orderId}/messages`, { text, images });
}

export async function confirmSupplierOrderPart(orderId: number, data: { decision: 'approve' | 'unavailable'; delivery_eta?: string; delivery_note?: string }): Promise<{ confirmation?: SupplierOrderConfirmation; message?: import('../types').OrderChatMessage; error?: string }> {
  try { return await _post(`/api/supplier/orders/${orderId}/confirmation`, data); }
  catch (e: unknown) { return { error: (e as Error).message }; }
}
