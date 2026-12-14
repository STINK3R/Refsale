export interface Category {
  id: number;
  name: string;
  description?: string;
  /** The category is a page of its own: picture, slogan, "как это работает". */
  hero_image?: string;
  slogan?: string;
  intro?: string;
  /** "Не нашли свой аромат?…" — the plate at the top of the category's products. */
  request_text?: string;
  /** The two shops this category's prices are compared with. */
  compare_label_1?: string;
  compare_label_2?: string;
  sort_order?: number;
  /** The page's accent colour, e.g. #DDF2B2 for food. */
  accent_color?: string;
  /** Optional bold version for bars and highlights; derived when empty. */
  accent_strong?: string;
  created_at?: string;
}

/** A volume / packaging option of one product, with prices of its own. */
export interface ProductVariant {
  id: number;
  label: string;
  price: number;
  promo_price?: number | null;
  has_promo_price?: boolean;
  compare_price_1?: number | null;
  compare_price_2?: number | null;
  /** What the shop pays (admin only, never in the catalog) */
  purchase_price?: number | null;
  is_available?: boolean;
}

export interface ProductImage {
  id: number;
  product_id: number;
  url: string;
  is_main: boolean;
  sort_order: number;
}

export interface Product {
  id: number;
  name: string;
  /** From its reviews: average stars and how many */
  rating_avg?: number | null;
  rating_count?: number;
  price: number | null;
  promo_price?: number | null;
  description?: string;
  category_id: number | null;
  subcategory_id?: number | null;
  badge?: string | null;
  image_url?: string | null;
  images?: ProductImage[];
  is_available: boolean;
  requires_variant?: boolean;
  /** True when the admin set a lower price for promo-code holders. */
  has_promo_price?: boolean;
  compare_price_1?: number | null;
  compare_price_2?: number | null;
  /** What the shop pays (admin only, never in the catalog) */
  purchase_price?: number | null;
  /** The shop of each comparison price (empty: the category's) and a link
   *  to the item on its site */
  compare_shop_1?: string | null;
  compare_shop_2?: string | null;
  compare_url_1?: string | null;
  compare_url_2?: string | null;
  /** When present, the buyer picks one and its price applies. */
  variants?: ProductVariant[];
  is_adult?: boolean;
  created_at?: string;
}

export interface Subcategory {
  id: number;
  category_id: number;
  name: string;
  description?: string;
  /** A brand's logo or a type's picture, shown on its chip and plate. */
  image?: string;
  accent_color?: string;
  slogan?: string;
  /** A brand (not a type): it runs in the strip of logos */
  is_brand?: boolean;
  created_at?: string;
}

export interface User {
  id: number;
  full_name: string;
  phone: string;
  email?: string;
  address: string;
  telegram_username?: string;
  is_leader?: boolean;
  /** The member's picture (optional) */
  avatar_url?: string;
  /** When the consent to personal data processing was given; null — not yet */
  pd_consent_at?: string | null;
  /** Letters about offers and promo codes (38-ФЗ) */
  marketing_consent?: boolean;
  /** A supplier's account (set in the admin panel) */
  is_supplier?: boolean;
  leader_can_write?: boolean;
  is_blocked?: boolean;
  created_at?: string;
}

export interface CartItem {
  id: number;
  name: string;
  price: number | null;
  image_url?: string | null;
  qty: number;
  /** Buyer's note for "уточните вариант" products (volume, shade…). */
  variant_comment?: string;
  /** Chosen volume / packaging; one product can sit in the cart once per variant. */
  variant_id?: number | null;
  variant_label?: string;
}

export type OrderStatus = 'new' | 'accepted' | 'processing' | 'shipping' | 'done' | 'cancelled';

export interface OrderItem {
  id?: number;
  name: string;
  qty: number;
  price: number;
  base_price?: number;
  image_url?: string | null;
  variant_comment?: string;
}

export interface Order {
  id: number;
  full_name: string;
  phone: string;
  address: string;
  comment?: string;
  items: string;
  total: number;
  status: OrderStatus;
  promo_code?: string | null;
  discount_amount?: number;
  user_id: number | null;
  created_at?: string;
}

export interface Review {
  id: number;
  user_id: number;
  user_name: string;
  text: string;
  rating: number;
  category_id?: number | null;
  created_at: string;
  /** JSON array of /uploads/... urls as stored by the API. */
  images?: string | string[] | null;
  /** A review of one product: shown under it */
  product_id?: number | null;
  product_name?: string | null;
  product_image?: string | null;
  /** A delivered order of this buyer holds the product */
  verified?: boolean;
  avatar_url?: string;
}

export interface SupportTicket {
  id: number;
  user_id: number | null;
  user_name: string;
  subject: string;
  status: 'open' | 'in_progress' | 'closed';
  created_at: string;
  updated_at: string;
  unread?: boolean;
}

export interface SupportMessage {
  id: number;
  ticket_id: number;
  sender_type: 'user' | 'admin' | 'leader';
  sender_name: string;
  text: string;
  created_at: string;
  images?: string | string[] | null;
}

export interface OrderChatMessage {
  id: number;
  order_id: number;
  sender_type: 'user' | 'admin' | 'leader' | 'supplier';
  sender_name: string;
  text: string;
  created_at: string;
  images?: string | string[] | null;
  sender_user_id?: number | null;
  avatar_url?: string | null;
}

export interface PartnerChatParticipant {
  id: number;
  name: string;
  avatar_url: string;
  role: string;
}

export interface PartnerChatMessage {
  id: number;
  conversation_id: number;
  sender_id: number;
  sender_name: string;
  sender_role: string;
  avatar_url: string;
  text: string;
  images: string | string[] | null;
  created_at: string;
}

export interface PartnerConversation {
  id: number;
  updated_at: string;
  other_id: number;
  other_name: string;
  other_avatar: string;
  other_role: string;
  last_text: string;
  last_at: string | null;
  unread: boolean;
}

export interface OrderChatSummary {
  order_id: number;
  status: Order['status'];
  total: number;
  items: string;
  created_at: string;
  last_text: string | null;
  last_sender: 'user' | 'admin' | 'leader' | 'supplier' | null;
  last_at: string | null;
  unread: boolean;
}
