"""Database structure RefSale needs on top of db/init.sql.

Runs once when the app starts (and from the scripts in scripts/). Every
statement is idempotent, so it is safe both on a fresh database and on one that
has been running for a while. Nothing here runs per request.
"""

from .db import get_db

_TABLES = [
    # Who is signed in to the admin panel: a session ends on sign-out, on a
    # password change and with the account, not only when its token expires
    """CREATE TABLE IF NOT EXISTS ref_admin_sessions (
        sid VARCHAR(64) PRIMARY KEY,
        admin_id INTEGER NOT NULL DEFAULT 0,
        pw_mark VARCHAR(64) NOT NULL,
        ip VARCHAR(64) DEFAULT '',
        user_agent VARCHAR(300) DEFAULT '',
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        revoked_at TIMESTAMPTZ
    )""",
    # Order chat and when the buyer last opened it (drives the unread badge)
    """CREATE TABLE IF NOT EXISTS coop_order_messages (
        id SERIAL PRIMARY KEY,
        order_id INTEGER REFERENCES coop_orders(id) ON DELETE CASCADE,
        sender_type VARCHAR(10) DEFAULT 'user',
        sender_name VARCHAR(255) DEFAULT '',
        text TEXT NOT NULL,
        created_at TIMESTAMPTZ DEFAULT NOW()
    )""",
    """CREATE TABLE IF NOT EXISTS coop_order_chat_seen (
        order_id INTEGER PRIMARY KEY REFERENCES coop_orders(id) ON DELETE CASCADE,
        seen_at TIMESTAMPTZ DEFAULT NOW(),
        seen_message_id BIGINT DEFAULT 0
    )""",
    # Private peer conversations between verified suppliers and opinion leaders.
    # The canonical pair keeps one thread per two accounts without exposing
    # personal contact details to other participants.
    """CREATE TABLE IF NOT EXISTS ref_partner_conversations (
        id SERIAL PRIMARY KEY,
        participant_low_id INTEGER NOT NULL REFERENCES coop_users(id) ON DELETE CASCADE,
        participant_high_id INTEGER NOT NULL REFERENCES coop_users(id) ON DELETE CASCADE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CHECK (participant_low_id < participant_high_id),
        UNIQUE (participant_low_id, participant_high_id)
    )""",
    """CREATE TABLE IF NOT EXISTS ref_partner_messages (
        id BIGSERIAL PRIMARY KEY,
        conversation_id INTEGER NOT NULL REFERENCES ref_partner_conversations(id) ON DELETE CASCADE,
        sender_id INTEGER NOT NULL REFERENCES coop_users(id) ON DELETE CASCADE,
        text TEXT NOT NULL DEFAULT '',
        images TEXT NOT NULL DEFAULT '[]',
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )""",
    """CREATE TABLE IF NOT EXISTS ref_partner_chat_seen (
        conversation_id INTEGER NOT NULL REFERENCES ref_partner_conversations(id) ON DELETE CASCADE,
        user_id INTEGER NOT NULL REFERENCES coop_users(id) ON DELETE CASCADE,
        seen_message_id BIGINT NOT NULL DEFAULT 0,
        seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY (conversation_id, user_id)
    )""",
    # Opinion leaders' referral codes
    """CREATE TABLE IF NOT EXISTS ref_promos (
        id SERIAL PRIMARY KEY,
        code VARCHAR(50) NOT NULL UNIQUE,
        label VARCHAR(255) DEFAULT '',
        leader_id INTEGER REFERENCES coop_users(id) ON DELETE SET NULL,
        reward_amount NUMERIC(12,2) DEFAULT 0,
        is_active BOOLEAN DEFAULT TRUE,
        max_uses INTEGER DEFAULT NULL,
        current_uses INTEGER DEFAULT 0,
        expires_at TIMESTAMPTZ DEFAULT NULL,
        created_at TIMESTAMPTZ DEFAULT NOW()
    )""",
    # Volume / packaging options of one product, each with its own prices
    # ("50 мл, тестер"), so the catalog needs no card per bottle size.
    """CREATE TABLE IF NOT EXISTS ref_product_variants (
        id SERIAL PRIMARY KEY,
        product_id INTEGER NOT NULL REFERENCES coop_products(id) ON DELETE CASCADE,
        label VARCHAR(200) NOT NULL,
        price NUMERIC(12,2) NOT NULL,
        promo_price NUMERIC(12,2) DEFAULT NULL,
        compare_price_1 NUMERIC(12,2) DEFAULT NULL,
        compare_price_2 NUMERIC(12,2) DEFAULT NULL,
        is_available BOOLEAN DEFAULT TRUE,
        sort_order INTEGER DEFAULT 0
    )""",
    # Devices a buyer turned notifications on for (one row per browser)
    """CREATE TABLE IF NOT EXISTS ref_push_subscriptions (
        id SERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES coop_users(id) ON DELETE CASCADE,
        endpoint TEXT NOT NULL UNIQUE,
        p256dh TEXT NOT NULL,
        auth TEXT NOT NULL,
        user_agent TEXT DEFAULT '',
        created_at TIMESTAMPTZ DEFAULT NOW()
    )""",
    # When each chat last sent its "you have a reply" email (throttling)
    # Wrong passwords per login (app/utils.py, login_wait): user:<email>, admin:<login>
    """CREATE TABLE IF NOT EXISTS ref_login_guard (
        login VARCHAR(255) PRIMARY KEY,
        fails INT NOT NULL DEFAULT 0,
        last_fail_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        known_ips TEXT NOT NULL DEFAULT ''
    )""",
    """CREATE TABLE IF NOT EXISTS ref_notify_email_log (
        key VARCHAR(100) PRIMARY KEY,
        sent_at TIMESTAMPTZ DEFAULT NOW()
    )""",
    # When an order reached each status: the buyer sees the date and time
    # under every step of the track ("принят 16.10 15:14").
    """CREATE TABLE IF NOT EXISTS ref_order_status_log (
        id SERIAL PRIMARY KEY,
        order_id INTEGER NOT NULL REFERENCES coop_orders(id) ON DELETE CASCADE,
        status VARCHAR(20) NOT NULL,
        changed_at TIMESTAMPTZ DEFAULT NOW()
    )""",
    # Each supplier confirms only their own part of a mixed order. The shared
    # order status remains unchanged until every supplier has approved and the
    # platform confirms the order.
    """CREATE TABLE IF NOT EXISTS ref_order_supplier_steps (
        order_id INTEGER NOT NULL REFERENCES coop_orders(id) ON DELETE CASCADE,
        supplier_id INTEGER NOT NULL REFERENCES coop_users(id) ON DELETE CASCADE,
        state VARCHAR(20) NOT NULL DEFAULT 'pending',
        delivery_eta TIMESTAMPTZ DEFAULT NULL,
        delivery_note TEXT DEFAULT '',
        updated_at TIMESTAMPTZ DEFAULT NOW(),
        PRIMARY KEY (order_id, supplier_id)
    )""",
    # Which codes a signed-in buyer holds (they live in the browser), so the
    # site can remind them a week before one runs out (promo_reminders.py)
    # Every consent given or withdrawn (152-ФЗ): when, which version, from where
    """CREATE TABLE IF NOT EXISTS ref_consent_log (
        id SERIAL PRIMARY KEY,
        user_id INTEGER REFERENCES coop_users(id) ON DELETE SET NULL,
        kind VARCHAR(20) NOT NULL,
        granted BOOLEAN NOT NULL,
        version VARCHAR(20) NOT NULL,
        ip VARCHAR(64) DEFAULT '',
        user_agent TEXT DEFAULT '',
        created_at TIMESTAMPTZ DEFAULT NOW()
    )""",
    """CREATE TABLE IF NOT EXISTS ref_promo_activations (
        id SERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES coop_users(id) ON DELETE CASCADE,
        promo_id INTEGER NOT NULL REFERENCES ref_promos(id) ON DELETE CASCADE,
        activated_at TIMESTAMPTZ DEFAULT NOW(),
        seen_at TIMESTAMPTZ DEFAULT NOW(),
        reminded_for TIMESTAMPTZ DEFAULT NULL,
        UNIQUE (user_id, promo_id)
    )""",
    """CREATE TABLE IF NOT EXISTS ref_first_purchase_coupons (
        user_id INTEGER PRIMARY KEY REFERENCES coop_users(id) ON DELETE CASCADE,
        code VARCHAR(50) NOT NULL UNIQUE,
        discount_amount NUMERIC(12,2) NOT NULL,
        issued_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        expires_at TIMESTAMPTZ NOT NULL,
        used_at TIMESTAMPTZ DEFAULT NULL,
        used_order_id INTEGER DEFAULT NULL
    )""",
    # ── News in the catalog ─────────────────────────────
    # Two feeds: 'buyers' (everyone reads it) and 'partners' (opinion leaders
    # and suppliers only). Admins, leaders and suppliers post; signed-in
    # readers of a feed like and comment. media is a JSON array of
    # {"url": "/uploads/...", "type": "image"|"video"}; tags a JSON array.
    """CREATE TABLE IF NOT EXISTS ref_news_posts (
        id SERIAL PRIMARY KEY,
        feed VARCHAR(20) NOT NULL DEFAULT 'buyers',
        title VARCHAR(300) NOT NULL,
        body TEXT NOT NULL DEFAULT '',
        tags TEXT NOT NULL DEFAULT '[]',
        media TEXT NOT NULL DEFAULT '[]',
        author_user_id INTEGER DEFAULT NULL REFERENCES coop_users(id) ON DELETE SET NULL,
        author_role VARCHAR(20) NOT NULL DEFAULT 'admin',
        author_name VARCHAR(255) NOT NULL DEFAULT '',
        is_pinned BOOLEAN NOT NULL DEFAULT FALSE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )""",
    """CREATE TABLE IF NOT EXISTS ref_news_likes (
        post_id INTEGER NOT NULL REFERENCES ref_news_posts(id) ON DELETE CASCADE,
        user_id INTEGER NOT NULL REFERENCES coop_users(id) ON DELETE CASCADE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY (post_id, user_id)
    )""",
    """CREATE TABLE IF NOT EXISTS ref_news_comments (
        id SERIAL PRIMARY KEY,
        post_id INTEGER NOT NULL REFERENCES ref_news_posts(id) ON DELETE CASCADE,
        user_id INTEGER DEFAULT NULL REFERENCES coop_users(id) ON DELETE SET NULL,
        author_name VARCHAR(255) NOT NULL DEFAULT '',
        author_role VARCHAR(20) NOT NULL DEFAULT 'buyer',
        text TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )""",
    # ── What every admin did (the owner's register) ─────
    # One row per changing request to the admin API: who, what, the request
    # body (passwords masked) and, for edits and deletions, the row as it was
    # before — so a deleted review or chat message can be read back later.
    """CREATE TABLE IF NOT EXISTS ref_admin_audit (
        id BIGSERIAL PRIMARY KEY,
        admin_id INTEGER NOT NULL DEFAULT 0,
        admin_username VARCHAR(100) NOT NULL DEFAULT '',
        admin_name VARCHAR(255) NOT NULL DEFAULT '',
        action VARCHAR(60) NOT NULL DEFAULT '',
        action_label VARCHAR(255) NOT NULL DEFAULT '',
        entity VARCHAR(60) NOT NULL DEFAULT '',
        entity_id VARCHAR(60) NOT NULL DEFAULT '',
        method VARCHAR(10) NOT NULL DEFAULT '',
        path TEXT NOT NULL DEFAULT '',
        status_code INTEGER NOT NULL DEFAULT 0,
        details TEXT NOT NULL DEFAULT '{}',
        snapshot TEXT DEFAULT NULL,
        ip VARCHAR(64) NOT NULL DEFAULT '',
        user_agent TEXT NOT NULL DEFAULT '',
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )""",
    # ── Shops prices are compared with ──────────────────
    # The names the admin picks from in the product window («ВкусВилл»), each
    # with the shop's site; the product keeps its own link to the item there.
    """CREATE TABLE IF NOT EXISTS ref_compare_shops (
        id SERIAL PRIMARY KEY,
        name VARCHAR(100) NOT NULL UNIQUE,
        site_url TEXT NOT NULL DEFAULT '',
        sort_order INTEGER NOT NULL DEFAULT 0,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )""",
    # ── Vote for new products ───────────────────────────
    # A supplier's price list (Excel / Word) becomes a list members scroll and
    # mark what should be brought in. Our price = the supplier's price + the
    # category's markup, unless the admin set a price by hand.
    """CREATE TABLE IF NOT EXISTS ref_vote_categories (
        id SERIAL PRIMARY KEY,
        name VARCHAR(255) NOT NULL UNIQUE,
        markup_percent NUMERIC(7,2) DEFAULT NULL,
        sort_order INTEGER NOT NULL DEFAULT 0,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )""",
    """CREATE TABLE IF NOT EXISTS ref_vote_items (
        id SERIAL PRIMARY KEY,
        category_id INTEGER REFERENCES ref_vote_categories(id) ON DELETE CASCADE,
        name VARCHAR(500) NOT NULL,
        brand VARCHAR(255) NOT NULL DEFAULT '',
        box_weight VARCHAR(100) NOT NULL DEFAULT '',
        packing VARCHAR(100) NOT NULL DEFAULT '',
        price_cashless NUMERIC(12,2) DEFAULT NULL,
        price_cash NUMERIC(12,2) DEFAULT NULL,
        price_note VARCHAR(100) NOT NULL DEFAULT '',
        price_override NUMERIC(12,2) DEFAULT NULL,
        is_active BOOLEAN NOT NULL DEFAULT TRUE,
        sort_order INTEGER NOT NULL DEFAULT 0,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )""",
    """CREATE TABLE IF NOT EXISTS ref_vote_votes (
        item_id INTEGER NOT NULL REFERENCES ref_vote_items(id) ON DELETE CASCADE,
        user_id INTEGER NOT NULL REFERENCES coop_users(id) ON DELETE CASCADE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY (item_id, user_id)
    )""",
    # What each line of an order cost the shop, as it stood when the order was
    # placed. Kept apart from the order's items, which the buyer reads.
    """CREATE TABLE IF NOT EXISTS ref_order_costs (
        order_id INTEGER NOT NULL REFERENCES coop_orders(id) ON DELETE CASCADE,
        product_id INTEGER NOT NULL,
        variant_id INTEGER DEFAULT NULL,
        purchase_price NUMERIC(12,2) NOT NULL
    )""",
]

# (table, column, definition) — added after the tables above exist.
_COLUMNS = [
    # Reviews of a product (shown under it), and «купил на RefSale»
    ("coop_reviews", "product_id", "INTEGER DEFAULT NULL"),
    ("coop_reviews", "verified", "BOOLEAN DEFAULT FALSE"),
    # A member's picture, shown by their reviews, forum posts and cabinet
    ("coop_users", "avatar_url", "TEXT DEFAULT ''"),
    # Consents (152-ФЗ, 38-ФЗ) and the deleted account's mark
    ("coop_users", "pd_consent_at", "TIMESTAMPTZ DEFAULT NULL"),
    ("coop_users", "pd_consent_version", "VARCHAR(20) DEFAULT NULL"),
    ("coop_users", "marketing_consent", "BOOLEAN DEFAULT FALSE"),
    ("coop_users", "marketing_consent_at", "TIMESTAMPTZ DEFAULT NULL"),
    ("coop_users", "deleted_at", "TIMESTAMPTZ DEFAULT NULL"),
    # A supplier's account: «О нас» shows them the supplier's branch
    ("coop_users", "is_supplier", "BOOLEAN DEFAULT FALSE"),
    # A supplier's own products (the /supplier cabinet): the admin reviews each
    # one before it shows in the catalog — pending, approved or rejected (with
    # a note). The platform's own products have no seller and are approved.
    # seller_id is the supplier's account; supplier_id is an older, unused
    # link to the cooperative's coop_suppliers table.
    ("coop_products", "seller_id", "INTEGER DEFAULT NULL REFERENCES coop_users(id) ON DELETE SET NULL"),
    ("coop_products", "moderation", "VARCHAR(20) DEFAULT 'approved'"),
    ("coop_products", "moderation_note", "TEXT DEFAULT ''"),
    ("coop_products", "submitted_at", "TIMESTAMPTZ DEFAULT NULL"),
    # Every code an order was placed with (several, one per category); the
    # leader of promo_code is the one credited for it
    ("coop_orders", "promo_codes", "TEXT DEFAULT NULL"),
    # "Не нашли?" plate at the top of a category page
    ("coop_categories", "request_text", "TEXT DEFAULT ''"),
    # Subcategories (brands, types) dress like categories: a logo or picture,
    # a colour, a slogan and a description, in an order the admin sets
    ("coop_subcategories", "image", "TEXT DEFAULT ''"),
    ("coop_subcategories", "accent_color", "VARCHAR(20) DEFAULT ''"),
    ("coop_subcategories", "slogan", "TEXT DEFAULT ''"),
    ("coop_subcategories", "sort_order", "INTEGER DEFAULT 0"),
    # A brand (not a type): it runs in the strip of logos
    ("coop_subcategories", "is_brand", "BOOLEAN DEFAULT FALSE"),
    # Forum posts can carry photos, like chat messages
    ("coop_forum_posts", "images", "TEXT DEFAULT '[]'"),
    # Catalog
    ("coop_products", "promo_price", "NUMERIC(12,2) DEFAULT NULL"),
    ("coop_products", "requires_variant", "BOOLEAN DEFAULT FALSE"),
    ("coop_products", "is_adult", "BOOLEAN DEFAULT FALSE"),
    # The same item at two other shops, for the "в других магазинах" line
    ("coop_products", "compare_price_1", "NUMERIC(12,2) DEFAULT NULL"),
    ("coop_products", "compare_price_2", "NUMERIC(12,2) DEFAULT NULL"),
    # A category is a page of its own: picture, slogan, "как это работает",
    # the two shops its prices are compared with, its accent colour.
    ("coop_categories", "hero_image", "TEXT DEFAULT ''"),
    ("coop_categories", "slogan", "TEXT DEFAULT ''"),
    ("coop_categories", "intro", "TEXT DEFAULT ''"),
    ("coop_categories", "compare_label_1", "VARCHAR(100) DEFAULT 'Золотое Яблоко'"),
    ("coop_categories", "compare_label_2", "VARCHAR(100) DEFAULT 'Рандеву'"),
    ("coop_categories", "sort_order", "INTEGER DEFAULT 0"),
    ("coop_categories", "accent_color", "VARCHAR(20) DEFAULT ''"),
    # Optional bold version of it (contact bar, active tab, highlights);
    # empty means the site derives it from accent_color.
    ("coop_categories", "accent_strong", "VARCHAR(20) DEFAULT ''"),
    ("coop_reviews", "category_id", "INTEGER DEFAULT NULL"),
    # Photo attachments: a JSON array of /uploads/... urls
    ("coop_reviews", "images", "TEXT DEFAULT '[]'"),
    ("coop_support_messages", "images", "TEXT DEFAULT '[]'"),
    ("coop_order_messages", "images", "TEXT DEFAULT '[]'"),
    # Accounts
    ("coop_users", "password_changed_at", "TIMESTAMPTZ DEFAULT NULL"),  # token revocation
    ("coop_users", "email_verified", "BOOLEAN DEFAULT FALSE"),
    ("coop_users", "is_leader", "BOOLEAN DEFAULT FALSE"),
    ("coop_users", "leader_can_write", "BOOLEAN DEFAULT FALSE"),
    # Emails about replies in chats; push is per device (ref_push_subscriptions)
    ("coop_users", "notify_email", "BOOLEAN DEFAULT TRUE"),
    # Pushes from the cooperative's dice game: prizes, deadlines, "your match is ready"
    ("coop_users", "notify_game", "BOOLEAN DEFAULT TRUE"),
    # Orders
    ("coop_orders", "promo_code", "VARCHAR(50) DEFAULT NULL"),
    ("coop_orders", "discount_amount", "NUMERIC(12,2) DEFAULT 0"),
    ("coop_orders", "first_purchase_coupon_code", "VARCHAR(50) DEFAULT NULL"),
    ("coop_orders", "ref_promo_id", "INTEGER DEFAULT NULL"),
    ("coop_orders", "leader_id", "INTEGER DEFAULT NULL"),
    ("coop_orders", "leader_reward", "NUMERIC(12,2) DEFAULT 0"),
    ("coop_orders", "contact_method", "VARCHAR(30) DEFAULT ''"),
    ("coop_orders", "confirmed_at", "TIMESTAMPTZ DEFAULT NULL"),
    ("coop_orders", "status_changed_at", "TIMESTAMPTZ DEFAULT NULL"),
    # What a promo code makes cheaper: everything, one category, or chosen
    # products (a JSON list of ids)
    ("ref_promos", "scope", "VARCHAR(20) DEFAULT 'all'"),
    ("ref_promos", "scope_category_id", "INTEGER DEFAULT NULL"),
    ("ref_promos", "scope_product_ids", "TEXT DEFAULT '[]'"),
    # Pre-order questions ("Связь с продавцом") attributed to a leader
    ("coop_support_tickets", "promo_code", "VARCHAR(50) DEFAULT NULL"),
    ("coop_support_tickets", "leader_id", "INTEGER DEFAULT NULL"),
    # Last time the administrator opened this conversation; newer buyer
    # messages are highlighted in the admin support inbox.
    ("coop_support_tickets", "admin_seen_at", "TIMESTAMPTZ DEFAULT NULL"),
    # Buyer read receipts do not depend on a reply. The admin queue stays
    # pending until the platform sends a later message.
    ("coop_support_tickets", "buyer_seen_message_id", "BIGINT DEFAULT 0"),
    ("coop_order_chat_seen", "seen_message_id", "BIGINT DEFAULT 0"),
    ("coop_order_messages", "sender_user_id", "INTEGER DEFAULT NULL REFERENCES coop_users(id) ON DELETE SET NULL"),
    # The shop each comparison price is from (a name from ref_compare_shops;
    # empty means the category's own) and a link to the item on its site
    ("coop_products", "compare_shop_1", "VARCHAR(100) DEFAULT ''"),
    ("coop_products", "compare_shop_2", "VARCHAR(100) DEFAULT ''"),
    ("coop_products", "compare_url_1", "TEXT DEFAULT ''"),
    ("coop_products", "compare_url_2", "TEXT DEFAULT ''"),
    # A post the admin signs with another name («Nomeritarif») gets its own picture
    ("ref_news_posts", "author_avatar_url", "TEXT DEFAULT ''"),
    # What the shop pays for an item (admin only, never in the catalog): the
    # order report sums it against what the buyers paid. A variant's own wins.
    ("coop_products", "purchase_price", "NUMERIC(12,2) DEFAULT NULL"),
    ("ref_product_variants", "purchase_price", "NUMERIC(12,2) DEFAULT NULL"),
]

_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_order_messages_order ON coop_order_messages(order_id)",
    "CREATE INDEX IF NOT EXISTS idx_variants_product ON ref_product_variants(product_id)",
    "CREATE INDEX IF NOT EXISTS idx_ref_promos_leader ON ref_promos(leader_id)",
    "CREATE INDEX IF NOT EXISTS idx_orders_leader ON coop_orders(leader_id)",
    "CREATE INDEX IF NOT EXISTS idx_orders_user ON coop_orders(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_order_costs_order ON ref_order_costs(order_id)",
    "CREATE INDEX IF NOT EXISTS idx_tickets_leader ON coop_support_tickets(leader_id)",
    "CREATE INDEX IF NOT EXISTS idx_status_log_order ON ref_order_status_log(order_id)",
    "CREATE INDEX IF NOT EXISTS idx_order_supplier_steps_supplier ON ref_order_supplier_steps(supplier_id, updated_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_partner_messages_conversation ON ref_partner_messages(conversation_id, id DESC)",
    "CREATE INDEX IF NOT EXISTS idx_partner_conversation_high ON ref_partner_conversations(participant_high_id, updated_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_partner_conversation_low ON ref_partner_conversations(participant_low_id, updated_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_push_user ON ref_push_subscriptions(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_products_seller ON coop_products(seller_id)",
    # "Latest message of a thread" lookups (unread badges, admin queues)
    "CREATE INDEX IF NOT EXISTS idx_order_messages_order_id ON coop_order_messages(order_id, id DESC)",
    "CREATE INDEX IF NOT EXISTS idx_support_messages_ticket_id ON coop_support_messages(ticket_id, id DESC)",
    "CREATE INDEX IF NOT EXISTS idx_news_posts_feed ON ref_news_posts(feed, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_news_comments_post ON ref_news_comments(post_id, id)",
    "CREATE INDEX IF NOT EXISTS idx_admin_audit_created ON ref_admin_audit(created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_admin_audit_admin ON ref_admin_audit(admin_id, admin_username, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_vote_items_category ON ref_vote_items(category_id, sort_order)",
    "CREATE INDEX IF NOT EXISTS idx_vote_votes_user ON ref_vote_votes(user_id)",
]

# Data fixes, idempotent. Photos added to a product's gallery used to arrive
# without a main one, so its card had no picture: the photo already used as
# the card's cover takes the star, else the first one, and a product with no
# cover gets it.
_REPAIRS = [
    # A product's plate can be the admin's own words, not only a preset code
    "ALTER TABLE coop_products ALTER COLUMN badge TYPE VARCHAR(40)",
    """UPDATE coop_product_images i SET is_main = TRUE
       FROM (SELECT DISTINCT ON (g.product_id) g.id, g.product_id
             FROM coop_product_images g JOIN coop_products p ON p.id = g.product_id
             ORDER BY g.product_id, (g.url = COALESCE(p.image_url, '')) DESC, g.sort_order, g.id) f
       WHERE i.id = f.id
         AND NOT EXISTS (SELECT 1 FROM coop_product_images m WHERE m.product_id = f.product_id AND m.is_main)""",
    """UPDATE coop_products p SET image_url = i.url
       FROM coop_product_images i
       WHERE i.product_id = p.id AND i.is_main AND COALESCE(p.image_url, '') = ''""",
    # Orders placed before the status log: their start, their confirmation and
    # the status they are in now, from the dates the order row kept.
    """INSERT INTO ref_order_status_log (order_id, status, changed_at)
       SELECT o.id, 'new', o.created_at FROM coop_orders o
       WHERE NOT EXISTS (SELECT 1 FROM ref_order_status_log l WHERE l.order_id = o.id)""",
    """INSERT INTO ref_order_status_log (order_id, status, changed_at)
       SELECT o.id, 'accepted', o.confirmed_at FROM coop_orders o
       WHERE o.confirmed_at IS NOT NULL AND o.status IN ('processing', 'shipping', 'done')
         AND NOT EXISTS (SELECT 1 FROM ref_order_status_log l WHERE l.order_id = o.id AND l.status = 'accepted')""",
    """INSERT INTO ref_order_status_log (order_id, status, changed_at)
       SELECT o.id, o.status, COALESCE(o.status_changed_at, o.created_at) FROM coop_orders o
       WHERE o.status <> 'new'
         AND NOT EXISTS (SELECT 1 FROM ref_order_status_log l WHERE l.order_id = o.id AND l.status = o.status)""",
    # Order numbers start at 101: "заказ №2" reads like a shop nobody uses.
    # Orders already placed keep their numbers.
    """DO $$
    DECLARE seq text := pg_get_serial_sequence('coop_orders', 'id'); last bigint;
    BEGIN
      IF seq IS NOT NULL THEN
        EXECUTE format('SELECT last_value FROM %s', seq) INTO last;
        IF last < 100 THEN
          PERFORM setval(seq, GREATEST(100, (SELECT COALESCE(MAX(id), 0) FROM coop_orders)), true);
        END IF;
      END IF;
    END $$""",
    # Backfill supplier participants for orders that were created before the
    # per-supplier confirmation flow. Existing progressed orders are treated
    # as already confirmed; new orders still wait for every supplier.
    """INSERT INTO ref_order_supplier_steps (order_id, supplier_id, state)
       SELECT DISTINCT o.id, p.seller_id,
              CASE WHEN o.status = 'new' THEN 'pending' ELSE 'approved' END
       FROM coop_orders o
       CROSS JOIN LATERAL jsonb_array_elements(
           CASE WHEN jsonb_typeof(o.items::jsonb) = 'array' THEN o.items::jsonb ELSE '[]'::jsonb END) it
       JOIN coop_products p ON p.id = CASE WHEN (it->>'id') ~ '^[0-9]{1,9}$' THEN (it->>'id')::int ELSE NULL END
       WHERE p.seller_id IS NOT NULL
       ON CONFLICT (order_id, supplier_id) DO NOTHING""",
    # Read receipts moved from timestamps to message ids. Carry the old
    # "seen at" over, so existing chats do not light up as unread after the
    # update. A buyer who wrote in a thread has seen everything before it.
    """UPDATE coop_order_chat_seen s SET seen_message_id = x.mid
       FROM (SELECT s2.order_id, MAX(m.id) AS mid
             FROM coop_order_chat_seen s2
             JOIN coop_order_messages m ON m.order_id = s2.order_id AND m.created_at <= s2.seen_at
             GROUP BY s2.order_id) x
       WHERE x.order_id = s.order_id AND x.mid > COALESCE(s.seen_message_id, 0)""",
    """INSERT INTO coop_order_chat_seen (order_id, seen_at, seen_message_id)
       SELECT m.order_id, MAX(m.created_at), MAX(m.id) FROM coop_order_messages m
       WHERE m.sender_type = 'user' GROUP BY m.order_id
       ON CONFLICT (order_id) DO UPDATE SET seen_message_id =
           GREATEST(COALESCE(coop_order_chat_seen.seen_message_id, 0), EXCLUDED.seen_message_id)""",
    """UPDATE coop_support_tickets t SET buyer_seen_message_id = x.mid
       FROM (SELECT ticket_id, MAX(id) AS mid FROM coop_support_messages
             WHERE sender_type = 'user' GROUP BY ticket_id) x
       WHERE x.ticket_id = t.id AND x.mid > COALESCE(t.buyer_seen_message_id, 0)""",
]

# One-time data moves: (settings key, sql). Run once, then remembered.
_ONCE = [
    # Closed tickets were never counted as unread before. Their old replies
    # must not start showing up as new after the read-receipt change.
    ("support_seen_backfill_v1",
     """UPDATE coop_support_tickets t SET buyer_seen_message_id = x.mid
        FROM (SELECT ticket_id, MAX(id) AS mid FROM coop_support_messages GROUP BY ticket_id) x
        WHERE x.ticket_id = t.id AND t.status = 'closed'
          AND x.mid > COALESCE(t.buyer_seen_message_id, 0)"""),
    # The shops categories already compare with become names to pick from,
    # plus the one the brief names as an example.
    ("compare_shops_seed_v1",
     """INSERT INTO ref_compare_shops (name, sort_order)
        SELECT DISTINCT TRIM(x.name), 0 FROM (
            SELECT compare_label_1 AS name FROM coop_categories
            UNION SELECT compare_label_2 FROM coop_categories
            UNION SELECT 'Золотое Яблоко' UNION SELECT 'Рандеву' UNION SELECT 'ВкусВилл'
        ) x
        WHERE COALESCE(TRIM(x.name), '') <> ''
        ON CONFLICT (name) DO NOTHING"""),
]

# The storefront has one forum: /forums opens the one with this key.
FORUM_KEY = "general"
_FORUM = (FORUM_KEY, "Общий форум", "Ароматы, находки и советы друг другу")


# One-off text fixes, each run once (a marker in coop_settings): the platform
# says "лидер мнений" where the first texts said "блогер".
_TEXT_FIXES = [
    ("Промокод от вашего блогера", "Промокод от вашего лидера мнений"),
    ("промокодом от вашего блогера", "промокодом от вашего лидера мнений"),
    ("С промокодом блогера", "С промокодом лидера мнений"),
    ("с промокодом блогера", "с промокодом лидера мнений"),
    ("Промокод блогера", "Промокод лидера мнений"),
    ("промокод блогера", "промокод лидера мнений"),
]


def _fix_texts(cur):
    cur.execute("SELECT 1 FROM coop_settings WHERE key = 'texts_leader_v1'")
    if cur.fetchone():
        return
    for col in ("intro", "slogan", "description"):
        for a, b in _TEXT_FIXES:
            cur.execute(f"UPDATE coop_categories SET {col} = REPLACE({col}, %s, %s) WHERE {col} LIKE %s", (a, b, f"%{a}%"))
    cur.execute("INSERT INTO coop_settings (key, value) VALUES ('texts_leader_v1', '1') ON CONFLICT (key) DO NOTHING")


# The perfume brands the brief names, so the strip of logos has something
# to show from the start; the admin adds logos and removes what is not needed.
_PERFUME_BRANDS = ["Clive Christian", "Chanel", "Tom Ford", "Givenchy", "Dior", "Amouage",
                   "Versace", "Ex Nihilo", "Memo", "Creed", "Nasomatto", "Sisley"]


def _seed_perfume_brands(cur):
    cur.execute("SELECT 1 FROM coop_settings WHERE key = 'perfume_brands_v1'")
    if cur.fetchone():
        return
    cur.execute("SELECT id FROM coop_categories WHERE name ILIKE %s ORDER BY id LIMIT 1", ("%парфюм%",))
    row = cur.fetchone()
    if row:
        for i, name in enumerate(_PERFUME_BRANDS, start=1):
            cur.execute(
                """UPDATE coop_subcategories SET is_brand = TRUE
                   WHERE category_id = %s AND LOWER(name) = LOWER(%s)""",
                (row["id"], name),
            )
            cur.execute(
                """INSERT INTO coop_subcategories (name, category_id, is_brand, sort_order)
                   SELECT %s, %s, TRUE, %s
                   WHERE NOT EXISTS (SELECT 1 FROM coop_subcategories
                                     WHERE category_id = %s AND LOWER(name) = LOWER(%s))""",
                (name, row["id"], i, row["id"], name),
            )
    cur.execute("INSERT INTO coop_settings (key, value) VALUES ('perfume_brands_v1', '1') ON CONFLICT (key) DO NOTHING")


# Logos for those brands, shipped in frontend/public/img/brands
_BRAND_LOGOS = {
    "Clive Christian": "clive-christian", "Chanel": "chanel", "Tom Ford": "tom-ford",
    "Givenchy": "givenchy", "Dior": "dior", "Amouage": "amouage", "Versace": "versace",
    "Ex Nihilo": "ex-nihilo", "Memo": "memo", "Creed": "creed", "Nasomatto": "nasomatto",
    "Sisley": "sisley",
}


def _seed_brand_logos(cur):
    """Once: a brand with no picture of its own gets the shipped logo."""
    cur.execute("SELECT 1 FROM coop_settings WHERE key = 'brand_logos_v1'")
    if cur.fetchone():
        return
    for name, slug in _BRAND_LOGOS.items():
        cur.execute(
            """UPDATE coop_subcategories SET image = %s, is_brand = TRUE
               WHERE LOWER(name) = LOWER(%s) AND COALESCE(image, '') = ''""",
            (f"/img/brands/{slug}.png", name),
        )
    cur.execute("INSERT INTO coop_settings (key, value) VALUES ('brand_logos_v1', '1') ON CONFLICT (key) DO NOTHING")


def _seed_request_texts(cur):
    """The perfume page asks for a scent by name; once, so the admin's own
    wording (or an empty field) stays as set."""
    cur.execute("SELECT 1 FROM coop_settings WHERE key = 'request_text_v1'")
    if cur.fetchone():
        return
    cur.execute(
        "UPDATE coop_categories SET request_text = %s WHERE name ILIKE %s AND COALESCE(request_text, '') = ''",
        ("Не нашли свой аромат? Отправьте название — в наличии 90% ароматов из сетевых магазинов.", "%парфюм%"),
    )
    cur.execute("INSERT INTO coop_settings (key, value) VALUES ('request_text_v1', '1') ON CONFLICT (key) DO NOTHING")


def ensure_schema():
    try:
        with get_db() as cur:
            # Gunicorn imports the app in every worker. Serialize schema DDL so
            # concurrent CREATE TABLE/INDEX statements cannot race at startup.
            cur.execute("SELECT pg_advisory_xact_lock(724916230461)")
            for sql in _TABLES:
                cur.execute(sql)
            for table, column, definition in _COLUMNS:
                cur.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {definition}")
            for sql in _INDEXES:
                cur.execute(sql)
            # A failed data fix must not roll back the tables created above.
            for sql in _REPAIRS:
                cur.execute("SAVEPOINT repair")
                try:
                    cur.execute(sql)
                    cur.execute("RELEASE SAVEPOINT repair")
                except Exception as e:
                    cur.execute("ROLLBACK TO SAVEPOINT repair")
                    print(f"⚠️  Schema repair skipped: {e}")
            for key, sql in _ONCE:
                cur.execute("SELECT 1 FROM coop_settings WHERE key = %s", (key,))
                if cur.fetchone():
                    continue
                cur.execute(sql)
                cur.execute("INSERT INTO coop_settings (key, value) VALUES (%s, '1') ON CONFLICT (key) DO NOTHING", (key,))
            _fix_texts(cur)
            _seed_request_texts(cur)
            _seed_perfume_brands(cur)
            _seed_brand_logos(cur)
            cur.execute(
                """INSERT INTO coop_forums (name, address_key, description)
                   SELECT %s, %s, %s WHERE NOT EXISTS (SELECT 1 FROM coop_forums WHERE address_key = %s)""",
                (_FORUM[1], _FORUM[0], _FORUM[2], _FORUM[0]),
            )
    except Exception as e:
        print(f"⚠️  Schema bootstrap failed: {e}")
